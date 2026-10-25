"""P0-S06 contract test T01: the source registry and the authority rows (10-phase-0.md P0-S06).

The registry `refdata/sources.py` has no CLI of its own, so T01 imports it (03 §1.1, a pure data
module) in the test body, so that a missing module fails the test, not collection (03 §2). The
plan names the class `Source` but not the variable that holds the entries, so the test collects
every `Source` instance among the module's globals, directly or inside a list, tuple, set or dict.

Expected values come from the plan text (L2):

- the sources of reference-data-setup.md §1, each identified by the authority code the plan gives
  for it; the §1 row "ESCO -> O*NET-SOC crosswalk" has no authority of its own (it links two), so
  it is identified by its file URL from §4.2 (`files` are "exactly as in §4");
- the 24 authority codes of the plan, checked with the test's own SQL in `ref.authority` (D1)
  after `std db migrate` (the `refdb` fixture, requested in the test body as in P0-S04).
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from support.containers import PgServer
from support.evidence import save_sql

# 10-phase-0.md P0-S06: "Authority codes, matching the ground-truth label format".
AUTHORITY_CODES = (
    "esco",
    "isco08",
    "onet",
    "cip2020",
    "cip2010",
    "statcan_cip_iscedf",
    "iscedf2013",
    "isced2011",
    "isic5",
    "isic4",
    "nace2",
    "nace21",
    "naics2022",
    "naics2017",
    "gleif",
    "gleif_elf",
    "ror",
    "geonames",
    "cpe",
    "linguist",
    "iso639_3",
    "psl",
    "wikidata",
    "std_vocab",
)

# reference-data-setup.md §1, row by row: the source and the authority code the plan gives it.
SECTION1_AUTHORITIES = {
    "ESCO v1.2.1": "esco",
    "ISCO-08 (ILO)": "isco08",
    "O*NET 31.0": "onet",
    "CIP 2020 (+ CIP->SOC 2018 crosswalk)": "cip2020",
    "ISCED-F 2013": "iscedf2013",
    "ISCED 2011": "isced2011",
    "ISIC Rev.5 (+ notes, Rev.4<->Rev.5)": "isic5",
    "NACE Rev.2": "nace2",
    "NACE Rev.2.1": "nace21",
    "NAICS 2022 (+ index file)": "naics2022",
    "GLEIF LEI + parent relationships": "gleif",
    "ISO 20275 ELF legal forms": "gleif_elf",
    "ROR v2.14": "ror",
    "NIST CPE": "cpe",
    "GitHub linguist": "linguist",
    "GeoNames": "geonames",
    "ISO 639-3 (SIL tables)": "iso639_3",
    "Public Suffix List": "psl",
    "Wikidata extract": "wikidata",
}
# reference-data-setup.md §1 row "ESCO -> O*NET-SOC crosswalk (O*NET site)", file URL from §4.2.
SECTION1_FILES = {
    "ESCO -> O*NET-SOC crosswalk": "https://www.onetcenter.org/crosswalks/esco/ESCO_to_ONET-SOC.xlsx",
}

# 10-phase-0.md P0-S06: the fields of a `Source` entry and the allowed version probes.
SOURCE_FIELDS = (
    "code",
    "authority_code",
    "files",
    "manual",
    "cadence",
    "version_probe",
    "license",
    "attribution",
)
VERSION_PROBES = {
    "last_modified",
    "etag",
    "gleif_api",
    "github_release",
    "listing_date",
    "page_version",
}

AUTHORITY_SQL = "SELECT code FROM ref.authority ORDER BY code"


def _entries() -> list[Any]:
    """Every `Source` instance among the globals of `standard.refdata.sources`."""
    from standard.refdata import sources

    source_cls = sources.Source
    found: dict[int, Any] = {}

    def visit(value: object) -> None:
        if isinstance(value, source_cls):
            found.setdefault(id(value), value)
        elif isinstance(value, dict):
            for v in value.values():
                visit(v)
        elif isinstance(value, (list, tuple, set, frozenset)):
            for v in value:
                visit(v)

    for name, value in vars(sources).items():
        if not name.startswith("__"):
            visit(value)
    return list(found.values())


def test_P0_S06_T01_registry_covers_section1_and_authorities_exist(
    request: pytest.FixtureRequest,
) -> None:
    entries = _entries()
    assert entries, "standard.refdata.sources holds no Source entry"

    for e in entries:
        lacks = [f for f in SOURCE_FIELDS if not hasattr(e, f)]
        assert not lacks, f"Source entry {getattr(e, 'code', e)!r} lacks {lacks} (P0-S06)"
        assert e.version_probe in VERSION_PROBES, (
            f"Source {e.code!r}: version_probe {e.version_probe!r} "
            f"is not one of {sorted(VERSION_PROBES)}"
        )
        assert e.authority_code in AUTHORITY_CODES, (
            f"Source {e.code!r}: authority_code {e.authority_code!r} "
            "is not an authority code of the plan"
        )

    by_authority = {e.authority_code for e in entries}
    missing = {s: a for s, a in SECTION1_AUTHORITIES.items() if a not in by_authority}
    assert not missing, f"no registry entry for these reference-data-setup §1 sources: {missing}"

    all_files = {url for e in entries for url in e.files}
    missing_files = {s: u for s, u in SECTION1_FILES.items() if u not in all_files}
    assert not missing_files, (
        f"no registry entry lists these §1 sources' files (§4): {missing_files}"
    )

    refdb: PgServer = request.getfixturevalue("refdb")
    with psycopg.connect(refdb.admin_url("stdref")) as conn:
        rows = conn.execute(AUTHORITY_SQL).fetchall()
    save_sql("t01_authority_codes", AUTHORITY_SQL, [(len(rows),)])
    codes = {r[0] for r in rows}
    absent = [c for c in AUTHORITY_CODES if c not in codes]
    assert not absent, (
        f"ref.authority lacks {absent} after `std db migrate` "
        "(migration stdref/0002_authorities.sql, P0-S06)"
    )
