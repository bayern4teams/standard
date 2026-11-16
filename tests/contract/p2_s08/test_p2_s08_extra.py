"""P2-S08 tests of the rules of the section that the plan's table does not name (X-series; the
plan has T01 to T03).

X01 tier 1 (lexical) selects the right values and records paired phase events; an organization
    needs no endpoint. X02 `--phase tier0` is tier 0. X03 a phase the policy does not enable for
    the type is skipped and says so. X04 `--db NAME` runs every confirmed binding of the database.
X05 queued values go first at the next `--phase` command (the item carried from P2-S02, "queued
    values first"). X06 the phase events of tier 3 are paired and counted.

The surface is described in p2_s08_world.py. `rerank` and `tier2` are not written (owner scope,
2026-11-15).
"""

from __future__ import annotations

from pathlib import Path

import psycopg
from p1_s06_world import world
from p2_s06_world import CLOSED_PORT_URL, set_env
from p2_s08_world import (
    OLD_FP,
    add_policy,
    assert_paired,
    current_fingerprint,
    phase,
    phase_events,
    plant_db,
    plant_mapping,
    plant_retrieved,
    planted_orgs,
    printed,
    rows,
    snapshot,
    tag,
    tier1_world,
    tier3_world,
)
from support.containers import PgServer, WorkDb, write_env


def candidates(work: WorkDb, value_id: int, fp: str) -> list[dict]:
    found = rows(
        work,
        "SELECT candidates FROM work.candidate_set WHERE value_id = %s AND ref_fingerprint = %s "
        "AND stage = 'retrieved'",
        value_id,
        fp,
    )
    assert len(found) <= 1, found
    return found[0][0] if found else []


def test_P2_S08_X01_tier1_retrieves_for_open_values_without_a_current_set(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    # The states of the plan's table: v0 needs_review, v1 ambiguous, v2 unresolved (to be
    # processed); v3 resolved (final); v4 has a retrieved set of the current fingerprint (done);
    # v5 has one of an old fingerprint (to be processed again).
    states = ["needs_review", "ambiguous", "unresolved", "resolved", "needs_review", "needs_review"]
    with tier1_world(refdb, work_db, tmp_path, 6, states) as w:
        v = w.values
        plant_retrieved(work_db, v[4], w.fp, w.entities[0])  # a marker: not the value's own entity
        plant_retrieved(work_db, v[5], OLD_FP, w.entities[0])
        before = snapshot(work_db)

        done = phase(w.env, "tier1", "--binding", str(w.binding_id))

        assert done.returncode == 0, f"tier 1 exited {done.returncode}:\n{printed(done)[-2000:]}"
        for i in (0, 1, 2, 5):
            found = candidates(work_db, v[i], w.fp)
            assert found, f"value {i} got no retrieved candidates"
            assert found[0]["entity_id"] == w.entities[i], (
                f"value {i}: the entity with exactly its name is not the best candidate: {found}"
            )
            assert found[0]["lexical"] > 0.99, found
        assert candidates(work_db, v[3], w.fp) == [], "a resolved value got candidates"
        after = snapshot(work_db)
        assert [r for r in after["candidate_set"] if r[0] == v[4]] == [
            r for r in before["candidate_set"] if r[0] == v[4]
        ], "a value that already has a retrieved set for the fingerprint was processed again"
        assert after["mapping"] == before["mapping"], "tier 1 changed a mapping state"
        assert after["suggestion"] == before["suggestion"] == []
        assert_paired(phase_events(work_db, w.binding_id), "tier1", [4])

        again = phase(w.env, "tier1", "--binding", str(w.binding_id))
        assert again.returncode == 0
        assert_paired(phase_events(work_db, w.binding_id), "tier1", [4, 0])


def test_P2_S08_X02_tier0_phase_is_tier_0_with_paired_events(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        before = w.scalar("SELECT coalesce(max(run_id), 0) AS n FROM work.run")
        done = w.std_run("--phase", "tier0")
        assert done.returncode == 0, f"tier 0 exited {done.returncode}:\n{printed(done)[-2000:]}"
        current = w.current()
        assert {n: m["state"] for n, m in current.items()} == w.expected, (
            "`--phase tier0` did not give the states of tier 0"
        )
        assert w.rows("SELECT run_id FROM work.run WHERE run_id > %s", [before]) != []
        assert_paired(phase_events(work_db, w.binding_id), "tier0", [w.distinct_values()])


def test_P2_S08_X03_a_phase_the_policy_does_not_enable_is_skipped_and_says_so(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with tier3_world(refdb, work_db, tmp_path, 2, tiers=[0, 1]) as w:  # tier 3 not enabled
        before = snapshot(work_db)

        done = phase(w.env, "tier3", "--binding", str(w.binding_id))

        shown = printed(done)
        assert done.returncode == 0, f"exited {done.returncode}:\n{shown[-2000:]}"
        assert "skipped" in shown.lower() and "organization" in shown, (
            f"the summary does not say the type was skipped:\n{shown[-2000:]}"
        )
        assert w.llm.calls() == [], "a skipped phase called the model"
        assert snapshot(work_db) == before, "a skipped phase changed state"


def test_P2_S08_X04_db_runs_every_confirmed_binding_of_the_database(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    t = tag()
    names = {k: [f"zz p2s08 {t} {k} job{i}" for i in range(2)] for k in ("a", "b", "c")}
    flat = [n for ns in names.values() for n in ns]
    with planted_orgs(refdb, flat) as entities:
        (a, a_vals), (b, b_vals), (c, c_vals) = plant_db(
            work_db,
            "p2s08",
            [
                ("confirmed", "organization", names["a"]),
                ("confirmed", "organization", names["b"]),
                ("suggested", "organization", names["c"]),  # not confirmed: D8, never run
            ],
        )
        add_policy(work_db, 2, "organization", tiers=[0, 1])
        fp = current_fingerprint(refdb, work_db, 2)
        for vid in a_vals + b_vals + c_vals:
            plant_mapping(work_db, vid, fp, "needs_review")
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
        set_env(env, STD_EMBED_URL=CLOSED_PORT_URL, STD_EMBED_MODEL="p2s08-embed")

        done = phase(env, "tier1", "--db", "p2s08")

        assert done.returncode == 0, f"exited {done.returncode}:\n{printed(done)[-2000:]}"
        for vid in a_vals + b_vals:
            assert candidates(work_db, vid, fp), f"value {vid} of a confirmed binding was skipped"
        for vid in c_vals:
            assert candidates(work_db, vid, fp) == [], "a binding that is not confirmed was run"
        assert_paired(phase_events(work_db, a), "tier1", [2])
        assert_paired(phase_events(work_db, b), "tier1", [2])
        assert phase_events(work_db, c) == []
        assert len(entities) == 6


def test_P2_S08_X05_queued_values_go_first_at_the_next_phase_command(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with tier3_world(refdb, work_db, tmp_path, 4, tiers=[0, 1, 3]) as w:
        last = list(w.values)[-1]  # the value that would be processed last
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            c.execute(
                "INSERT INTO work.work_queue (value_id, phase, reason, attempts) "
                "VALUES (%s, 'tier3', 'gpu_unavailable', 3)",
                [last],
            )

        done = phase(w.env, "tier3", "--binding", str(w.binding_id))

        assert done.returncode == 0, f"exited {done.returncode}:\n{printed(done)[-2000:]}"
        jobs = w.llm.jobs()
        assert jobs, "no model call was made"
        assert jobs[0] == 3, f"the queued value (job 3) was not asked first: order {jobs}"
        assert len(w.values) == len(rows(work_db, "SELECT 1 FROM work.suggestion"))


def test_P2_S08_X06_tier3_phase_events_are_paired_and_counted(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    n = 3
    with tier3_world(refdb, work_db, tmp_path, n, tiers=[0, 1, 3]) as w:
        first = phase(w.env, "tier3", "--binding", str(w.binding_id))
        assert first.returncode == 0, f"exited {first.returncode}:\n{printed(first)[-2000:]}"
        assert_paired(phase_events(work_db, w.binding_id), "tier3", [n])

        second = phase(w.env, "tier3", "--binding", str(w.binding_id))
        assert second.returncode == 0
        assert_paired(phase_events(work_db, w.binding_id), "tier3", [n, 0])
