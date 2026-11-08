"""Shared helpers of the P0-S09 contract tests (10-phase-0.md P0-S09).

The staging-flow helpers of P0-S07 are reused, not copied (F5): a fresh migrated stdref per test,
`std refdata load` in a subprocess, the test's own SQL on `ref.*`
(`tests/contract/p0_s07/p0_s07_refdata.py`). This module adds the test's own readers of the GLEIF
golden-copy zips, the ELF code list and the ROR zip, the SQL of the outcomes, and the generated
small GLEIF, ROR and PSL releases of the M test T06 (03 §9: generated in the source's real format,
never copied from real data).

Real releases come from `STD_DATA_DIR/releases/<source>/<version>/` through the locked
`support.containers.release_dir` (03 §9), which fails with `release <source>/<version> missing`.
The GLEIF version is the API's `publish_date` (reference-data-setup §4.6), so it is not fixed: the
tests use the newest GLEIF folder with a `MANIFEST.json` (publish dates sort as text; #206).

Nothing here imports `standard.*`. Expected values come from the plan text and the release files,
read with the test's own minimal parsers (`csv`, `zipfile`, `json`) (L2). The 5 GB GLEIF CSV is
streamed with `csv.reader` over the zip member, never read fully.
"""

from __future__ import annotations

import csv
import io
import json
import re
import string
import zipfile
from collections.abc import Iterator
from pathlib import Path
from random import Random
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import write_sums_and_manifest
from support.containers import release_dir, std_data_dir
from support.gen import rand_name

# Version folders: ELF `dl gleif_elf 1.6` and ROR `dl ror 2.14` (reference-data-setup §4.6, §4.7).
VERSIONS = {"gleif_elf": "1.6", "ror": "2.14"}

# 10-phase-0.md P0-S09: the concept types.
GLEIF_TYPE = "gleif_lei"
ROR_TYPE = "ror_org"

# --------------------------------------------------------------------------- GLEIF

# 10-phase-0.md P0-S09: the columns the loader uses besides the numbered name columns.
GLEIF_COLUMNS = (
    "LEI",
    "Entity.LegalName",
    "Entity.LegalName.xmllang",
    "Entity.LegalAddress.Country",
    "Entity.LegalForm.EntityLegalFormCode",
    "Entity.EntityStatus",
    "Registration.RegistrationStatus",
)
OTHER_NAME = re.compile(r"^Entity\.OtherEntityNames\.OtherEntityName\.(\d+)$")
TRANSLIT_NAME = re.compile(
    r"^Entity\.TransliteratedOtherEntityNames\.TransliteratedOtherEntityName\.(\d+)$"
)
# The rr file's columns as the golden copy of 2026-10-27 names them (the plan names none; T01
# checks them against the file): the type, and the start (child) and end (parent) node.
RR_TYPE = "Relationship.RelationshipType"
RR_NODES = ("Relationship.StartNode.NodeID", "Relationship.EndNode.NodeID")
RR_STATUS = "Relationship.RelationshipStatus"  # 10-phase-0.md P0-S09 names this column
RR_PARENT_TYPE = "IS_DIRECTLY_CONSOLIDATED_BY"  # 10-phase-0.md P0-S09
RR_OTHER_TYPE = "IS_ULTIMATELY_CONSOLIDATED_BY"  # a type the plan stores in attributes only

# 10-phase-0.md P0-S09, GLEIF status rule: these RegistrationStatus values -> deprecated, any other
# -> active.
GLEIF_DEPRECATED = ("RETIRED", "ANNULLED", "DUPLICATE", "MERGED")
# The other RegistrationStatus values of the golden copy of 2026-10-28 (T01 counts them, in
# evidence/P0-S09/t01_formats.json; LEI-CDF 3.1 `RegistrationStatusEnum`). T06 draws "otherwise"
# from them.
GLEIF_OTHER_STATUS = ("ISSUED", "LAPSED", "PENDING_TRANSFER", "PENDING_ARCHIVAL")
# The other-name and transliterated-name types of the golden copy of 2026-10-28, as T01 counted
# them in the file (evidence/P0-S09/t01_formats.json); T06 draws its generated types from them.
GLEIF_OTHER_TYPES = (
    "ALTERNATIVE_LANGUAGE_LEGAL_NAME",
    "PREVIOUS_LEGAL_NAME",
    "TRADING_OR_OPERATING_NAME",
)
GLEIF_TRANSLIT_TYPES = (
    "AUTO_ASCII_TRANSLITERATED_LEGAL_NAME",
    "PREFERRED_ASCII_TRANSLITERATED_LEGAL_NAME",
)
OTHER_BASE = "Entity.OtherEntityNames.OtherEntityName"
TRANSLIT_BASE = "Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName"


def gleif_status(registration_status: str) -> str:
    """The concept status the plan's rule gives a RegistrationStatus."""
    return "deprecated" if registration_status in GLEIF_DEPRECATED else "active"


def gleif_version() -> str:
    """The newest GLEIF version folder with a MANIFEST.json, or the placeholder `<publish_date>`
    (then `release_dir` fails with `release gleif/<publish_date> missing`)."""
    data_dir = std_data_dir()
    base = data_dir / "releases" / "gleif" if data_dir else None
    found = (
        sorted(p.name for p in base.iterdir() if (p / "MANIFEST.json").is_file())
        if base is not None and base.is_dir()
        else []
    )
    return found[-1] if found else "<publish_date>"


def gleif_release() -> tuple[Path, str]:
    """(folder, version) of the GLEIF release, through the locked release_dir (03 §9)."""
    version = gleif_version()
    return release_dir("gleif", version), version


def gleif_zip(folder: Path, part: str) -> Path:
    """The golden-copy zip of `part` (`lei2` or `rr`, the API's keys, reference-data-setup §4.6):
    the one zip whose name contains `-<part>-`, as GLEIF names them."""
    found = sorted(p for p in folder.glob("*.zip") if f"-{part}-" in p.name)
    assert len(found) == 1, (
        f"{folder}: expected one `*-{part}-*.zip` golden-copy file, found {[p.name for p in found]}"
    )
    return found[0]


def gleif_rows(path: Path) -> tuple[list[str], Iterator[list[str]]]:
    """(header, rows) of the single CSV member of a golden-copy zip, streamed with `csv.reader`
    over UTF-8 (a BOM is dropped). Blank lines are skipped."""
    zf = zipfile.ZipFile(path)
    members = [i for i in zf.infolist() if not i.is_dir()]
    assert len(members) == 1 and members[0].filename.endswith(".csv"), (
        f"{path.name}: expected one CSV member, found {[m.filename for m in members]}"
    )
    text = io.TextIOWrapper(zf.open(members[0]), encoding="utf-8-sig", newline="")
    reader = csv.reader(text)
    header = next(reader)

    def rows() -> Iterator[list[str]]:
        try:
            for row in reader:
                if row:
                    yield row
        finally:
            text.close()
            zf.close()

    return header, rows()


# --------------------------------------------------------------------------- ELF

# 10-phase-0.md P0-S09, "Header verified 2026-10-20".
ELF_HEADER = [
    "ELF Code",
    "Country of formation",
    "Country Code (ISO 3166-1)",
    "Jurisdiction of formation",
    "Country sub-division code (ISO 3166-2)",
    "Entity Legal Form name Local name",
    "Language",
    "Language Code (ISO 639-1)",
    "Entity Legal Form name Transliterated name (per ISO 01-140-10)",
    "Abbreviations Local language",
    "Abbreviations transliterated",
    "Date created YYYY-MM-DD (ISO 8601)",
    "ELF Status ACTV/INAC",
    "Modification",
    "Modification date YYYY-MM-DD (ISO 8601)",
    "Reason",
]


def elf_csv(folder: Path) -> tuple[list[str], list[list[str]]]:
    """(header, data rows) of the release's one ELF CSV, read with `csv` over UTF-8 (a BOM is
    dropped). Blank lines are not data rows."""
    found = sorted(folder.glob("*.csv"))
    assert len(found) == 1, f"{folder}: expected one ELF code list CSV, found {found}"
    text = found[0].read_bytes().decode("utf-8-sig")
    rows = [r for r in csv.reader(io.StringIO(text, newline="")) if r]
    assert rows, f"{found[0].name} is empty"
    return rows[0], rows[1:]


# --------------------------------------------------------------------------- ROR

# 10-phase-0.md P0-S09: "T01 asserts the JSON keys ... exist".
ROR_KEYS = ("id", "names", "status", "locations", "links", "external_ids", "relationships")
# 10-phase-0.md P0-S09, ROR rules: the name kind of each `names[].types` value, and the status.
ROR_KINDS = {
    "ror_display": "ror_display",
    "label": "ror_label",
    "alias": "ror_alias",
    "acronym": "ror_acronym",
}
ROR_STATUS = {"active": "active", "inactive": "deprecated", "withdrawn": "deprecated"}


def ror_records(folder: Path) -> list[dict[str, Any]]:
    """The records of "the v2 JSON in the zip" (10-phase-0.md P0-S09), read with `json`.

    The member is the one `.json` member whose name does not contain `schema_v1` (ROR zips may
    also carry a v1-schema copy); any other layout fails, naming the members: stop and ask (#206).
    """
    zips = sorted(folder.glob("*.zip"))
    assert len(zips) == 1, f"{folder}: expected one ROR zip, found {[p.name for p in zips]}"
    with zipfile.ZipFile(zips[0]) as zf:
        names = [i.filename for i in zf.infolist() if not i.is_dir()]
        v2 = [n for n in names if n.endswith(".json") and "schema_v1" not in n]
        assert len(v2) == 1, (
            f"{zips[0].name}: expected one v2 JSON member, members are {names}: stop and ask the "
            "owner (10-phase-0.md P0-S09)"
        )
        data = json.loads(zf.read(v2[0]).decode("utf-8-sig"))
    assert isinstance(data, list), f"{v2[0]} is a JSON {type(data).__name__}, not an array"
    return data


# --------------------------------------------------------------------------- SQL

CONCEPTS_SQL = (
    "SELECT ec.concept_id, ec.external_id, ec.concept_type, ec.status, v.content "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "WHERE a.code = %s AND v.release_id = %s AND ec.external_id = ANY(%s)"
)

COUNT_SQL = (
    "SELECT count(*) FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "WHERE a.code = %s AND v.release_id = %s AND ec.concept_type = %s"
)


def concepts(
    ref_url: str, source: str, release_id: int, external_ids: list[str]
) -> dict[str, dict[str, Any]]:
    """external_id -> {concept_id, concept_type, status, content} for the given IDs of a release."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(CONCEPTS_SQL, [source, release_id, external_ids]).fetchall()
    return {
        r[1]: {"concept_id": r[0], "concept_type": r[2], "status": r[3], "content": r[4]}
        for r in rows
    }


def concept_count(ref_url: str, source: str, release_id: int, concept_type: str) -> int:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        row = conn.execute(COUNT_SQL, [source, release_id, concept_type]).fetchone()
    assert row is not None
    return int(row[0])


STATUS_SQL = (
    "SELECT ec.status, count(*) FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "WHERE a.code = %s AND v.release_id = %s AND ec.concept_type = %s "
    "GROUP BY ec.status ORDER BY ec.status"
)

KINDS_SQL = (
    "SELECT DISTINCT n.value->>'kind' FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') AS n "
    "WHERE a.code = %s AND v.release_id = %s ORDER BY 1"
)


def status_counts(ref_url: str, source: str, release_id: int, concept_type: str) -> dict[str, int]:
    """concept status -> count of the release's concepts of `concept_type`."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(STATUS_SQL, [source, release_id, concept_type]).fetchall()
    return {str(r[0]): int(r[1]) for r in rows}


def name_kinds(ref_url: str, source: str, release_id: int) -> set[str | None]:
    """The distinct `kind` of every stored name of the release's ConceptRecords."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return {r[0] for r in conn.execute(KINDS_SQL, [source, release_id]).fetchall()}


# --------------------------------------------------------------------------- generated (T06)

_ALNUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_LANGS = ("en", "de", "fr", "ja", "ru", "ar")
_COUNTRIES = ("US", "DE", "FR", "JP", "IN", "BR")


def lei(r: Random) -> str:
    """A random LEI with valid ISO 17442 check digits (ISO 7064 MOD 97-10 over the digits of the
    18 characters, letters A=10 ... Z=35, followed by "00")."""
    base = "".join(r.choice(_ALNUM) for _ in range(18))
    digits = "".join(str(int(c, 36)) for c in base)
    check = 98 - int(digits + "00") % 97
    return f"{base}{check:02d}"


def ror_id(r: Random) -> str:
    """A random ROR ID: `https://ror.org/0`, 6 Crockford base32 characters and the 2-digit
    ISO 7064 MOD 97-10 checksum of their value (the ROR identifier scheme)."""
    crockford = "0123456789abcdefghjkmnpqrstvwxyz"
    body = "".join(r.choice(crockford) for _ in range(6))
    value = 0
    for c in body:
        value = value * 32 + crockford.index(c)
    return f"https://ror.org/0{body}{98 - (value * 100) % 97:02d}"


def _unique_texts(r: Random, n: int) -> list[str]:
    texts: list[str] = []
    while len(texts) < n:
        text = rand_name(r)
        if text not in texts:
            texts.append(text)
    return texts


def gleif_records(r: Random, n: int) -> list[dict[str, Any]]:
    """n generated LEI records: {lei, registration_status, entity_status, country, elf, legal,
    legal_lang, other [(text, lang, type)], translit [(text, lang, type)]}. Every
    RegistrationStatus of GLEIF_DEPRECATED and GLEIF_OTHER_STATUS occurs; record 0 carries every
    other-name and every transliterated-name type."""
    statuses = list(GLEIF_DEPRECATED + GLEIF_OTHER_STATUS)
    assert n >= len(statuses)
    out: list[dict[str, Any]] = []
    for i in range(n):
        if i == 0:
            other_types = r.sample(GLEIF_OTHER_TYPES, len(GLEIF_OTHER_TYPES))
            translit_types = r.sample(GLEIF_TRANSLIT_TYPES, len(GLEIF_TRANSLIT_TYPES))
        else:
            other_types = [r.choice(GLEIF_OTHER_TYPES) for _ in range(r.randint(0, 5))]
            translit_types = [r.choice(GLEIF_TRANSLIT_TYPES) for _ in range(r.randint(0, 5))]
        texts = _unique_texts(r, 1 + len(other_types) + len(translit_types))
        other = [(texts[1 + k], r.choice(_LANGS), t) for k, t in enumerate(other_types)]
        translit = [
            (texts[1 + len(other) + k], r.choice(_LANGS), t) for k, t in enumerate(translit_types)
        ]
        out.append(
            {
                "lei": lei(r),
                "registration_status": statuses[i] if i < len(statuses) else r.choice(statuses),
                "entity_status": r.choice(("ACTIVE", "INACTIVE")),
                "country": r.choice(_COUNTRIES),
                "elf": "".join(r.choice(_ALNUM) for _ in range(4)),
                "legal": texts[0],
                "legal_lang": r.choice(_LANGS),
                "other": other,
                "translit": translit,
            }
        )
    r.shuffle(out)
    return out


def gleif_relationships(r: Random, records: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Generated rr rows {child, parent, type, status}, every (child, parent) pair distinct and
    every child once: 5 `IS_DIRECTLY_CONSOLIDATED_BY` + `ACTIVE` (the only parents, #258),
    3 `IS_DIRECTLY_CONSOLIDATED_BY` + `INACTIVE`, 2 other type + `ACTIVE`, 2 other type + `INACTIVE`
    (the last three groups are kept in attributes only)."""
    leis = [rec["lei"] for rec in records]
    groups = (
        [(RR_PARENT_TYPE, "ACTIVE")] * 5
        + [(RR_PARENT_TYPE, "INACTIVE")] * 3
        + [(RR_OTHER_TYPE, "ACTIVE")] * 2
        + [(RR_OTHER_TYPE, "INACTIVE")] * 2
    )
    children = r.sample(leis, len(groups))
    return [
        {
            "child": child,
            "parent": r.choice([x for x in leis if x != child]),
            "type": t,
            "status": s,
        }
        for child, (t, s) in zip(children, groups, strict=True)
    ]


def gleif_parents(rels: list[dict[str, str]]) -> dict[str, list[str]]:
    """child LEI -> the parent LEIs by the plan's rule: type `IS_DIRECTLY_CONSOLIDATED_BY` and
    status `ACTIVE` only (#258)."""
    found: dict[str, list[str]] = {}
    for rel in rels:
        if rel["type"] == RR_PARENT_TYPE and rel["status"] == "ACTIVE":
            found.setdefault(rel["child"], []).append(rel["parent"])
    return found


def gleif_names(rec: dict[str, Any]) -> set[tuple[str, str]]:
    """(text, kind) of a generated LEI record by the plan's name rules."""
    found = {(rec["legal"], "gleif_legal")}
    found |= {(text, f"gleif_{t}") for text, _, t in rec["other"]}
    found |= {(text, f"gleif_translit_{t}") for text, _, t in rec["translit"]}
    return found


def _zip_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    """A golden-copy zip: one CSV member named as the zip without `.zip`, every field quoted."""
    buf = io.StringIO(newline="")
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow(header)
    w.writerows(rows)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(path.name.removesuffix(".zip"), buf.getvalue().encode("utf-8"))


def write_gleif_release(
    data_dir: Path, version: str, records: list[dict[str, Any]], rels: list[dict[str, str]]
) -> Path:
    """A generated gleif release, named and encoded as GLEIF's golden-copy zips (one CSV member,
    UTF-8 without BOM, every field quoted, CRLF), plus `SHA256SUMS` and `MANIFEST.json`.

    ponytail: the `lei2` CSV has only the columns the plan says the loader uses (with the 5
    numbered other and transliterated names and their `.xmllang`, as the real file has), in the
    real file's order, not all 338 columns of the 2026-10-28 file; the `rr` CSV has only the four
    columns the plan names (the two nodes, the type and `Relationship.RelationshipStatus`), with
    the relationships `rels` between the generated LEIs."""
    folder = data_dir / "releases" / "gleif" / version
    folder.mkdir(parents=True)
    stamp = version[:16].replace("-", "").replace(":", "").replace(" ", "-")
    header = ["LEI", "Entity.LegalName", "Entity.LegalName.xmllang"]
    for n in range(1, 6):
        header += [f"{OTHER_BASE}.{n}", f"{OTHER_BASE}.{n}.xmllang", f"{OTHER_BASE}.{n}.type"]
    for n in range(1, 6):
        header += [
            f"{TRANSLIT_BASE}.{n}",
            f"{TRANSLIT_BASE}.{n}.xmllang",
            f"{TRANSLIT_BASE}.{n}.type",
        ]
    header += [
        "Entity.LegalAddress.Country",
        "Entity.LegalForm.EntityLegalFormCode",
        "Entity.EntityStatus",
        "Registration.RegistrationStatus",
    ]
    rows = []
    for rec in records:
        row = [rec["lei"], rec["legal"], rec["legal_lang"]]
        for n in range(5):
            row += list(rec["other"][n]) if n < len(rec["other"]) else ["", "", ""]
        for n in range(5):
            row += list(rec["translit"][n]) if n < len(rec["translit"]) else ["", "", ""]
        row += [rec["country"], rec["elf"], rec["entity_status"], rec["registration_status"]]
        rows.append(row)
    _zip_csv(folder / f"{stamp}-gleif-goldencopy-lei2-golden-copy.csv.zip", header, rows)
    _zip_csv(
        folder / f"{stamp}-gleif-goldencopy-rr-golden-copy.csv.zip",
        [*RR_NODES, RR_TYPE, RR_STATUS],
        [[x["child"], x["parent"], x["type"], x["status"]] for x in rels],
    )
    write_sums_and_manifest(folder, "gleif", version)
    return folder


def ror_records_generated(r: Random, n: int) -> list[dict[str, Any]]:
    """n generated ROR v2 records. Every status of ROR_STATUS occurs. Each record has one name with
    `ror_display` (also `label` in some records, as in real ROR data), and up to three more names
    with one to three of `label`, `alias`, `acronym` each; so a name can carry several types
    (#258). Record 0 has a name with `ror_display` + `label`, one with `alias` + `acronym` and one
    with all three. Some records have a `parent` relationship to another generated record, with the
    `child` back-link there, and some a `related` one (neither is a parent)."""
    statuses = list(ROR_STATUS)
    assert n >= len(statuses)
    others = [t for t in ROR_KINDS if t != "ror_display"]
    out: list[dict[str, Any]] = []
    for i in range(n):
        if i == 0:
            groups = [["ror_display", "label"], ["alias", "acronym"], r.sample(others, 3)]
        else:
            groups = [["ror_display", "label"] if r.random() < 0.5 else ["ror_display"]]
            groups += [r.sample(others, r.randint(1, 3)) for _ in range(r.randint(0, 3))]
        texts = _unique_texts(r, len(groups))
        rid = ror_id(r)
        out.append(
            {
                "id": rid,
                "names": [
                    {
                        "value": text,
                        "types": types,
                        "lang": None if types == ["acronym"] else r.choice(_LANGS),
                    }
                    for text, types in zip(texts, groups, strict=True)
                ],
                "status": statuses[i] if i < len(statuses) else r.choice(statuses),
                "types": ["education"],
                "established": r.randint(1800, 2020),
                "locations": [
                    {
                        "geonames_id": r.randint(1, 12_000_000),
                        "geonames_details": {
                            "country_code": r.choice(_COUNTRIES),
                            "country_name": rand_name(r),
                            "lat": round(r.uniform(-80, 80), 4),
                            "lng": round(r.uniform(-170, 170), 4),
                            "name": rand_name(r),
                        },
                    }
                ],
                "links": [{"type": "website", "value": f"https://www.x{rid[-9:]}.org/"}],
                "external_ids": [],
                "relationships": [],
                "domains": [],
                "admin": {
                    "created": {"date": "2020-01-01", "schema_version": "1.0"},
                    "last_modified": {"date": "2026-10-06", "schema_version": "2.1"},
                },
            }
        )
    for rec in out:
        if r.random() < 0.5:
            parent = r.choice([x for x in out if x is not rec])
            rec["relationships"].append({"type": "parent", "label": "p", "id": parent["id"]})
            parent["relationships"].append({"type": "child", "label": "c", "id": rec["id"]})
    for rec in out[:3]:  # `related` is no parent
        other = r.choice([x for x in out if x is not rec])
        rec["relationships"].append({"type": "related", "label": "r", "id": other["id"]})
    r.shuffle(out)
    return out


def ror_parents(rec: dict[str, Any]) -> list[str]:
    """The parent ROR URLs of a generated ROR record by the plan's rule: relationships of
    `type` `parent`."""
    return sorted(x["id"] for x in rec["relationships"] if x["type"] == "parent")


def ror_names(rec: dict[str, Any]) -> set[tuple[str, str]]:
    """(text, kind) of a generated ROR record by the plan's name rules."""
    return {(n["value"], ROR_KINDS[t]) for n in rec["names"] for t in n["types"]}


def write_ror_release(data_dir: Path, version: str, records: list[dict[str, Any]]) -> Path:
    """A generated ror release: one zip with the v2 JSON array, plus `SHA256SUMS` and
    `MANIFEST.json`."""
    folder = data_dir / "releases" / "ror" / version
    folder.mkdir(parents=True)
    stem = f"v{version}-2026-10-06-ror-data"
    with zipfile.ZipFile(folder / f"{stem}.zip", "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{stem}.json", json.dumps(records, ensure_ascii=False).encode("utf-8"))
    write_sums_and_manifest(folder, "ror", version)
    return folder


def write_psl_release(data_dir: Path, version: str) -> Path:
    """A generated psl release in the Public Suffix List format (the ICANN section marker and the
    suffix `org` that the generated ROR websites use), for the offline tldextract of the ROR
    loader (02 §1.1)."""
    folder = data_dir / "releases" / "psl" / version
    folder.mkdir(parents=True)
    text = "// ===BEGIN ICANN DOMAINS===\norg\n// ===END ICANN DOMAINS===\n"
    (folder / "public_suffix_list.dat").write_text(text, encoding="utf-8")
    write_sums_and_manifest(folder, "psl", version)
    return folder


# The ELF file name of the real release (sources.py `gleif_elf`), for the generated one (T06).
ELF_FILE = "2026-02-19-elf-code-list-v1.6.csv"
_COUNTRY_NAMES = {
    "US": "United States",
    "DE": "Germany",
    "FR": "France",
    "JP": "Japan",
    "IN": "India",
    "BR": "Brazil",
}
_LANG_NAMES = {
    "en": "English",
    "de": "German",
    "fr": "French",
    "ja": "Japanese",
    "ru": "Russian",
    "ar": "Arabic",
}


def _tokens(r: Random, n: int) -> list[str]:
    """n distinct upper-case ASCII tokens (generated ELF abbreviations)."""
    found: list[str] = []
    while len(found) < n:
        token = "".join(r.choice(string.ascii_uppercase) for _ in range(r.randint(2, 5)))
        if token not in found:
            found.append(token)
    return found


def elf_records(r: Random, n: int) -> list[dict[str, str]]:
    """n generated ELF code list rows, keyed by the ELF_HEADER column names. Every row has a
    non-empty local name, transliterated name and both abbreviations, except row 4: its
    transliterated name and both abbreviations are empty (stored as NULL, lead default 2026-11-08;
    a single empty abbreviation is not generated, the rule for it is not decided). Rows 0 and 1
    share an ELF code in two languages (T05: one row per data row, no deduplication); both
    statuses and at least two countries and languages occur."""
    assert n >= 5
    codes: list[str] = []
    while len(codes) < n:
        code = "".join(r.choice(_ALNUM) for _ in range(4))
        if code not in codes:
            codes.append(code)
    codes[1] = codes[0]
    local, translit = _unique_texts(r, n), _unique_texts(r, n)
    tokens = _tokens(r, 2 * n)
    abbr_local, abbr_translit = tokens[:n], tokens[n:]
    countries, langs = list(_COUNTRY_NAMES), list(_LANG_NAMES)
    out = []
    for i in range(n):
        country = countries[i % 2] if i < 4 else r.choice(countries)
        lang = langs[i % 2] if i < 4 else r.choice(langs)
        out.append(
            {
                "ELF Code": codes[i],
                "Country of formation": _COUNTRY_NAMES[country],
                "Country Code (ISO 3166-1)": country,
                "Jurisdiction of formation": _COUNTRY_NAMES[country],
                "Country sub-division code (ISO 3166-2)": "",
                "Entity Legal Form name Local name": local[i],
                "Language": _LANG_NAMES[lang],
                "Language Code (ISO 639-1)": lang,
                "Entity Legal Form name Transliterated name (per ISO 01-140-10)": translit[i],
                "Abbreviations Local language": abbr_local[i],
                "Abbreviations transliterated": abbr_translit[i],
                "Date created YYYY-MM-DD (ISO 8601)": "2020-05-01",
                "ELF Status ACTV/INAC": ("ACTV", "INAC")[i % 2]
                if i < 4
                else r.choice(("ACTV", "INAC")),
                "Modification": "",
                "Modification date YYYY-MM-DD (ISO 8601)": "",
                "Reason": "",
            }
        )
    for column in (
        "Entity Legal Form name Transliterated name (per ISO 01-140-10)",
        "Abbreviations Local language",
        "Abbreviations transliterated",
    ):
        out[4][column] = ""
    return out


def write_elf_release(data_dir: Path, version: str, rows: list[dict[str, str]]) -> Path:
    """A generated gleif_elf release: the real file's name and header, UTF-8 without BOM, every
    field quoted, plus `SHA256SUMS` and `MANIFEST.json`."""
    folder = data_dir / "releases" / "gleif_elf" / version
    folder.mkdir(parents=True)
    buf = io.StringIO(newline="")
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow(ELF_HEADER)
    w.writerows([[row[c] for c in ELF_HEADER] for row in rows])
    (folder / ELF_FILE).write_bytes(buf.getvalue().encode("utf-8"))
    write_sums_and_manifest(folder, "gleif_elf", version)
    return folder
