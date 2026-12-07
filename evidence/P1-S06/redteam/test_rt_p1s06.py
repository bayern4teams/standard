"""P1-S06 red-team probes (round 1; 50-red-team-playbook.md).

Five own probes attacking the claims of `evidence/P1-S06/progress.md` and the step:
RT06-01 RT-RULE-05/D8 at the CLI edge + `--tiers` parser edges + no lock/run-row on refusal.
RT06-02 RT-SQLI-02-style hostile raw values through stream + COPY + mappings (byte-exact).
RT06-03 crash mid-chunk: SIGKILL a bulk run between committed batches -> no half state,
       the next run completes and the third run makes zero calls (X1.1 after a crash).
RT06-04 final-reuse + ponytail fingerprint limit + event/state agreement with my own SQL.
RT06-05 the `entity_split` skip added at 366abac: a needs_review/entity_split value is not
       re-evaluated on a new fingerprint (a guard of the CURRENT head inside this module).

Run by copying into tests/contract/p1_s06/ for the run only, removed after (P0-S16/P1-S05
pattern). Nothing here imports `standard.*` (03 §2); the CLI runs as a user process.
"""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path
from typing import Any

import psycopg
from p1_s06_world import ACTION_OF_STATE, MAPPING_ACTIONS, lock_held, out, wait_until, world
from support.cli import REPO, child_env
from support.containers import PgServer, WorkDb

N = 8 + 3 + 6 + 1
NON_FINAL_N = 3 + 6
BULK = 20_000


def std_raw(env: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=env.parent,
        env=child_env(),
        capture_output=True,
        text=True,
        timeout=1800,
        check=False,
    )


def src_state(src: PgServer) -> tuple[Any, ...]:
    """Catalog + data fingerprint of the source database (injection witness)."""
    with psycopg.connect(src.admin_url(src.database), autocommit=True) as conn:
        cat = conn.execute(
            "SELECT md5(string_agg(nspname || '/' || relname, ',' ORDER BY 1)) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'r'"
        ).fetchone()[0]
        rows = conn.execute("SELECT count(*) FROM public.t").fetchone()[0]
        tables = conn.execute("SELECT to_regclass('public.t') IS NOT NULL").fetchone()[0]
    return (cat, rows, tables)


# ------------------------------------------------------------------- RT06-01


def test_RT06_01_unconfirmed_and_tier_edges(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        # a sibling binding on another column of the same table, status 'suggested' (D8 refuses)
        with w.source() as conn:
            conn.execute("ALTER TABLE public.t ADD COLUMN w text")
        with w.work() as conn:
            db = conn.execute(
                "SELECT db_id FROM work.source_binding WHERE binding_id = %s", [w.binding_id]
            ).fetchone()
            assert db is not None
            ev = conn.execute(
                "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
                "subject_id) VALUES ('rt-p1s06', 'system', 'binding.suggest', 'binding', 'rt') "
                "RETURNING event_id"
            ).fetchone()
            row = conn.execute(
                "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
                "data_type, entity_type, value_format, context, status, event_id) VALUES (%s, "
                "'public', 't', 'w', 'text', 'skill', 'atomic', '{}'::jsonb, 'suggested', %s) "
                "RETURNING binding_id",
                [db["db_id"], ev["event_id"]],
            ).fetchone()
            pending_id = int(row["binding_id"])

        r = std_raw(w.env, "run", "--binding", str(pending_id))  # w.std_run pins ours
        print(f"RT06-01 pending-binding refusal: exit={r.returncode} msg={out(r).strip()[:120]}")
        assert r.returncode != 0, out(r)
        assert "not confirmed" in out(r), out(r)  # D8: refused as suggested
        assert w.rows("SELECT run_id FROM work.run") == [], "refusal wrote a work.run row"
        assert not lock_held(w), "refusal left the advisory lock held"

        r = std_raw(w.env, "run", "--binding", "99999999")
        assert r.returncode != 0 and "no binding 99999999" in out(r), out(r)

        # tier parser edges (X03's family)
        for arg, want in (
            ("--tiers=07", "tier 7 arrives in Phase 2"),
            ("--tiers=", "bad --tiers"),
            ("--tiers=x", "bad --tiers"),
            ("--tiers=-1", "tier -1 arrives in Phase 2"),  # or argparse's own refusal
        ):
            r = w.std_run(arg)
            assert r.returncode != 0, f"{arg}: exit 0\n{out(r)}"
            assert want in out(r) or "expected one argument" in out(r), f"{arg}:\n{out(r)}"
            assert w.rows("SELECT run_id FROM work.run") == [], arg

        r = w.std_run("--tiers=0,0")  # duplicate 0 collapses, the run happens
        assert r.returncode == 0, out(r)
        assert w.scalar("SELECT tiers FROM work.run") == [0]


# ------------------------------------------------------------------- RT06-02


HOSTILE = [
    'x"; drop table t; --',
    "a'b'c",
    "back\\slash %s {curly}",
    "$$dollar$$",
    "cyrillic аbc",  # Cyrillic а
    "‮rtl",
    "combining á",
    "🔥emoji",
    "x" * 200,
]


def test_RT06_02_hostile_raw_values_round_trip(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        with w.source() as conn, conn.cursor() as cur:
            cur.executemany("INSERT INTO public.t (v) VALUES (%s)", [(v,) for v in HOSTILE])
        before = src_state(w.src)  # snapshot AFTER planting: the RUN must not touch the source
        run = w.run_ok()
        assert run["status"] == "done"
        assert src_state(w.src) == before, "source catalog/data changed (injection)"

        total = w.distinct_values()
        assert total == N + len(HOSTILE), total  # blanks folded to one, hostiles to 9
        assert run["matcher_calls"].get("tier0") == total, run
        print(f"RT06-02 hostile values: total={total} calls={run['matcher_calls']}")
        for v in HOSTILE:  # byte-exact in observed_value AND mapped exactly once
            rows = w.rows(
                "SELECT m.state, m.event_id, e.action, e.payload->>'state' AS pstate "
                "FROM work.observed_value o JOIN work.value_mapping m ON m.value_id = o.value_id "
                "AND m.valid_to IS NULL JOIN work.decision_event e ON e.event_id = m.event_id "
                "WHERE o.binding_id = %s AND o.norm_value = %s AND o.display_value = %s",
                [w.binding_id, v, v],
            )
            assert len(rows) == 1, (v, rows)  # found byte-exact, current exactly once
            assert rows[0]["action"] == ACTION_OF_STATE[rows[0]["state"]], (v, rows[0])
            assert rows[0]["pstate"] == rows[0]["state"], (v, rows[0])
        # every current mapping of the binding: unique per value, event action matches state
        bad = w.rows(
            "SELECT o.value_id FROM work.observed_value o JOIN work.value_mapping m "
            "ON m.value_id = o.value_id AND m.valid_to IS NULL WHERE o.binding_id = %s "
            "GROUP BY o.value_id HAVING count(*) > 1",
            [w.binding_id],
        )
        assert bad == [], bad
        # no event of the mapping actions exists without a mapping row pointing at it
        orphan = w.scalar(
            "SELECT count(*) AS n FROM work.decision_event e WHERE e.action = ANY(%s) AND NOT "
            "EXISTS (SELECT 1 FROM work.value_mapping m "
            "JOIN work.observed_value o USING (value_id) WHERE m.event_id = e.event_id "
            "AND o.binding_id = %s)",
            [list(MAPPING_ACTIONS), w.binding_id],
        )
        assert orphan == 0, orphan


# ------------------------------------------------------------------- RT06-03


def test_RT06_03_sigkill_mid_run_no_half_state_and_x11_after(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path, bulk=BULK) as w:
        proc = subprocess.Popen(
            ["uv", "run", "--frozen", "--project", str(REPO), "std", "run",
             "--binding", str(w.binding_id)],
            cwd=w.env.parent,
            env=child_env(),
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            # land the kill after the first batch transaction committed, mid the second
            wait_until(
                lambda: w.scalar(
                    "SELECT count(*) AS n FROM work.value_mapping m JOIN work.observed_value o "
                    "USING (value_id) WHERE o.binding_id = %s",
                    [w.binding_id],
                )
                > 0,
                "the first committed batch",
                timeout=1200,
            )
        finally:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            proc.wait(timeout=120)
        killed = w.rows("SELECT run_id, status FROM work.run ORDER BY run_id")
        assert len(killed) == 1 and killed[0]["status"] == "running", killed
        decided = w.scalar(
            "SELECT count(*) AS n FROM work.value_mapping m JOIN work.observed_value o "
            "USING (value_id) WHERE o.binding_id = %s",
            [w.binding_id],
        )
        assert decided > 0
        # the lock died with the connection; nothing half-written
        wait_until(lambda: not lock_held(w), "the advisory lock to die with the killed session")
        dup = w.rows(
            "SELECT o.value_id FROM work.observed_value o JOIN work.value_mapping m "
            "ON m.value_id = o.value_id AND m.valid_to IS NULL WHERE o.binding_id = %s "
            "GROUP BY o.value_id HAVING count(*) > 1",
            [w.binding_id],
        )
        assert dup == [], dup
        mism = w.scalar(
            "SELECT count(*) AS n FROM work.value_mapping m JOIN work.observed_value o "
            "USING (value_id) JOIN work.decision_event e ON e.event_id = m.event_id "
            "WHERE o.binding_id = %s AND e.action <> CASE WHEN m.state = 'resolved' "
            "THEN 'mapping.auto_approve' ELSE 'suggestion.record' END",
            [w.binding_id],
        )
        assert mism == 0, mism

        total = w.distinct_values()
        assert total == N + BULK, total
        run2 = w.run_ok()  # continues: only the undecided values
        assert run2["matcher_calls"].get("tier0") == total - decided, run2
        assert len(w.current()) == total
        run3 = w.run_ok()  # X1.1 after the crash
        assert run3["matcher_calls"].get("tier0") == 0, run3
        print(
            f"RT06-03 SIGKILL mid-run: killed_status={killed[0]['status']} decided={decided} "
            f"total={total} run2_calls={run2['matcher_calls'].get('tier0')} run3_calls=0"
        )


# ------------------------------------------------------------------- RT06-04


def test_RT06_04_final_reuse_and_fingerprint_semantics(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        run1 = w.run_ok()
        assert run1["counts"].get("new_values") == N, run1["counts"]
        first = w.current()
        final = {n: m for n, m in first.items() if m["state"] in ("resolved", "invalid")}
        assert len(final) == 9  # 8 resolved + the blank

        w.new_policy_version()
        run2 = w.run_ok()
        assert run2["ref_fingerprint"] != run1["ref_fingerprint"]
        assert run2["matcher_calls"].get("tier0") == NON_FINAL_N, run2
        now = w.current()
        for norm, m in final.items():  # final decisions were not touched at all
            assert now[norm]["mapping_id"] == m["mapping_id"], norm
            assert now[norm]["ref_fingerprint"] == m["ref_fingerprint"], norm
        assert len(w.mappings()) == N  # unchanged decisions wrote no row
        # ponytail limit (progress choice 2): the re-evaluation repeats on EVERY later run
        run3 = w.run_ok()
        assert run3["matcher_calls"].get("tier0") == NON_FINAL_N, run3
        assert len(w.mappings()) == N
        # my own SQL (D1): every current row's event action AND payload agree with its state
        agree = w.rows(
            "SELECT m.state, e.action, e.payload->>'state' AS pstate, count(*) AS n "
            "FROM work.value_mapping m JOIN work.observed_value o USING (value_id) "
            "JOIN work.decision_event e ON e.event_id = m.event_id WHERE o.binding_id = %s "
            "AND m.valid_to IS NULL GROUP BY 1, 2, 3",
            [w.binding_id],
        )
        for row in agree:
            assert row["action"] == ACTION_OF_STATE[row["state"]], row
            assert row["pstate"] == row["state"], row
        assert sum(row["n"] for row in agree) == N
        # counts.states agrees with my own per-state count
        mine = {
            r["state"]: r["n"]
            for r in w.rows(
                "SELECT m.state, count(*) AS n FROM work.value_mapping m "
                "JOIN work.observed_value o USING (value_id) WHERE o.binding_id = %s "
                "AND m.valid_to IS NULL GROUP BY 1",
                [w.binding_id],
            )
        }
        assert run3["counts"].get("states") == mine, (run3["counts"], mine)
        assert run3["counts"].get("distinct_values") == N, run3["counts"]
        print(
            f"RT06-04 final reuse: run2_calls={run2['matcher_calls'].get('tier0')} "
            f"run3_calls={run3['matcher_calls'].get('tier0')} rows_after={len(w.mappings())} "
            f"states={run3['counts']['states']}"
        )


# ------------------------------------------------------------------- RT06-05


def test_RT06_05_entity_split_value_is_never_reevaluated(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        w.run_ok()
        target = f"{w.prefix} a0"
        row = w.rows(
            "SELECT m.mapping_id, m.value_id, m.ref_fingerprint FROM work.value_mapping m "
            "JOIN work.observed_value o USING (value_id) WHERE o.binding_id = %s "
            "AND o.norm_value = %s AND m.valid_to IS NULL",
            [w.binding_id, target],
        )[0]
        # the state a P3-S06 split review leaves behind. value_mapping is close-only updatable
        # (trigger in 0004, even for std_admin): close the ambiguous row, insert the split one.
        ev = w.rows(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
            "subject_id, reason) VALUES ('rt-p1s06', 'human', 'review.edit', 'value', %s, "
            "'probe: planted split') RETURNING event_id",
            [str(row["value_id"])],
        )[0]
        with w.work() as conn:  # close-only trigger: valid_to may be set, rows() only SELECTs
            conn.execute(
                "UPDATE work.value_mapping SET valid_to = now() WHERE mapping_id = %s",
                [row["mapping_id"]],
            )
            conn.execute(
                "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
                "tier, candidates, reason, ref_fingerprint, event_id) VALUES (%s, 'needs_review', "
                "NULL, 'none', 'review.split', 0, '[]', 'entity_split', %s, %s)",
                [row["value_id"], row["ref_fingerprint"], ev["event_id"]],
            )
        before = w.current()[target]
        assert before["state"] == "needs_review" and before["reason"] == "entity_split", before

        w.new_policy_version()  # new fingerprint -> the other 8 non-final values run again
        run = w.run_ok()
        assert run["matcher_calls"].get("tier0") == NON_FINAL_N - 1, run  # split one skipped
        after = w.current()[target]
        assert after["mapping_id"] == before["mapping_id"], after
        assert after["state"] == "needs_review" and after["ref_fingerprint"] == \
            before["ref_fingerprint"], after
        print(f"RT06-05 entity_split skip: run_calls={run['matcher_calls'].get('tier0')} "
              f"(non-final 9, split one skipped)")
