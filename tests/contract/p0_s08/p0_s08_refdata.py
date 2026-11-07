"""Shared helpers of the P0-S08 contract tests (10-phase-0.md P0-S08).

The staging-flow helpers of P0-S07 are reused, not copied (F5): a fresh migrated stdref per test,
`std refdata load` in a subprocess, the test's own SQL on `ref.*`, `SHA256SUMS` and `MANIFEST.json`
for generated releases (`tests/contract/p0_s07/p0_s07_refdata.py`). This module adds the readers
of the ESCO and O*NET files and the generated ESCO release of T07.

Real releases come from `STD_DATA_DIR/releases/<source>/<version>/` through the locked
`support.containers.release_dir` (03 §9), which fails with `release <source>/<version> missing`.
ESCO is a manual download (gate G-ESCO, 90-owner-actions.md §2).

Nothing here imports `standard.*`. Expected values come from the plan text and the release files,
read with the test's own minimal parsers (`csv`, `zipfile`, openpyxl) (L2).
"""

from __future__ import annotations

import csv
import io
import os
import re
import shutil
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path
from random import Random
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import write_sums_and_manifest
from support.gen import rand_name

# The release folders: ESCO v1.2.1 (90-owner-actions.md §2, `releases/esco/1.2.1/`), O*NET 31.0
# (reference-data-setup.md §4.2, `dl onet 31.0`), ISCO-08 and ISCED-F 2013 (the P0-S07 version
# folders).
VERSIONS = {"esco": "1.2.1", "onet": "31.0", "isco08": "08-2021", "iscedf2013": "2013-v2.3"}

# --------------------------------------------------------------------------- ESCO

# 10-phase-0.md P0-S08: the expected headers, "UNVERIFIED until the files exist" (T01 checks them),
# plus `naceCode` after `code` in occupations: owner answer ESCO-1 (a), 2026-11-05 (HANDOFF.md,
# "Owner questions"): accept v1.2.1; the column is read but not stored (a NACE link is G-NACE).
ESCO_HEADERS: dict[str, list[str]] = {
    "occupations": [
        "conceptType",
        "conceptUri",
        "iscoGroup",
        "preferredLabel",
        "altLabels",
        "hiddenLabels",
        "status",
        "modifiedDate",
        "regulatedProfessionNote",
        "scopeNote",
        "definition",
        "inScheme",
        "description",
        "code",
        "naceCode",
    ],
    "skills": [
        "conceptType",
        "conceptUri",
        "skillType",
        "reuseLevel",
        "preferredLabel",
        "altLabels",
        "hiddenLabels",
        "status",
        "modifiedDate",
        "scopeNote",
        "definition",
        "inScheme",
        "description",
    ],
}
# The concept file of each kind (P0-S08 rules: concept_type esco_occupation or esco_skill).
ESCO_CONCEPT_TYPES = {"occupations": "esco_occupation", "skills": "esco_skill"}
# Files per language (reference-data-setup.md §4.1): `<kind>_<lang>.csv`.
ESCO_LANG_FILE = re.compile(r"^(occupations|skills|ISCOGroups)_([^_]+)\.csv$")
# The only relation file the loader may use (P0-S08 skill hierarchy rule):
# `broaderRelationsSkillPillar.csv` or `broaderRelationsSkillPillar_<lang>.csv` (#202).
SKILL_PILLAR_FILE = re.compile(r"^broaderRelationsSkillPillar(_[^_]+)?\.csv$")
# ESCO-4 (owner, 2026-11-07: "Link to iscedf2013"): a skill-pillar parent
# `http://data.europa.eu/esco/isced-f/<digits>` is a parent in the `iscedf2013` release. That
# release's codes are `F` + 2-4 digits (P0-S07 ISCED-F rule); `F` + the URI's digits is the test's
# reading, checked against the English names of both files where it is used.
ISCED_F_URI = re.compile(r"^http://data\.europa\.eu/esco/isced-f/(\d{2,4})$")
# The two forms the plan allows for `iscoGroup`: "a 4-digit code or
# `http://data.europa.eu/esco/isco/C` + 4 digits; T01 checks which" (#202).
ISCO_CODE = re.compile(r"^(\d{4})$")
ISCO_URI = re.compile(r"^http://data\.europa\.eu/esco/isco/C(\d{4})$")
RELEASE_FILES = ("SHA256SUMS", "MANIFEST.json")


def esco_files(folder: Path) -> tuple[dict[str, dict[str, Path]], list[str]]:
    """({kind: {lang: path}} of the per-language files, sorted names of every other data file)."""
    per_kind: dict[str, dict[str, Path]] = {"occupations": {}, "skills": {}, "ISCOGroups": {}}
    others: list[str] = []
    for p in sorted(folder.iterdir()):
        if not p.is_file() or p.name in RELEASE_FILES:
            continue
        m = ESCO_LANG_FILE.match(p.name)
        if m:
            per_kind[m.group(1)][m.group(2)] = p
        else:
            others.append(p.name)
    return per_kind, others


def read_csv(path: Path) -> tuple[list[str], Iterator[dict[str, str]]]:
    """(header, rows) of an ESCO CSV file: UTF-8 (a BOM is dropped), `csv` quoting (a quoted field
    may hold newlines)."""
    text = path.read_bytes().decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader)

    def rows() -> Iterator[dict[str, str]]:
        for raw in reader:
            if raw:
                yield dict(zip(header, raw, strict=True))

    return header, rows()


def label_lines(value: str) -> list[str]:
    """The names of an `altLabels`/`hiddenLabels` cell: one per line (newline-separated, P0-S08),
    split by the test itself. Each line is stripped and blank lines are dropped, as every name must
    be non-blank (P0-S07 Staging flow step 3)."""
    return [ln.strip() for ln in value.split("\n") if ln.strip()]


def esco_row_names(row: dict[str, str]) -> set[tuple[str, str]]:
    """(kind, text) of every name one ESCO row gives (P0-S08 rules)."""
    found: set[tuple[str, str]] = set()
    if row["preferredLabel"].strip():
        found.add(("esco_preferred", row["preferredLabel"].strip()))
    found.update(("esco_alt", t) for t in label_lines(row["altLabels"]))
    found.update(("esco_hidden", t) for t in label_lines(row["hiddenLabels"]))
    return found


def _modified(row: dict[str, str], name: str) -> datetime:
    try:
        return datetime.fromisoformat(row["modifiedDate"].strip())
    except ValueError:
        raise AssertionError(
            f"{name}: modifiedDate {row['modifiedDate']!r} of {row['conceptUri']} is not an ISO "
            "8601 time, so 'latest wins' (ESCO-2) cannot choose: stop and ask the owner"
        ) from None


def latest_rows(rows: Iterable[dict[str, str]], name: str) -> list[dict[str, str]]:
    """One row per conceptUri, in file order: rows with the same conceptUri are one concept and the
    row with the latest `modifiedDate` is kept (owner answer ESCO-2, 2026-11-05: "One occupation,
    latest wins"; HANDOFF.md, Owner questions)."""
    kept: dict[str, dict[str, str]] = {}
    for row in rows:
        old = kept.setdefault(row["conceptUri"], row)
        if old is row:
            continue
        a, b = _modified(old, name), _modified(row, name)
        assert a != b or old == row, (
            f"{name}: {row['conceptUri']} on two different rows with the same modifiedDate "
            f"{row['modifiedDate']!r}: 'latest wins' (ESCO-2) cannot choose; stop and ask the owner"
        )
        if b > a:
            kept[row["conceptUri"]] = row
    return list(kept.values())


def esco_row(folder: Path, kind: str, lang: str, uri: str) -> dict[str, str]:
    """The row of `<kind>_<lang>.csv` the concept `uri` keeps (`latest_rows`)."""
    path = folder / f"{kind}_{lang}.csv"
    assert path.is_file(), f"{path.name} is not in the ESCO release {folder}"
    _, rows = read_csv(path)
    hits = [r for r in latest_rows(rows, path.name) if r["conceptUri"] == uri]
    assert len(hits) == 1, f"{path.name}: {len(hits)} rows with conceptUri {uri}"
    return hits[0]


def skill_pillar(
    folder: Path, skills: set[str]
) -> tuple[set[tuple[str, str]], set[tuple[str, str]], set[tuple[str, str]], int, list[str]]:
    """The test's reading of every `broaderRelationsSkillPillar[_<lang>].csv` of the release:
    (skill -> skill pairs, skill -> isced-f code pairs (`F` + digits, ESCO-7), distinct skipped
    pairs, skipped rows over all files, problems). A row is skipped and counted when its child is
    not a skill of the release, or its parent is neither a skill nor an isced-f URI (ESCO-5,
    owner 2026-11-07: "Skip and count"); such a row must name a SkillGroup in `conceptType` or
    `broaderType`, else it is a problem (stop and ask)."""
    kept: set[tuple[str, str]] = set()
    isced: set[tuple[str, str]] = set()
    skipped: set[tuple[str, str]] = set()
    skipped_rows = 0
    problems: list[str] = []
    for path in sorted(p for p in folder.iterdir() if SKILL_PILLAR_FILE.match(p.name)):
        _, rows = read_csv(path)
        for row in rows:
            child, parent = row["conceptUri"], row["broaderUri"]
            m = ISCED_F_URI.match(parent)
            if child in skills and parent in skills:
                kept.add((child, parent))
            elif child in skills and m:
                isced.add((child, f"F{m.group(1)}"))
            elif "SkillGroup" in (row["conceptType"], row["broaderType"]):
                skipped.add((child, parent))
                skipped_rows += 1
            else:
                problems.append(f"{path.name}: {child} -> {parent} is no skill, isced-f or group")
    return kept, isced, skipped, skipped_rows, problems


# --------------------------------------------------------------------------- generated ESCO (T07)


def _uri(r: Random, kind: str) -> str:
    return f"http://data.europa.eu/esco/{kind}/{uuid.UUID(int=r.getrandbits(128), version=4)}"


def esco_rows(r: Random, kind: str, isco: list[str]) -> list[dict[str, str]]:
    """Random rows of `occupations` or `skills` with the plan's header. Only the header and its
    columns are taken from the plan; the cell values are generated (03 §9)."""
    rows = []
    for i in range(r.randint(3, 8)):
        row = {h: "" for h in ESCO_HEADERS[kind]}
        row.update(
            conceptUri=_uri(r, "occupation" if kind == "occupations" else "skill"),
            preferredLabel=rand_name(r),
            altLabels="\n".join(rand_name(r) for _ in range(r.randint(0, 3))),
            hiddenLabels="\n".join(rand_name(r) for _ in range(r.randint(0, 1))),
            status="released",
            modifiedDate="2024-01-01T00:00:00Z",
            description=rand_name(r),
        )
        if kind == "occupations":
            group = r.choice(isco)
            row.update(conceptType="Occupation", iscoGroup=group, code=f"{group}.{i + 1}")
        else:
            row.update(
                conceptType="KnowledgeSkillCompetence",
                skillType=r.choice(["skill/competence", "knowledge"]),
                reuseLevel=r.choice(["sector-specific", "cross-sector", "transversal"]),
            )
        rows.append(row)
    return rows


def write_esco_csv(path: Path, header: list[str], rows: list[dict[str, str]]) -> None:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\n")
    w.writerow(header)
    for row in rows:
        w.writerow([row.get(h, "") for h in header])
    path.write_bytes(buf.getvalue().encode("utf-8"))


def write_esco_release(
    data_dir: Path,
    version: str,
    headers: dict[str, list[str]],
    rows: dict[str, list[dict[str, str]]],
) -> Path:
    """A generated English-only esco release: `occupations_en.csv`, `skills_en.csv`,
    `SHA256SUMS`, `MANIFEST.json`."""
    folder = data_dir / "releases" / "esco" / version
    folder.mkdir(parents=True)
    for kind in ("occupations", "skills"):
        write_esco_csv(folder / f"{kind}_en.csv", headers[kind], rows[kind])
    write_sums_and_manifest(folder, "esco", version)
    return folder


def link_release(src: Path, data_dir: Path, source: str, version: str) -> Path:
    """A release folder in data_dir/releases/<source>/<version>/ whose files are hard links to
    the real ones (a copy across file systems), for a release a test reads but never changes."""

    def link_or_copy(a: str, b: str) -> object:
        try:
            os.link(a, b)
        except OSError:
            shutil.copy2(a, b)
        return b

    dest = data_dir / "releases" / source / version
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest, copy_function=link_or_copy)
    return dest


# --------------------------------------------------------------------------- O*NET

ONET_ZIP = "db_31_0_csv.zip"  # reference-data-setup.md §4.2
# 10-phase-0.md P0-S08, "headers verified 2026-10-20", with the row counts the plan gives.
ONET_FILES: dict[str, tuple[list[str], int]] = {
    "occupation_data.csv": (["O*NET-SOC Code", "Title", "Description"], 1016),
    "job_titles.csv": (["O*NET-SOC Code", "Title", "Job Title", "Short Title", "Source(s)"], 54269),
    "sample_of_reported_titles.csv": (
        ["O*NET-SOC Code", "Title", "Reported Job Title", "Shown in My Next Move"],
        8189,
    ),
    "software_skills.csv": (
        [
            "O*NET-SOC Code",
            "Title",
            "Workplace Example",
            "Element ID",
            "Element Name",
            "Hot Technology",
            "In Demand",
        ],
        31821,
    ),
}
ONET_XWALK_FILE = "ESCO_to_ONET-SOC.xlsx"
# 10-phase-0.md P0-S08 crosswalk: title rows 1-2, header row 4.
ONET_XWALK_HEADER = (
    "ESCO/ISCO Code",
    "ESCO/ISCO Title",
    "O*NET-SOC 2019 Code",
    "O*NET-SOC 2019 Title",
)
ONET_XWALK_HEADER_ROW = 4
# 10-phase-0.md P0-S08 crosswalk (#202, #260): the ESCO/ISCO column holds ESCO occupation codes
# (`0110.10`, always with a dot) or ISCO-08 codes without a dot (1-4 digits); the latter become
# crosswalk `isco08_onet`.
XWALK_ISCO_CODE = re.compile(r"^\d{1,4}$")
ISCO_FILE = "ISCO-08 EN.csv"  # 10-phase-0.md P0-S07, ISCO-08 rule


def isco08_codes(folder: Path) -> set[str]:
    """Every ISCO-08 code of `ISCO-08 EN.csv` (the rows with ISCO_version = ISCO-08, each level
    zero-filled to its width 1, 2, 3, 4, #187), read by the test with `csv`. The file is
    Windows-1252 (as the P0-S07 tests read it); the codes are ASCII."""
    text = (folder / ISCO_FILE).read_bytes().decode("cp1252")
    rows = csv.DictReader(io.StringIO(text, newline=""))
    levels = (("major", 1), ("sub_major", 2), ("minor", 3), ("unit", 4))
    return {
        r[col].strip().zfill(width)
        for r in rows
        if r["ISCO_version"] == "ISCO-08"
        for col, width in levels
        if r[col].strip()
    }


# --------------------------------------------------------------------------- ISCED-F 2013 (ESCO-4)

ISCEDF_FILE = "ISCEDF13.xml"
SDMX = {
    "s": "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure",
    "c": "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common",
}
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


# ponytail: the same reader and rule as `tests/contract/p0_s07/test_p0_s07_loaders.py::
# _iscedf_codes` and `::_aggregate`, copied because that module imports `p0_s07_refdata` by its
# folder path and cannot be imported from here; upgrade path: move both into p0_s07_refdata.py.
def iscedf_codes(path: Path) -> list[tuple[str, list[str]]]:
    """(id, English names) of every `s:Code` element of ISCEDF13.xml, read with xml.etree."""
    root = ET.parse(path).getroot()
    return [
        (
            code.get("id", ""),
            [n.text or "" for n in code.findall("c:Name", SDMX) if n.get(XML_LANG) == "en"],
        )
        for code in root.iter(f"{{{SDMX['s']}}}Code")
    ]


def iscedf_aggregate(code: str, english: list[str]) -> bool:
    """The P0-S07 ISCED-F exclusion rule (reference-data-setup §4.5, #189): TOTAL, combined codes
    (`_`), codes ending in NFD/nfd, "not further defined" in the English name, and UNK, OTH, NSP,
    NRP. These are not loaded as iscedf2013 concepts."""
    return (
        code == "TOTAL"
        or code in ("UNK", "OTH", "NSP", "NRP")
        or "_" in code
        or code.endswith(("NFD", "nfd"))
        or any("not further defined" in n.lower() for n in english)
    )


def spec_norm(s: str) -> str:
    """The test's own `norm_value`, from the P0-S03 text: NFKC, casefold, NFKC, every Unicode
    whitespace run to one space, strip (not the implementation's, L2)."""
    t = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", s).casefold())
    return re.sub(r"\s+", " ", t).strip()


def onet_csv(folder: Path, name: str) -> list[dict[str, str]]:
    """The rows of one O*NET CSV inside `db_31_0_csv.zip` (the member whose base name is `name`),
    after checking its header against the plan's verified one."""
    with zipfile.ZipFile(folder / ONET_ZIP) as z:
        members = [m for m in z.namelist() if m.rsplit("/", 1)[-1] == name]
        assert len(members) == 1, f"{ONET_ZIP} has {len(members)} members named {name}"
        text = z.read(members[0]).decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader)
    want = ONET_FILES[name][0]
    assert header == want, f"{name} header {header} != the verified {want}: stop and ask"
    return [dict(zip(header, raw, strict=True)) for raw in reader if raw]


def onet_crosswalk(folder: Path) -> list[tuple[str, str]]:
    """(ESCO code, O*NET-SOC code) of every data row of `ESCO_to_ONET-SOC.xlsx`: the rows after
    the header row that hold any value; an empty cell gives ''."""
    import openpyxl

    wb = openpyxl.load_workbook(folder / ONET_XWALK_FILE, read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    wb.close()
    header = tuple(rows[ONET_XWALK_HEADER_ROW - 1][: len(ONET_XWALK_HEADER)])
    assert header == ONET_XWALK_HEADER, (
        f"{ONET_XWALK_FILE} row {ONET_XWALK_HEADER_ROW} is {header}, not {ONET_XWALK_HEADER}: "
        "stop and ask"
    )

    def cell(v: object) -> str:
        return "" if v is None else str(v).strip()

    data = [r for r in rows[ONET_XWALK_HEADER_ROW:] if any(cell(v) for v in r)]
    return [(cell(r[0]), cell(r[2]) if len(r) > 2 else "") for r in data]


# --------------------------------------------------------------------------- SQL

NAMES_SQL = (
    "SELECT ec.external_id, ec.concept_type, n->>'lang', n->>'kind', n->>'text' "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') n "
    "WHERE a.code = %s AND v.release_id = %s AND ec.external_id = %s"
)

DISTINCT_NAMES_SQL = (
    "SELECT count(*) FROM (SELECT DISTINCT ec.external_id, n->>'lang', n->>'kind', n->>'text' "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') n "
    "WHERE a.code = %s AND v.release_id = %s) s"
)

CONCEPT_TYPES_SQL = (
    "SELECT ec.concept_type, count(*) FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "WHERE a.code = %s AND v.release_id = %s GROUP BY ec.concept_type"
)


def concept_names(
    ref_url: str, source: str, release_id: int, external_id: str
) -> list[tuple[str, str, str | None, str, str]]:
    """(external_id, concept_type, lang, kind, text) of every name of one concept of a release."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(NAMES_SQL, [source, release_id, external_id]).fetchall()
    return [tuple(r) for r in rows]


def concept_type_counts(ref_url: str, source: str, release_id: int) -> dict[str, int]:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return {r[0]: r[1] for r in conn.execute(CONCEPT_TYPES_SQL, [source, release_id])}


def concept_count(ref_url: str, source: str, release_id: int, external_id: str) -> int:
    """The number of `ref.external_concept` rows of one external_id in a release."""
    query = (
        "SELECT count(*) FROM ref.external_concept ec "
        "JOIN ref.authority a ON a.authority_id = ec.authority_id "
        "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
        "WHERE a.code = %s AND v.release_id = %s AND ec.external_id = %s"
    )
    with psycopg.connect(ref_url, autocommit=True) as conn:
        row = conn.execute(query, [source, release_id, external_id]).fetchone()
    assert row is not None
    return int(row[0])


def content(ref_url: str, source: str, release_id: int, external_id: str) -> dict[str, Any] | None:
    """The stored ConceptRecord (`external_concept_version.content`) of one concept, or None."""
    query = (
        "SELECT v.content FROM ref.external_concept ec "
        "JOIN ref.authority a ON a.authority_id = ec.authority_id "
        "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
        "WHERE a.code = %s AND v.release_id = %s AND ec.external_id = %s"
    )
    with psycopg.connect(ref_url, autocommit=True) as conn:
        row = conn.execute(query, [source, release_id, external_id]).fetchone()
    if row is None:
        return None
    assert isinstance(row[0], dict), f"content of {external_id} is not a JSON object: {row[0]!r}"
    return row[0]
