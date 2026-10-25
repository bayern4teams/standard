"""P0-S07 contract tests T01-T05: the classification loaders on the real releases
(10-phase-0.md P0-S07; 03-test-strategy.md §9, #116).

Each test loads one real release with `std refdata load` into its own fresh stdref
(`p0_s07_refdata.fresh_stdref`), then compares the stored ConceptRecords
(`ref.external_concept_version.content`) with what the test reads from the same file with its own
minimal parser (`csv`, `xml.etree`, openpyxl). Facts named by the plan (codes, titles, parents) are
checked against the file first, so the oracle itself is proven (L2).

Releases are requested through the locked `release_dir` (03 §9): a missing one fails with
`release <source>/<version> missing`.
"""

from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from p0_s07_refdata import (
    VERSIONS,
    fresh_stdref,
    load_first,
    names,
    parents,
    read_cip_csv,
    records,
    release_row,
)
from support.containers import PgServer, WorkDb, release_dir

# --------------------------------------------------------------------------- T01 ISCO-08

ISCO_FILE = "ISCO-08 EN.csv"
# 10-phase-0.md P0-S07: "Header verified".
ISCO_HEADER = [
    "ISCO_version",
    "major",
    "major_label",
    "sub_major",
    "sub_major_label",
    "minor",
    "minor_label",
    "unit",
    "description",
]
# ISCO-08 code widths per level (ILO ISCO-08 structure: major 1 digit, sub-major 2, minor 3, unit
# 4; the armed forces groups are 0, 01, 011, 0110).
ISCO_LEVELS = (("major", 1), ("sub_major", 2), ("minor", 3), ("unit", 4))


def _isco_rows(path: Path) -> list[dict[str, str]]:
    """The test's reader of the ILO file. The file is Windows-1252 (byte 0x92 is a right single
    quote); every code and the labels the test compares are ASCII, so only the decoding of a few
    labels depends on that choice."""
    text = path.read_bytes().decode("cp1252")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader)
    assert header == ISCO_HEADER, f"{ISCO_FILE} header {header} != the verified {ISCO_HEADER}"
    return [dict(zip(header, row, strict=True)) for row in reader if row]


@pytest.mark.refdata
def test_P0_S07_T01_isco08_groups_names_and_parents(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    version = VERSIONS["isco08"]
    folder = release_dir("isco08", version)
    rows = _isco_rows(folder / ISCO_FILE)

    # The test's own count: distinct ISCO-08 codes at the four levels. The file also holds
    # ISCO-88, -68 and -58 rows (column ISCO_version); authority isco08 takes the ISCO-08 rows.
    # The file lost the leading zero of the armed forces codes (`1` for `01`), restored by the
    # level width (open question in evidence/P0-S07/progress.md).
    isco08 = [r for r in rows if r["ISCO_version"] == "ISCO-08"]
    assert isco08, f"{ISCO_FILE} has no ISCO_version = 'ISCO-08' row"
    expected: set[str] = set()
    parent_of: dict[str, str] = {}
    for r in isco08:
        codes = [r[col].strip().zfill(width) for col, width in ISCO_LEVELS]
        expected.update(codes)
        for child, parent in zip(codes[1:], codes[:-1], strict=True):
            parent_of[child] = parent
    unit_2512 = [r for r in isco08 if r["unit"].strip() == "2512"]
    assert len(unit_2512) == 1, f"{ISCO_FILE}: {len(unit_2512)} ISCO-08 rows for unit 2512"
    title_2512 = unit_2512[0]["description"].strip()
    # The plan's fact, checked against the file (case aside: the file writes "Software Developers").
    assert title_2512.casefold() == "software developers", f"unit 2512 is {title_2512!r}"
    assert parent_of["2512"] == "251", f"the file gives 2512 the minor group {parent_of['2512']}"

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, "isco08", version)
        found = records(ref_url, "isco08", release_id)

    groups = {k for k, v in found.items() if v["concept_type"] == "isco_group"}
    assert len(groups) == len(expected), (
        f"{len(groups)} isco_group concepts != {len(expected)} distinct ISCO-08 codes at the four "
        f"levels of {ISCO_FILE}; missing {sorted(expected - groups)[:20]}, "
        f"unexpected {sorted(groups - expected)[:20]}"
    )
    assert groups == expected, (
        f"isco_group codes differ from the file: missing {sorted(expected - groups)[:20]}, "
        f"unexpected {sorted(groups - expected)[:20]}"
    )
    assert "2512" in found, "concept 2512 not loaded"
    titles = [text for text, kind in names(found["2512"]) if kind == "isco_title"]
    assert title_2512 in titles, (
        f"2512 has no name {title_2512!r} of kind isco_title; its isco_title names: {titles}"
    )
    assert parents(found["2512"]) == ["251"], f"2512 parents {parents(found['2512'])} != ['251']"


# --------------------------------------------------------------------------- T02 ISIC Rev.5

ISIC5_FILE = "ISIC_Rev_5_english_structure.csv"
ISIC5_HEADER = ["ISIC Rev 5 Code", "ISIC Rev 5 Title"]  # 10-phase-0.md P0-S07: "Header verified"


def _isic_rows(path: Path, header: list[str]) -> list[tuple[str, str]]:
    """(code, title) rows of a UNSD structure file. The files are not UTF-8 (ISIC Rev.5 has byte
    0xA0); Windows-1252 decodes them, and the codes are ASCII."""
    text = path.read_bytes().decode("cp1252")
    reader = csv.reader(io.StringIO(text, newline=""))
    found = next(reader)
    assert found == header, f"{path.name} header {found} != the verified {header}"
    return [(row[0].strip(), row[1]) for row in reader if row]


@pytest.mark.refdata
def test_P0_S07_T02_isic5_group_621_and_its_parents(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    version = VERSIONS["isic5"]
    folder = release_dir("isic5", version)
    rows = _isic_rows(folder / ISIC5_FILE, ISIC5_HEADER)
    codes = [code for code, _ in rows]
    assert "621" in codes and "62" in codes, f"{ISIC5_FILE} lacks 621 or 62"
    # The section of 62: the last section letter above it in the file (P0-S07 ISIC rule).
    section = None
    for code in codes[: codes.index("62")]:
        if code.isalpha():
            section = code
    assert section is not None, f"no section letter precedes 62 in {ISIC5_FILE}"
    title_621 = dict(rows)["621"]
    # ground-truth-guide.md §6.3: ISIC Rev.5 621 "Computer programming activities".
    assert "Computer programming" in title_621, f"the file titles 621 {title_621!r}"

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, "isic5", version)
        found = records(ref_url, "isic5", release_id)

    assert "621" in found, "concept 621 not loaded"
    assert found["621"]["concept_type"] == "isic5_code", found["621"]["concept_type"]
    texts = [text for text, _ in names(found["621"])]
    assert any("Computer programming" in (t or "") for t in texts), (
        f"621 has no name containing 'Computer programming': {texts}"
    )
    assert parents(found["621"]) == ["62"], f"621 parents {parents(found['621'])} != ['62']"
    assert "62" in found, "concept 62 not loaded"
    assert parents(found["62"]) == [section], (
        f"62 parents {parents(found['62'])} != [{section!r}] (the section letter above it)"
    )


# --------------------------------------------------------------------------- T03 CIP 2020

CIP_FILE = "CIPCode2020.csv"
# The distinct `Action` values of CIPCode2020.csv (listed first, as the plan's CIP rule asks),
# as retrieved on 2026-10-25. NCES documentation of the values: not checked (A3).
CIP_ACTIONS = {"No substantive changes", "New", "Moved from", "Moved to", "Deleted"}


@pytest.mark.refdata
def test_P0_S07_T03_cip2020_title_parents_and_no_excel_quotes(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    version = VERSIONS["cip2020"]
    folder = release_dir("cip2020", version)
    rows = read_cip_csv(folder / CIP_FILE)
    actions = {r["Action"] for r in rows}
    assert actions <= CIP_ACTIONS, (
        f"CIP Action values {sorted(actions - CIP_ACTIONS)} are not the documented ones: stop and "
        "ask the owner (10-phase-0.md P0-S07, CIP rule)"
    )
    by_code = {r["CIPCode"]: r for r in rows}
    assert {"11.0701", "11.07", "11"} <= by_code.keys(), f"{CIP_FILE} lacks 11.0701, 11.07 or 11"
    raw_title = by_code["11.0701"]["CIPTitle"]
    title = raw_title[:-1] if raw_title.endswith(".") else raw_title  # one trailing period
    assert title == "Computer Science", f"the file titles 11.0701 {raw_title!r}"

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, "cip2020", version)
        found = records(ref_url, "cip2020", release_id)

    assert "11.0701" in found, "concept 11.0701 not loaded"
    assert found["11.0701"]["concept_type"] == "cip_code", found["11.0701"]["concept_type"]
    titles = [text for text, kind in names(found["11.0701"]) if kind == "cip_title"]
    assert titles == ["Computer Science"], (
        f"11.0701 cip_title names {titles} != ['Computer Science'] (trailing period removed)"
    )
    assert parents(found["11.0701"]) == ["11.07"], f"11.0701 parents {parents(found['11.0701'])}"
    assert "11.07" in found, "concept 11.07 not loaded"
    assert parents(found["11.07"]) == ["11"], f"11.07 parents {parents(found['11.07'])}"
    quoted_ids = sorted(k for k in found if "=" in k or '"' in k)
    assert not quoted_ids, f'external_ids still hold the ="…" wrapper: {quoted_ids[:10]}'
    quoted = sorted(
        (k, text) for k, rec in found.items() for text, _ in names(rec) if '="' in (text or "")
    )
    assert not quoted, f"{len(quoted)} names contain '=\"', e.g. {quoted[:5]}"


# --------------------------------------------------------------------------- T04 ISCED-F 2013

ISCEDF_FILE = "ISCEDF13.xml"
SDMX = {
    "s": "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure",
    "c": "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common",
}
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
# P0-S07 ISCED-F rule: parents by code length, e.g. F06 -> F061 -> F0613 (2, 3, 4 digits).
ISCEDF_FIELD = re.compile(r"^F\d{2,4}$")


def _iscedf_codes(path: Path) -> list[tuple[str, list[str]]]:
    """(id, English names) of every `s:Code` element, read with xml.etree."""
    root = ET.parse(path).getroot()
    return [
        (
            code.get("id", ""),
            [n.text or "" for n in code.findall("c:Name", SDMX) if n.get(XML_LANG) == "en"],
        )
        for code in root.iter(f"{{{SDMX['s']}}}Code")
    ]


def _aggregate(code: str, english: list[str]) -> bool:
    """The plan's exclusion rule (reference-data-setup §4.5): TOTAL, combined codes (`_`), codes
    ending in NFD/nfd, or "not further defined" in the English name."""
    return (
        code == "TOTAL"
        or "_" in code
        or code.endswith(("NFD", "nfd"))
        or any("not further defined" in n.lower() for n in english)
    )


@pytest.mark.refdata
def test_P0_S07_T04_iscedf_aggregates_flagged_not_loaded(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    version = VERSIONS["iscedf2013"]
    folder = release_dir("iscedf2013", version)
    codes = _iscedf_codes(folder / ISCEDF_FILE)
    assert codes, f"no s:Code element in {ISCEDF_FILE}"
    aggregates = sorted(c for c, en in codes if _aggregate(c, en))
    fields = sorted(c for c, en in codes if not _aggregate(c, en))

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, "iscedf2013", version)
        found = records(ref_url, "iscedf2013", release_id)
        row = release_row(ref_url, "iscedf2013", version)

    assert row is not None
    bad = sorted(k for k in found if "TOTAL" in k or "_" in k)
    assert not bad, f"aggregate codes loaded as concepts: {bad}"
    counts = row["counts"]
    assert isinstance(counts, dict) and "aggregate_code" in counts, (
        f"authority_release.counts has no 'aggregate_code' count: {counts}"
    )
    flagged = counts["aggregate_code"]
    assert flagged + len(found) == len(codes), (
        f"{flagged} flagged aggregate codes + {len(found)} loaded concepts != {len(codes)} s:Code "
        f"elements in {ISCEDF_FILE}"
    )
    assert flagged == len(aggregates), (
        f"{flagged} flagged aggregate codes != {len(aggregates)} by the plan's rule: {aggregates}"
    )
    # "The exact code pattern is asserted by the first test; any other pattern means stop and ask."
    other = [c for c in fields if not ISCEDF_FIELD.match(c)]
    assert not other, (
        f"ISCED-F codes outside the pattern F + 2-4 digits: {other}: stop and ask the owner "
        "(10-phase-0.md P0-S07, ISCED-F rule)"
    )


# --------------------------------------------------------------------------- T05 NAICS 2022

NAICS_INDEX_FILE = "2022_NAICS_Index_File.xlsx"


@pytest.mark.refdata
def test_P0_S07_T05_naics2022_index_entries(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    import openpyxl
    import psycopg

    version = VERSIONS["naics2022"]
    folder = release_dir("naics2022", version)
    # The test's count: data rows of the index file (rows after the header row that hold any
    # value) minus rows with an empty description. The description column is found by its header
    # text (header row of the file retrieved on 2026-10-25: `NAICS22`, `INDEX ITEM DESCRIPTION`).
    wb = openpyxl.load_workbook(folder / NAICS_INDEX_FILE, read_only=True, data_only=True)
    sheet_rows = list(wb.worksheets[0].iter_rows(values_only=True))
    wb.close()
    assert sheet_rows, f"{NAICS_INDEX_FILE} is empty"
    header = [str(h or "").strip() for h in sheet_rows[0]]
    desc_cols = [i for i, h in enumerate(header) if "description" in h.lower()]
    assert len(desc_cols) == 1, (
        f"{NAICS_INDEX_FILE} header {header} has {len(desc_cols)} description columns, not 1: "
        "stop and ask"
    )
    col = desc_cols[0]
    data = [r for r in sheet_rows[1:] if any(v is not None and str(v).strip() for v in r)]
    empty = [r for r in data if col >= len(r) or r[col] is None or not str(r[col]).strip()]
    expected = len(data) - len(empty)
    assert expected > 0, f"{NAICS_INDEX_FILE} has no index entry with a description"

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, "naics2022", version)
        query = (
            "SELECT count(*) FROM ref.external_concept_version v "
            "CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') n "
            "WHERE v.release_id = %s AND n->>'kind' = 'naics_index'"
        )
        with psycopg.connect(ref_url, autocommit=True) as conn:
            got = conn.execute(query, [release_id]).fetchone()
    assert got is not None
    assert got[0] == expected, (
        f"{got[0]} names of kind naics_index != {expected} ({len(data)} data rows of "
        f"{NAICS_INDEX_FILE} minus {len(empty)} with an empty description)"
    )
