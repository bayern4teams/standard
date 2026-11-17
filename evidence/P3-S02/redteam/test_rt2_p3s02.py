"""Red-team probes of P3-S02 round 2 (fix commit 6720861). Not a contract test. Own attacks on the
fixes of round 1: stale-row pruning, kept rr rows, refused --delta on an existing release.
Reuses the helpers of test_rt1_p3s02.py. Run by path on the server with `-n 0 -s`.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from random import Random

from test_rt1_p3s02 import (  # noqa: F401
    CIP,
    ROWS_MINUS,
    ROWS_V1,
    V1,
    V2,
    PgServer,
    WorkDb,
    cip_writer,
    diff,
    diff_rows,
    gleif_records,
    gleif_relationships,
    listed,
    refdb,
    release_row,
    rows_of,
    say,
    tail,
    version_ids,
    work_db,
    world,
    write_gleif_delta,
    write_gleif_release,
)

sys.path[:0] = [str(Path(__file__).parent)]


def gl_world(n: int = 14, seed: int = 51):  # type: ignore[no-untyped-def]
    rng = Random(seed)
    recs = gleif_records(rng, n)
    rels = gleif_relationships(rng, recs)
    children = {x["child"] for x in rels}
    return recs, rels, children


def test_rt2_rerun_with_fewer_changes_prunes_stale_rows(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    recs, rels, children = gl_world(n=30)
    free = [r for r in recs if r["lei"] not in children][:3]
    assert len(free) == 3
    ren = [dict(r, legal=r["legal"] + " (renamed)") for r in free]
    D = "2026-11-11-d"
    plants = [
        ("2026-11-10-a", lambda d, v: write_gleif_release(d, v, recs, rels)),
        (D, lambda d, v: write_gleif_delta(d, v, ren, [])),
    ]
    with world(refdb, work_db, tmp_path, "gleif", plants) as (env, ref_url, data, ids):
        r1 = diff(env, "gleif", D, delta=True)
        rows1 = diff_rows(ref_url, "gleif", D)
        say("PRUNE1 free", [(r["lei"], r["registration_status"], r["entity_status"], r["legal_lang"], len(r["other"]), len(r["translit"])) for r in free],
            "listed", sorted(rows1))
        v1 = version_ids(ref_url, ids[D])
        shutil.rmtree(data / "releases" / "gleif" / D)
        write_gleif_delta(data, D, ren[:1], [])
        r2 = diff(env, "gleif", D, delta=True)
        rows2 = diff_rows(ref_url, "gleif", D)
        v2 = version_ids(ref_url, ids[D])
        counts = rows_of(ref_url, "SELECT counts->'diff' FROM ref.authority_release WHERE release_id=%s", (ids[D],))
        # a refused re-run (bad delta folder) must keep the diff of the last good run
        (data / "releases" / "gleif" / D / "SHA256SUMS").write_text("0" * 64 + "  nothing\n")
        r3 = diff(env, "gleif", D, delta=True)
        rows3 = diff_rows(ref_url, "gleif", D)
    say("PRUNE1 run1", r1.returncode, len(rows1), len(v1), "run2", r2.returncode, len(rows2), len(v2),
        "counts", counts, "run3(bad checksum)", r3.returncode, tail(r3, 160), len(rows3))
    assert r1.returncode == 0 and len(rows1) == 3 and len(v1) == 3
    assert r2.returncode == 0 and len(rows2) == 1 and len(v2) == 1, "stale rows of the earlier run stay"
    assert len(rows3) == 1


def test_rt2_gleif_delta_identical_record_and_rr_only_unknown_lei(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    recs, rels, children = gl_world(seed=52)
    child = next(r for r in recs if r["lei"] in children)
    stranger = dict(recs[0], lei="ZZ" + recs[0]["lei"][2:])
    D = "2026-11-11-d"
    drel = [{"child": stranger["lei"], "parent": recs[0]["lei"],
             "type": "IS_DIRECTLY_CONSOLIDATED_BY", "status": "ACTIVE"}]
    plants = [
        ("2026-11-10-a", lambda d, v: write_gleif_release(d, v, recs, rels)),
        (D, lambda d, v: write_gleif_delta(d, v, [child], drel)),  # identical record, rr of an unknown LEI
    ]
    with world(refdb, work_db, tmp_path, "gleif", plants) as (env, ref_url, _d, ids):
        d = diff(env, "gleif", D, delta=True)
        found = diff_rows(ref_url, "gleif", D)
    say("GLSAME2", d.returncode, tail(d, 300), json.dumps(found, ensure_ascii=False)[:400])
    assert d.returncode == 0
    assert listed(found) == {}, f"identical record + rr row of an unknown LEI lists: {listed(found)}"


def test_rt2_failed_delta_on_existing_validated_release_keeps_it(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    plants = [(V1, cip_writer(ROWS_V1)), (V2, cip_writer(ROWS_MINUS))]
    with world(refdb, work_db, tmp_path, CIP, plants) as (env, ref_url, data, ids):
        diff(env, CIP, V2)
        b = release_row(ref_url, CIP, V2)["status"]
        a = diff(env, CIP, V2, delta=True)
        after = release_row(ref_url, CIP, V2)["status"]
        n = rows_of(ref_url, "SELECT count(*) FROM ref.release_diff WHERE release_id=%s", (ids[V2],))[0][0]
        full = diff(env, CIP, V2)
    say("MISUSE2", a.returncode, tail(a, 200), b, after, "diff rows", n, "plain", full.returncode)
    assert after == "validated" and n == 2 and full.returncode == 0
