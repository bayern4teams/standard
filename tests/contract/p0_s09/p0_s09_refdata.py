"""Shared helpers of the P0-S09 contract tests (10-phase-0.md P0-S09).

The staging-flow helpers of P0-S07 are reused, not copied (F5): a fresh migrated stdref per test,
`std refdata load` in a subprocess, the test's own SQL on `ref.*`
(`tests/contract/p0_s07/p0_s07_refdata.py`). This module adds the test's own readers of the GLEIF
golden-copy zips, the ELF code list and the ROR zip.

Real releases come from `STD_DATA_DIR/releases/<source>/<version>/` through the locked
`support.containers.release_dir` (03 §9), which fails with `release <source>/<version> missing`.
The GLEIF version is the API's `publish_date` (reference-data-setup §4.6), so it is not fixed: the
tests use the newest GLEIF folder with a `MANIFEST.json` (publish dates sort as text).

Nothing here imports `standard.*`. Expected values come from the plan text and the release files,
read with the test's own minimal parsers (`csv`, `zipfile`, `json`) (L2). The 5 GB GLEIF CSV is
streamed with `csv.reader` over the zip member, never read fully.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from support.containers import release_dir, std_data_dir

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
RR_PARENT_TYPE = "IS_DIRECTLY_CONSOLIDATED_BY"  # 10-phase-0.md P0-S09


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


def ror_records(folder: Path) -> list[dict[str, Any]]:
    """The records of "the v2 JSON in the zip" (10-phase-0.md P0-S09), read with `json`.

    ponytail: the member is the one `.json` member whose name does not contain `schema_v1`
    (ROR zips may also carry a v1-schema copy); the zip's layout was not checked here (the ROR
    download answered 403 in the cloud). Any other layout fails, naming the members: stop and ask.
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
