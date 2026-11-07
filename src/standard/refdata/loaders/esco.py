"""ESCO loader (10-phase-0.md P0-S08, ESCO rules)."""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from pathlib import Path

from standard.refdata.loaders import LoaderError, columns, csv_dicts, csv_text_rows, read_text
from standard.refdata.stage import ConceptRecord, Name, Parsed, Rel

ENCODING = "utf-8-sig"
HEADERS = {  # file prefix -> header, "per ESCO's published CSV format" (the plan; T01 checks it)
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
        "naceCode",  # read, never stored: a NACE link is a separate decision (ESCO-1, G-NACE)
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
CONCEPT_TYPES = {"occupations": "esco_occupation", "skills": "esco_skill"}
LABEL_KINDS = (("altLabels", "esco_alt"), ("hiddenLabels", "esco_hidden"))
ISCO_GROUP = re.compile(
    r"^(?:http://data\.europa\.eu/esco/isco/C)?([0-9]{4})$"
)  # not \d: that takes full-width digits
ISCED_F = re.compile(r"^http://data\.europa\.eu/esco/isced-f/([0-9]{2,4})$")
PILLAR_FILE = re.compile(r"^broaderRelationsSkillPillar(_[^_]+)?\.csv$")


def language_files(folder: Path, prefix: str) -> dict[str, Path]:
    """{lang: path} of the `<prefix>_<lang>.csv` files of the release."""
    found = {}
    for path in sorted(folder.iterdir()):
        m = re.fullmatch(re.escape(prefix) + r"_([^_]+)\.csv", path.name)
        if m:
            found[m.group(1)] = path
    return found


def isco_code(value: str, uri: str) -> str:
    m = ISCO_GROUP.match(value.strip())
    if m is None:
        raise LoaderError(
            f"iscoGroup {value!r} of {uri} is neither a 4-digit code nor "
            "http://data.europa.eu/esco/isco/C + 4 digits. Fix: stop and ask the owner; the file "
            "format changed"
        )
    return m.group(1)


def modified(row: dict[str, str], name: str) -> datetime:
    try:
        return datetime.fromisoformat(row["modifiedDate"].strip())
    except ValueError:
        raise LoaderError(
            f"{name}: modifiedDate {row['modifiedDate']!r} of {row['conceptUri']} is not an ISO "
            "8601 time, so the latest row cannot be chosen. Fix: stop and ask the owner"
        ) from None


def latest_rows(data: list[dict[str, str]], name: str) -> list[dict[str, str]]:
    """One row per conceptUri (ESCO-2, owner 2026-11-05: rows with the same conceptUri are one
    concept, the row with the latest `modifiedDate` wins). Two different rows with the same time
    cannot be ordered: the load stops."""
    kept: dict[str, dict[str, str]] = {}
    for row in data:
        old = kept.setdefault(row["conceptUri"], row)
        if old is row:
            continue
        a, b = modified(old, name), modified(row, name)
        if a == b and old != row:
            raise LoaderError(
                f"{name}: {row['conceptUri']} is on two different rows with the same "
                f"modifiedDate {row['modifiedDate']!r}. Fix: stop and ask the owner"
            )
        if b > a:
            kept[row["conceptUri"]] = row
    return list(kept.values())


def same(seen: dict[str, str], uri: str, name: str, value: str) -> None:
    """Attributes are the same in every language file; a difference means the file changed."""
    if seen.setdefault(uri, value) != value:
        raise LoaderError(
            f"{name} of {uri} is {seen[uri]!r} in one language file and {value!r} in another. "
            "Fix: stop and ask the owner; the file format changed"
        )


def parse(folder: Path) -> Parsed:
    records: dict[str, ConceptRecord] = {}
    names: dict[str, dict[tuple[str, str, str], None]] = {}  # distinct (lang, kind, text)
    isco_group: dict[str, str] = {}
    esco_code: dict[str, str] = {}
    rows = 0
    for prefix, header in HEADERS.items():
        files = language_files(folder, prefix)
        if not files:
            raise LoaderError(
                f"no {prefix}_<lang>.csv in the release. Fix: run `register-manual` again with "
                "the files of the ESCO download"
            )
        for lang, path in files.items():
            data = csv_dicts(path, ENCODING, header)
            rows += len(data)
            for row in latest_rows(data, path.name):
                uri = row["conceptUri"]
                if row["status"] != "released":
                    raise LoaderError(
                        f"{path.name}: {uri} has status {row['status']!r}, not 'released'. Fix: "
                        "stop and ask the owner; the plan names no other status"
                    )
                if uri not in records:
                    records[uri] = ConceptRecord(
                        authority="esco",
                        external_id=uri,
                        concept_type=CONCEPT_TYPES[prefix],
                        names=[],
                    )
                    names[uri] = {}
                record = records[uri]
                if record.concept_type != CONCEPT_TYPES[prefix]:
                    raise LoaderError(f"{uri} is in both occupations and skills files")
                if prefix == "occupations":
                    group = row["iscoGroup"].strip()
                    same(isco_group, uri, "iscoGroup", group)
                    same(esco_code, uri, "code", row["code"].strip())
                labels = [("esco_preferred", row["preferredLabel"])]
                labels += [
                    (kind, line) for col, kind in LABEL_KINDS for line in row[col].split("\n")
                ]
                for kind, text in labels:
                    if text := text.strip():
                        names[uri][(lang, kind, text)] = None
    for uri, record in records.items():
        record.names = [Name(text=t, lang=lang, kind=kind) for lang, kind, t in names[uri]]
        if record.concept_type == "esco_occupation":
            record.attributes = {"isco_group": isco_group[uri], "esco_code": esco_code[uri]}
            record.relations = [
                Rel(
                    type="parent",
                    target_authority="isco08",
                    target_external_id=isco_code(isco_group[uri], uri),
                )
            ]
    counts = skill_parents(folder, records)
    return Parsed(
        records=list(records.values()),
        crosswalks=[],
        rows=rows,
        expected=len(records),
        counts=counts,
    )


def skill_parents(folder: Path, records: dict[str, ConceptRecord]) -> dict[str, int]:
    """The pairs of `broaderRelationsSkillPillar[_<lang>].csv`, if the file exists: skill -> skill
    is a parent; skill -> `isced-f/<digits>` is a parent in iscedf2013, `F<digits>` (ESCO-4, -7);
    any other row (a child that is no skill, a parent that is neither a skill nor isced-f: skill
    groups) is skipped and counted (ESCO-5): the returned counts are the distinct skipped pairs and
    the skipped rows. ponytail: the plan does not give this file's header (UNVERIFIED), so the
    columns are found by the names `conceptUri` and `broaderUri`."""
    skipped: set[tuple[str, str]] = set()
    skipped_rows = 0
    for path in sorted(p for p in folder.iterdir() if PILLAR_FILE.match(p.name)):
        for child, parent in pillar_pairs(path):
            if (c := records.get(child)) is None or c.concept_type != "esco_skill":
                skipped.add((child, parent))
                skipped_rows += 1
            elif (p := records.get(parent)) is not None and p.concept_type == "esco_skill":
                if parent not in c.parents:
                    c.parents.append(parent)
            elif m := ISCED_F.match(parent):
                rel = Rel(
                    type="parent", target_authority="iscedf2013", target_external_id="F" + m[1]
                )
                if rel not in c.relations:
                    c.relations.append(rel)
            else:
                skipped.add((child, parent))
                skipped_rows += 1
    if not skipped_rows:
        return {}
    return {"skill_pillar_skipped": len(skipped), "skill_pillar_skipped_rows": skipped_rows}


def pillar_pairs(path: Path) -> list[tuple[str, str]]:
    text = read_text(path, ENCODING)
    header = next(csv.reader(io.StringIO(text, newline="")), [])
    child, parent = columns(header, path.name, "conceptUri", "broaderUri")
    return [(row[child], row[parent]) for row in csv_text_rows(text, path.name, header)]


PARSERS = {"esco": parse}
