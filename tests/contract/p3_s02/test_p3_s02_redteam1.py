"""P3-S02 contract tests T05 to T12: red team round 1 (evidence/P3-S02/REDTEAM.md; D23, #17).

Each test is one high or medium finding, written as the behaviour the plan and the diff's own
guarantee need:

- T05 (MULTI1): a diff depends only on the release and the active one, never on an earlier diff of
  another release (a diff of v3 after one of v2 reports no unchanged code `added`).
- T07 (ATOM1) and T08 (KILL1): a failed or killed re-run keeps the old diff until the new one is
  complete (an empty diff reads as "no change": `same` is an absent row).
- T09 and T10 (MISUSE1, DBAD1): `--delta` that is refused leaves the staged release as it was, and
  leaves no `staged` row for a folder that was never loaded.
- T11 (GLRR1): the rr delta of an LEI that the lei2 delta does not list is not lost.
- T12 (GLCLR1): the same change as a full release and as a delta gives the same diff (a delta can
  clear an attribute and end a relation).

Owner items of the report (RO1, SEED1, the crosswalk-row diff) and the low findings have no test.
Expected values are the test's own calculation from its planted input (L2); every outcome is read
with the test's own SQL (D1). Surface and helpers: `p3_s02_world.py`, evidence/P3-S02/progress.md.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from random import Random
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import (
    fresh_stdref,
    load,
    load_first,
    out,
    release_row,
    stage_tables,
    write_cip_release,
    write_sums_and_manifest,
)
from contract.p0_s09.p0_s09_refdata import (
    RR_PARENT_TYPE,
    gleif_records,
    gleif_relationships,
    write_gleif_release,
)
from contract.p0_s10.p0_s10_refdata import write_geonames_release
from p3_s02_world import (
    CIP,
    CIP_REMOVED,
    cip_rows_v1,
    diff,
    diff_ok,
    diff_rows,
    listed,
    rows_of,
    version_ids,
    write_geonames_delta,
    write_gleif_delta,
)
from support.cli import REPO, child_env
from support.containers import PgServer, WorkDb

Writer = Callable[[Path, str], Any]

# ----------------------------------------------------------- the worlds


@contextlib.contextmanager
def releases_world(
    refdb: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    source: str,
    plants: list[tuple[str, Writer]],
) -> Iterator[tuple[Path, str, Path, dict[str, int]]]:
    """`plants` = [(version, writer(data_dir, version))]. The first release is loaded `active`,
    every other one is loaded after it and stops at `validated` (P0-S07). No diff is run. Yields
    (env, admin ref url, data dir, {version: release_id}).
    """
    data_dir = tmp_path / "data"
    for version, writer in plants:
        writer(data_dir, version)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        ids = {plants[0][0]: load_first(env, ref_url, source, plants[0][0])}
        for version, _ in plants[1:]:
            r = load(env, source, version)
            row = release_row(ref_url, source, version)
            assert r.returncode == 0 and row is not None and row["status"] == "validated", (
                f"the later load of {source} {version} did not stop at validated "
                f"(exit {r.returncode}, row {row}):\n{out(r)[-2000:]}"
            )
            ids[version] = int(row["release_id"])
        yield env, ref_url, data_dir, ids


def cip_writer(rows: list[dict[str, str]]) -> Writer:
    return lambda data_dir, version: write_cip_release(data_dir, version, rows)


def gleif_writer(records: list[dict[str, Any]], rels: list[dict[str, str]]) -> Writer:
    return lambda data_dir, version: write_gleif_release(data_dir, version, records, rels)


# ----------------------------------------------------------- T05 (MULTI1)

V1, V2, V3 = "2020-rt1a", "2020-rt1b", "2020-rt1c"


def test_P3_S02_T05_diff_does_not_depend_on_an_earlier_diff_of_another_release(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """v1 (19 codes) is active. v2 drops 2 codes, v3 has the content of v1. After the diff of v2,
    the
    diff of v3 against the active v1 lists nothing: the 2 codes are in both, so none is `added`
    (a diff of v2 must not change what a diff of v3 sees)."""
    rows_v1 = cip_rows_v1()
    dropped = set(CIP_REMOVED)
    rows_v2 = [r for r in rows_v1 if r["CIPCode"] not in dropped]
    plants = [(V1, cip_writer(rows_v1)), (V2, cip_writer(rows_v2)), (V3, cip_writer(rows_v1))]
    with releases_world(refdb, work_db, tmp_path, CIP, plants) as (env, ref_url, _data, _ids):
        d2 = diff_ok(env, CIP, V2)
        found2 = listed(diff_rows(ref_url, CIP, V2))
        d3 = diff_ok(env, CIP, V3)
        found3 = listed(diff_rows(ref_url, CIP, V3))
    assert found2 == dict.fromkeys(sorted(dropped), "removed"), (
        f"diff of v2: {found2}\n{out(d2)[-500:]}"
    )
    assert found3 == {}, (
        f"v3 has exactly the codes and titles of the active v1, but its diff lists {found3} "
        f"(the diff of v2 changed what the diff of v3 sees)\n{out(d3)[-500:]}"
    )


# ----------------------------------------------------------- T06 (GNNOOP1)

GN_V1, GN_DELTA, GN_DATE = "2026-11-17-rt1", "2026-11-18-rt1-delta", "2026-11-18"


def geonames_row(info: dict[str, Any], gid: str, population: str) -> list[str]:
    """A `modifications-<date>.txt` row (19 columns, readme.txt) of an existing feature: the name
    and
    ascii name of the planted release, the planted country, admin1 and feature code, a new
    population."""
    names = info["names"][gid]
    main = next(t for (t, k) in names if k == "geonames_name")
    ascii_ = next(t for (t, k) in names if k == "geonames_ascii")
    attrs = info["attributes"][gid]
    fclass, fcode = attrs["feature_code"].split(".")
    row = [gid, main, ascii_, "", "10.00000", "20.00000", fclass, fcode, attrs["country"]]
    row += ["", attrs.get("admin1", ""), "", "", "", population, "", "10", "Etc/UTC", "2026-11-17"]
    assert len(row) == 19
    return row


def test_P3_S02_T06_geonames_modification_of_the_population_only_is_not_a_change(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """3 features that have alternate names get a delta row that repeats their name, ascii name,
    country, admin1 and feature code and changes the population only. Population is stored in no
    field of the concept, so the diff lists no id and writes no version row."""
    data_dir = tmp_path / "data"
    info = write_geonames_release(data_dir, GN_V1, Random(11))
    features = sorted(
        (
            g
            for g, t in info["concepts"].items()
            if t == "geonames_feature" and len(info["names"][g]) > 2
        ),
        key=int,
    )
    picked = features[:3]
    assert len(picked) == 3, f"the generated release has {len(features)} features with alt names"
    rows = [geonames_row(info, g, "424242") for g in picked]
    write_geonames_delta(data_dir, GN_DELTA, GN_DATE, [], rows, [])
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, "geonames", GN_V1)
        diff_ok(env, "geonames", GN_DELTA, delta=True)
        found = diff_rows(ref_url, "geonames", GN_DELTA)
        row = release_row(ref_url, "geonames", GN_DELTA)
        versions = version_ids(ref_url, int(row["release_id"])) if row else ["no release row"]
    assert listed(found) == {}, f"population-only modifications are listed: {listed(found)}"
    assert versions == [], f"version rows for concepts that did not change: {versions}"


# ----------------------------------------------------------- T07, T08 (ATOM1, KILL1)

COUNTS_SQL = "SELECT counts->'diff' FROM ref.authority_release WHERE release_id = %s"


def test_P3_S02_T07_a_failed_rerun_keeps_the_diff_of_the_first_run(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The diff of v2 is written (2 removed codes). The app role then loses its INSERT right on
    `ref.release_diff`, so a second run fails while it writes. The failed run exits non-zero and the
    2 rows of the first run are still there, as are the version rows and the counts."""
    rows_v1 = cip_rows_v1()
    rows_v2 = [r for r in rows_v1 if r["CIPCode"] not in set(CIP_REMOVED)]
    plants = [(V1, cip_writer(rows_v1)), (V2, cip_writer(rows_v2))]
    with releases_world(refdb, work_db, tmp_path, CIP, plants) as (env, ref_url, _data, ids):
        diff_ok(env, CIP, V2)
        first = diff_rows(ref_url, CIP, V2)
        versions_first = version_ids(ref_url, ids[V2])
        counts_first = rows_of(ref_url, COUNTS_SQL, (ids[V2],))[0][0]
        with psycopg.connect(ref_url, autocommit=True) as conn:
            conn.execute("REVOKE INSERT ON ref.release_diff FROM std_app")
        second = diff(env, CIP, V2)
        after = diff_rows(ref_url, CIP, V2)
        versions_after = version_ids(ref_url, ids[V2])
        counts_after = rows_of(ref_url, COUNTS_SQL, (ids[V2],))[0][0]
    assert len(first) == 2, f"the first run wrote {first}"
    assert second.returncode != 0, f"the run without INSERT right exited 0:\n{out(second)[-500:]}"
    assert after == first, (
        f"a failed re-run lost or changed the diff: {first} -> {after} "
        f"(counts of the release say {counts_after})"
    )
    assert versions_after == versions_first, (
        f"version rows {versions_first} -> {versions_after} after a failed re-run"
    )
    assert counts_after == counts_first, f"counts {counts_first} -> {counts_after}"


def test_P3_S02_T08_a_killed_rerun_keeps_the_diff_of_the_first_run(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """20 000 LEIs are all renamed in v2: the diff has 20 000 rows. A second run is killed (SIGKILL)
    as soon as the table is not the 20 000 rows of the first run. After the kill the 20 000 rows are
    still there (an empty or partial diff would read as "no change")."""
    n = 20_000
    rng = Random(5)
    records = gleif_records(rng, n)
    rels = gleif_relationships(rng, records)
    renamed = [dict(r, legal=r["legal"] + " (renamed)") for r in records]
    v1, v2 = "2026-11-10-rt1k1", "2026-11-11-rt1k2"
    plants = [(v1, gleif_writer(records, rels)), (v2, gleif_writer(renamed, rels))]
    count_sql = "SELECT count(*) FROM ref.release_diff"
    with releases_world(refdb, work_db, tmp_path, "gleif", plants) as (env, ref_url, _data, _ids):
        diff_ok(env, "gleif", v2)
        first = rows_of(ref_url, count_sql)[0][0]
        cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", "release", "diff"]
        cmd += ["--source", "gleif", "--version", v2]
        proc = subprocess.Popen(
            cmd,
            cwd=env.parent,
            env=child_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        killed = False
        start = time.time()
        while time.time() - start < 180 and proc.poll() is None:
            if rows_of(ref_url, count_sql)[0][0] != first:
                os.killpg(proc.pid, signal.SIGKILL)
                killed = True
                break
            time.sleep(0.02)
        proc.wait()
        after = rows_of(ref_url, count_sql)[0][0]
    assert first == n, f"the first run wrote {first} rows for {n} renamed LEIs"
    assert after == first, (
        f"the second run was {'killed' if killed else 'finished'} and left {after} rows; "
        f"the first run's {first} rows must stay until the new diff is complete"
    )


# ----------------------------------------------------------- T09, T10 (MISUSE1, DBAD1)


def test_P3_S02_T09_delta_on_a_full_validated_release_leaves_it_as_it_was(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """v2 of cip2020 is a full release, loaded and `validated`. cip2020 has no delta parser, so
    `--delta` exits 1. The release stays `validated` with its staging tables, and the plain diff of
    v2 works afterwards."""
    rows_v1 = cip_rows_v1()
    rows_v2 = [r for r in rows_v1 if r["CIPCode"] not in set(CIP_REMOVED)]
    plants = [(V1, cip_writer(rows_v1)), (V2, cip_writer(rows_v2))]
    with releases_world(refdb, work_db, tmp_path, CIP, plants) as (env, ref_url, _data, _ids):
        row_before = release_row(ref_url, CIP, V2)
        stage_before = stage_tables(ref_url)
        refused = diff(env, CIP, V2, delta=True)
        row_after = release_row(ref_url, CIP, V2)
        stage_after = stage_tables(ref_url)
        plain = diff(env, CIP, V2)
        found = listed(diff_rows(ref_url, CIP, V2))
    assert row_before is not None and row_before["status"] == "validated", row_before
    assert stage_before, "a validated release has staging tables"
    assert refused.returncode == 1, f"--delta on cip2020 exited {refused.returncode}"
    assert row_after is not None and row_after["status"] == "validated", (
        f"the refused --delta changed the release: {row_before['status']} -> "
        f"{row_after and row_after['status']}"
    )
    assert stage_after == stage_before, (
        f"the refused --delta changed the staging tables: {stage_before} -> {stage_after}"
    )
    assert plain.returncode == 0, f"plain diff after a refused --delta:\n{out(plain)[-500:]}"
    assert found == dict.fromkeys(sorted(CIP_REMOVED), "removed"), found


def test_P3_S02_T10_refused_delta_of_a_folder_that_was_never_loaded_leaves_no_release_row(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """Two refused deltas: `--delta` on a cip2020 folder (no delta parser), and `--delta` on a
    GeoNames delta folder whose `deletes-<date>.txt` is missing (its SHA256SUMS lists no such file).
    Both exit 1 and neither leaves a `staged` release row."""
    data_dir = tmp_path / "data"
    write_cip_release(data_dir, V1, cip_rows_v1())
    write_cip_release(data_dir, V3, cip_rows_v1())
    write_geonames_release(data_dir, GN_V1, Random(11))
    write_geonames_delta(data_dir, GN_DELTA, GN_DATE, [], [], [])
    folder = data_dir / "releases" / "geonames" / GN_DELTA
    (folder / f"deletes-{GN_DATE}.txt").unlink()
    write_sums_and_manifest(folder, "geonames", GN_DELTA)  # the checksums now match the gap
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, CIP, V1)
        load_first(env, ref_url, "geonames", GN_V1)
        cip_delta = diff(env, CIP, V3, delta=True)
        row_cip = release_row(ref_url, CIP, V3)
        gap = diff(env, "geonames", GN_DELTA, delta=True)
        row_gap = release_row(ref_url, "geonames", GN_DELTA)
    assert cip_delta.returncode == 1, f"--delta on a cip folder exited {cip_delta.returncode}"
    assert row_cip is None, f"the refused --delta left a {row_cip and row_cip['status']} row"
    assert gap.returncode == 1, f"delta folder with a missing file exited {gap.returncode}"
    assert row_gap is None, f"the refused --delta left a {row_gap and row_gap['status']} row"


# ----------------------------------------------------------- T11 (GLRR1)


def test_P3_S02_T11_gleif_rr_delta_of_an_lei_that_lei2_does_not_list_is_in_the_diff(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """v1 holds 14 LEIs. The 24 h delta renames one LEI (lei2) and its rr file adds a parent
    relationship to another LEI that has no relationship and is not in the lei2 file. The diff
    lists both: the renamed LEI and the other LEI with the new parent (an rr delta is not lost)."""
    rng = Random(31)
    records = gleif_records(rng, 14)
    rels = gleif_relationships(rng, records)
    children = {x["child"] for x in rels}
    free = [r for r in records if r["lei"] not in children]
    assert len(free) >= 2, "the generated releases have no two LEIs without a relationship"
    renamed = dict(free[0], legal=free[0]["legal"] + " (renamed)")
    other = free[1]
    parent = records[0]["lei"]
    assert parent not in {renamed["lei"], other["lei"]}
    delta_rels = [
        {"child": other["lei"], "parent": parent, "type": RR_PARENT_TYPE, "status": "ACTIVE"}
    ]
    v1, v2 = "2026-11-10-rt1r1", "2026-11-11-rt1r2-delta"
    plants: list[tuple[str, Writer]] = [
        (v1, gleif_writer(records, rels)),
        (v2, lambda d, v: write_gleif_delta(d, v, [renamed], delta_rels)),
    ]
    data_dir = tmp_path / "data"
    for version, writer in plants:
        writer(data_dir, version)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, "gleif", v1)
        diff_ok(env, "gleif", v2, delta=True)
        found = diff_rows(ref_url, "gleif", v2)
    assert listed(found) == {renamed["lei"]: "changed", other["lei"]: "changed"}, (
        f"the diff lists {listed(found)}; the lei2 delta names {renamed['lei']} and the rr delta "
        f"gives {other['lei']} a new parent"
    )
    relations = found[other["lei"]][1].get("relations") or {}
    assert relations.get("added"), (
        f"the new parent relation is not in the detail: {found[other['lei']]}"
    )


# ----------------------------------------------------------- T12 (GLCLR1)


def test_P3_S02_T12_gleif_delta_and_full_release_of_the_same_change_give_the_same_diff(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The same change, once as a full release (v2) and once as the 24 h delta (v3): one LEI loses
    its legal-form code (a cleared attribute), the parent relationship of another LEI becomes
    INACTIVE (an ended relation). Both diffs list those 2 LEIs, and the two diffs are equal."""
    rng = Random(41)
    records = gleif_records(rng, 16)
    rels = gleif_relationships(rng, records)
    active_child = next(
        x["child"] for x in rels if x["type"] == RR_PARENT_TYPE and x["status"] == "ACTIVE"
    )
    children = {x["child"] for x in rels}
    cleared = next(r for r in records if r["lei"] not in children)
    records_v2 = [dict(r, elf="") if r["lei"] == cleared["lei"] else r for r in records]
    rels_v2 = [dict(x, status="INACTIVE") if x["child"] == active_child else x for x in rels]
    delta_records = [r for r in records_v2 if r["lei"] in (cleared["lei"], active_child)]
    delta_rels = [x for x in rels_v2 if x["child"] == active_child]
    assert cleared["elf"] != "", "the generated LEI has no legal-form code to clear"
    v1, v2, v3 = "2026-11-10-rt1c1", "2026-11-11-rt1c2", "2026-11-12-rt1c3-delta"
    plants = [(v1, gleif_writer(records, rels)), (v2, gleif_writer(records_v2, rels_v2))]
    with releases_world(refdb, work_db, tmp_path, "gleif", plants) as (env, ref_url, data, _ids):
        write_gleif_delta(data, v3, delta_records, delta_rels)
        diff_ok(env, "gleif", v2)
        full = diff_rows(ref_url, "gleif", v2)
        diff_ok(env, "gleif", v3, delta=True)
        delta = diff_rows(ref_url, "gleif", v3)
    expected = {cleared["lei"]: "changed", active_child: "changed"}
    assert listed(full) == expected, f"full diff: {listed(full)}"
    assert listed(delta) == expected, (
        f"delta diff: {listed(delta)}; the same change as a full release lists {expected}"
    )
    assert delta == full, "the delta diff and the full diff of the same change differ in detail"
