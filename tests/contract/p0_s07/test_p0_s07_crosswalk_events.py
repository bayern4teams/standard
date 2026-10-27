"""P0-S07 contract tests T09-T10: the ISIC Rev.4 -> Rev.5 crosswalk and the release events
(10-phase-0.md P0-S07; design.md D20a, D35).

T09 loads the real isic4 and isic5 releases (isic4 first, so the Rev.4 side of the crosswalk can
resolve) and compares `ref.concept_crosswalk` with the pairs the test reads from the correspondence
workbook with openpyxl. Its negative half copies both releases into a temporary `STD_DATA_DIR` and
adds one row with a Rev.4 code that the Rev.4 structure file does not have (generated, 03 §9).

Crosswalk rows whose other authority has no active release are deferred, not unresolved, and load
when that authority activates (#192): the NACE rows of isic4 stay deferred in T09 and T10 (NACE is
behind gate G-NACE); unresolved means the other authority is active but lacks the code.

T10 loads every release of this step that the P0-S06 registry downloads (NACE is gated), then
checks `work.decision_event` and `ref.applied_event` with its own SQL. An event belongs to a
release when `subject_kind = 'release'` and `subject_id` is the release_id (#196).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from random import Random

import psycopg
import pytest
from p0_s07_refdata import (
    VERSIONS,
    copy_release,
    events,
    fresh_stdref,
    load,
    load_first,
    out,
    release_row,
    write_sums_and_manifest,
)
from support.containers import PgServer, WorkDb, release_dir

XWALK_FILE = "ISIC_Rev4_to_ISIC_Rev5_Correspondence_Table-17Jan2025.xlsx"
# The header row of the correspondence sheet as retrieved on 2026-10-25 ("the test asserts the
# header row", P0-S07 crosswalk rule).
XWALK_HEADER = (
    "ISIC Rev. 4 Code including Section",
    "ISIC Rev. 4 Code",
    "ISIC Rev. 4 Title",
    "ISIC Rev. 5 Code including Section",
    "ISIC Rev. 5 Code",
    "ISIC Rev. 5 Title",
    "Type of change in GSIM (blank means no change)",
    "Description of Change",
)
REV4, REV5 = XWALK_HEADER.index("ISIC Rev. 4 Code"), XWALK_HEADER.index("ISIC Rev. 5 Code")
ISIC4_FILE = "ISIC_Rev_4_english_structure.Txt"

CROSSWALK_SQL = (
    "SELECT f.external_id, fa.code, t.external_id, ta.code "
    "FROM ref.concept_crosswalk x "
    "JOIN ref.external_concept f ON f.concept_id = x.from_concept "
    "JOIN ref.authority fa ON fa.authority_id = f.authority_id "
    "JOIN ref.external_concept t ON t.concept_id = x.to_concept "
    "JOIN ref.authority ta ON ta.authority_id = t.authority_id "
    "WHERE x.source_code = %s"
)


def _code(value: object) -> str:
    """An ISIC class code from a cell: a number stored by the workbook gets back its 4 digits."""
    return f"{value:04d}" if isinstance(value, int) else str(value).strip()


def _pairs(path: Path) -> list[tuple[str, str]]:
    """(Rev.4 code, Rev.5 code) of every data row of the correspondence sheet (the first sheet)."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    wb.close()
    assert rows, f"{path.name}: the first sheet is empty"
    assert tuple(rows[0][: len(XWALK_HEADER)]) == XWALK_HEADER, (
        f"{path.name} header {rows[0]} != {XWALK_HEADER}"
    )
    data = [r for r in rows[1:] if any(v is not None and str(v).strip() for v in r)]
    return [(_code(r[REV4]), _code(r[REV5])) for r in data]


def _crosswalk(ref_url: str, source_code: str) -> list[tuple[str, str, str, str]]:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return [tuple(r) for r in conn.execute(CROSSWALK_SQL, [source_code]).fetchall()]


@pytest.mark.refdata
def test_P0_S07_T09_isic4_isic5_crosswalk_rows_resolve(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    import openpyxl

    v4, v5 = VERSIONS["isic4"], VERSIONS["isic5"]
    f4, f5 = release_dir("isic4", v4), release_dir("isic5", v5)
    pairs = _pairs(f5 / XWALK_FILE)
    assert pairs, f"{XWALK_FILE} has no data row"

    with fresh_stdref(refdb, work_db, tmp_path / "env", f4.parents[2]) as (env, ref_url):
        load_first(env, ref_url, "isic4", v4)
        load_first(env, ref_url, "isic5", v5)
        rows = _crosswalk(ref_url, "isic4_isic5")
        row5 = release_row(ref_url, "isic5", v5)

    assert len(rows) == len(pairs), (
        f"{len(rows)} isic4_isic5 crosswalk rows != {len(pairs)} data rows of {XWALK_FILE}"
    )
    wrong_side = [r for r in rows if (r[1], r[3]) != ("isic4", "isic5")]
    assert not wrong_side, f"crosswalk rows not from isic4 to isic5 concepts: {wrong_side[:10]}"
    got = Counter((r[0], r[2]) for r in rows)
    want = Counter(pairs)
    assert got == want, (
        f"crosswalk pairs differ from the file: missing {sorted((want - got).elements())[:10]}, "
        f"unexpected {sorted((got - want).elements())[:10]}"
    )
    assert row5 is not None
    counts = row5["counts"]
    assert isinstance(counts, dict) and "unresolved" in counts, (
        f"authority_release.counts of isic5 has no 'unresolved' list: {counts}"
    )
    assert len(counts["unresolved"]) == 0, f"unresolved codes listed: {counts['unresolved']}"

    # Negative half: one generated row whose Rev.4 code is not in the Rev.4 structure file.
    known4 = {
        line.split(",", 1)[0].strip().strip('"')
        for line in (f4 / ISIC4_FILE).read_bytes().decode("cp1252").splitlines()[1:]
    }
    bad = f"{rng.randrange(10000):04d}"
    while bad in known4:
        bad = f"{rng.randrange(10000):04d}"
    data2 = tmp_path / "data2"
    copy_release(f4, data2, "isic4", v4)
    c5 = copy_release(f5, data2, "isic5", v5)
    wb = openpyxl.load_workbook(c5 / XWALK_FILE)
    ws = wb.worksheets[0]
    to5 = rng.choice(pairs)[1]
    ws.append([f"X{bad}", bad, "generated row", f"X{to5}", to5, "generated row", "", ""])
    wb.save(c5 / XWALK_FILE)
    write_sums_and_manifest(c5, "isic5", v5)

    with fresh_stdref(refdb, work_db, tmp_path / "env2", data2) as (env2, ref2):
        load_first(env2, ref2, "isic4", v4)
        r = load(env2, "isic5", v5)
        row = release_row(ref2, "isic5", v5)

    assert row is not None, f"no isic5 release row after the load:\n{out(r)[-2000:]}"
    assert row["status"] == "rejected", (
        f"isic5 with the unresolved Rev.4 code {bad} ended {row['status']!r}, not 'rejected' "
        f"(validation fails when unresolved > 0):\n{out(r)[-2000:]}"
    )
    unresolved = row["counts"].get("unresolved") if isinstance(row["counts"], dict) else None
    assert unresolved and bad in json.dumps(unresolved), (
        f"counts.unresolved does not list {bad}: {unresolved}"
    )
    assert bad in out(r), f"the load's message does not name the unresolved code {bad}:\n{out(r)}"


# Every source of this step whose files the P0-S06 registry downloads, isic4 before isic5 (T09)
# and before naics2022 (its NAICS 2017 -> ISIC Rev.4 concordance; rows with NAICS code `0` are a
# documented exclusion, #193). NACE is behind gate G-NACE, so the NACE rows of isic4 are deferred
# (#192) and isic4 still activates.
T10_SOURCES = ("isco08", "isic4", "isic5", "naics2022", "cip2020", "iscedf2013", "isced2011")


@pytest.mark.refdata
def test_P0_S07_T10_release_events_and_applied_activation(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folders = {s: release_dir(s, VERSIONS[s]) for s in T10_SOURCES}
    data_dir = folders["isco08"].parents[2]

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        loaded = {s: load_first(env, ref_url, s, VERSIONS[s]) for s in T10_SOURCES}
        with psycopg.connect(ref_url, autocommit=True) as conn:
            applied = {r[0] for r in conn.execute("SELECT event_id FROM ref.applied_event")}

    validate = events(work_db, "release.validate")
    activate = events(work_db, "release.activate")
    for source, release_id in loaded.items():
        subject = ("release", str(release_id))
        v = [e[0] for e in validate if (e[1], e[2]) == subject]
        a = [e[0] for e in activate if (e[1], e[2]) == subject]
        assert v, f"no release.validate event for {source} (release {release_id}): {validate}"
        assert a, f"no release.activate event for {source} (release {release_id}): {activate}"
        missing = [e for e in a if e not in applied]
        assert not missing, (
            f"the release.activate event(s) {missing} of {source} are not in ref.applied_event"
        )
