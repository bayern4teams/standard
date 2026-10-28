"""Shared helpers of the P0-S10 contract tests (10-phase-0.md P0-S10, GeoNames).

The staging-flow helpers of P0-S07 are reused, not copied (F5): a fresh migrated stdref per test,
`std refdata load` in a subprocess, the test's own SQL on `ref.*`
(`tests/contract/p0_s07/p0_s07_refdata.py`). This module adds the test's own readers of the
GeoNames dump files: `readme.txt`, `allCountries.zip`, `alternateNamesV2.zip` and `countryInfo.txt`.

The real release comes from `STD_DATA_DIR/releases/geonames/<version>/` through the locked
`support.containers.release_dir` (03 §9), which fails with `release geonames/<version> missing`.
The GeoNames version is the fetch date (reference-data-setup §4.8, `V=$(date +%F)`), so it is not
fixed: the tests use the newest GeoNames folder with a `MANIFEST.json` (ISO dates sort as text).

Nothing here imports `standard.*`. Expected values come from the plan text and the release files,
read with the test's own minimal parsers (`zipfile`, `str.split`) (L2). The dump is tab-delimited
UTF-8 text without quoting (readme.txt), so a row is `line.split("\t")`, never `csv` (names may
hold quote characters). The two large files are streamed line by line over the zip member, never
read fully.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from support.containers import release_dir, std_data_dir

SOURCE = "geonames"

# 10-phase-0.md P0-S10: the concept types.
FEATURE_TYPE = "geonames_feature"
COUNTRY_TYPE = "geonames_country"

# 10-phase-0.md P0-S10: the columns of alternateNamesV2, as the plan lists them.
PLAN_ALTERNATE_COLUMNS = [
    "alternateNameId",
    "geonameid",
    "isolanguage",
    "alternate name",
    "isPreferredName",
    "isShortName",
    "isColloquial",
    "isHistoric",
    "from",
    "to",
]

# 10-phase-0.md P0-S10 (#125): alternate names with these `isolanguage` values are excluded.
EXCLUDED_ISOLANGUAGE = ("link", "wkdt", "post")


def geonames_version() -> str:
    """The newest GeoNames version folder with a MANIFEST.json, or the placeholder `<date>` (then
    `release_dir` fails with `release geonames/<date> missing`)."""
    data_dir = std_data_dir()
    base = data_dir / "releases" / SOURCE if data_dir else None
    found = (
        sorted(p.name for p in base.iterdir() if (p / "MANIFEST.json").is_file())
        if base is not None and base.is_dir()
        else []
    )
    return found[-1] if found else "<date>"


def geonames_release() -> tuple[Path, str]:
    """(folder, version) of the GeoNames release, through the locked release_dir (03 §9)."""
    version = geonames_version()
    return release_dir(SOURCE, version), version


# --------------------------------------------------------------------------- readme.txt

_FIELD = re.compile(r"^([A-Za-z][A-Za-z0-9 ]*?)\s*:")


def _readme_fields(lines: list[str], heading: str) -> list[str]:
    """The field names of the readme table under the line that starts with `heading`: after the
    `---` underline, one `name : description` line per field up to the first blank line."""
    starts = [i for i, ln in enumerate(lines) if ln.strip().startswith(heading)]
    assert len(starts) == 1, f"readme.txt: expected one line starting {heading!r}, found {starts}"
    i = starts[0] + 1
    assert i < len(lines) and set(lines[i].strip()) == {"-"}, (
        f"readme.txt: no `---` underline below {heading!r}"
    )
    fields: list[str] = []
    for ln in lines[i + 1 :]:
        if not ln.strip():
            break
        m = _FIELD.match(ln)
        assert m, f"readme.txt: a line under {heading!r} is not `name : description`: {ln!r}"
        fields.append(m.group(1).strip())
    return fields


def readme_columns(folder: Path) -> dict[str, list[str]]:
    """{"allCountries": [...], "alternateNamesV2": [...]}: the column lists of readme.txt, in file
    order. allCountries uses the main 'geoname' table ("allCountries.zip : all countries combined
    in one file, see 'geoname' table for columns"); alternateNamesV2 uses 'alternate names'."""
    lines = (folder / "readme.txt").read_text(encoding="utf-8").splitlines()
    return {
        "allCountries": _readme_fields(lines, "The main 'geoname' table has the following fields"),
        "alternateNamesV2": _readme_fields(lines, "The table 'alternate names'"),
    }


# --------------------------------------------------------------------------- the dump files


def tsv_rows(zip_path: Path, member: str) -> Iterator[list[str]]:
    """The rows of `member` in `zip_path`, streamed: one `split("\\t")` per line, UTF-8, the line
    end removed. Empty lines are not rows."""
    with zipfile.ZipFile(zip_path) as zf:
        names = [i.filename for i in zf.infolist() if not i.is_dir()]
        assert member in names, f"{zip_path.name}: no member {member!r}; members are {names}"
        with zf.open(member) as raw:
            for line in io.TextIOWrapper(raw, encoding="utf-8", newline="\n"):
                line = line.rstrip("\n").rstrip("\r")
                if line:
                    yield line.split("\t")


def all_countries(folder: Path) -> Iterator[list[str]]:
    return tsv_rows(folder / "allCountries.zip", "allCountries.txt")


def alternate_names(folder: Path) -> Iterator[list[str]]:
    return tsv_rows(folder / "alternateNamesV2.zip", "alternateNamesV2.txt")


def country_info(folder: Path) -> tuple[list[str], list[list[str]]]:
    """(header, data rows) of countryInfo.txt. Comment lines start with `#`; the header is the last
    comment line (`#ISO<TAB>ISO3<TAB>...`), without its `#`."""
    header: list[str] = []
    rows: list[list[str]] = []
    for line in (folder / "countryInfo.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            header = line[1:].split("\t")
        elif line.strip():
            rows.append(line.split("\t"))
    assert header[:3] == ["ISO", "ISO3", "ISO-Numeric"] and "geonameid" in header, (
        f"countryInfo.txt: the last comment line is not the column header: {header}"
    )
    assert all(len(r) == len(header) for r in rows), (
        f"countryInfo.txt: rows with a field count other than the header's {len(header)}: "
        f"{sorted({len(r) for r in rows})}"
    )
    return header, rows


# --------------------------------------------------------------------------- SQL

CONCEPTS_SQL = (
    "SELECT ec.external_id, ec.concept_type, v.content "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "WHERE a.code = %s AND v.release_id = %s AND ec.external_id = ANY(%s)"
)

# Names of the release's concepts per kind, read from the stored ConceptRecord (P0-S07).
KIND_COUNT_SQL = (
    "SELECT n.value->>'kind' AS kind, count(*) "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') AS n(value) "
    "WHERE a.code = %s AND v.release_id = %s "
    "GROUP BY 1 ORDER BY 1"
)


def concepts(ref_url: str, release_id: int, external_ids: list[str]) -> dict[str, dict[str, Any]]:
    """external_id -> {concept_type, content (the stored ConceptRecord)} of a GeoNames release."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(CONCEPTS_SQL, [SOURCE, release_id, external_ids]).fetchall()
    found: dict[str, dict[str, Any]] = {}
    for external_id, concept_type, content in rows:
        assert isinstance(content, dict), (
            f"external_concept_version.content of {external_id!r} is not a JSON object "
            "(a ConceptRecord, P0-S07)"
        )
        found[external_id] = {"concept_type": concept_type, "content": content}
    return found


def name_kind_counts(ref_url: str, release_id: int) -> dict[str, int]:
    """kind -> number of names of that kind over every concept of the release."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(KIND_COUNT_SQL, [SOURCE, release_id]).fetchall()
    return {str(k): int(n) for k, n in rows}
