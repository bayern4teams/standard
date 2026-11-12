"""P1-S06 contract test T04 and the lock of step 2 (20-phase-1.md P1-S06): one run per binding at
a time, `pg_try_advisory_lock(hashtext('std.run'), binding_id)`; a second run exits with "run
already active for binding".

T04 starts two real `std run` processes on a source of 150,000 distinct values, so the first run
holds the lock for seconds (the stream and the 150,000 decisions come after the lock). The test
starts the second when `pg_locks` shows the lock, never on a timer. The held-lock test holds the
very lock of the plan from its own session, so it does not depend on timing.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
from p1_s06_world import ALREADY_ACTIVE, lock_held, out, wait_until, world
from support.containers import PgServer, WorkDb

BULK = 150_000
N = 8 + 3 + 6 + 1


def test_P1_S06_T04_two_concurrent_runs_one_is_refused_and_the_other_completes(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path, bulk=BULK) as w, ThreadPoolExecutor(1) as pool:
        first = pool.submit(w.std_run)
        wait_until(lambda: lock_held(w) or first.done(), "the first run to take its lock")
        assert lock_held(w), f"the first run ended without holding the lock:\n{out(first.result())}"

        second = w.std_run()  # while the first still runs
        assert second.returncode != 0, out(second)
        assert ALREADY_ACTIVE in out(second), out(second)

        done = first.result()
        assert done.returncode == 0, f"the first run exited {done.returncode}:\n{out(done)}"
        runs = w.rows("SELECT status, matcher_calls FROM work.run")
        assert [r["status"] for r in runs] == ["done"], runs  # only the first run counts
        assert runs[0]["matcher_calls"].get("tier0") == N + BULK, runs
        assert len(w.current()) == N + BULK  # one current mapping per value, no duplicate work


def test_P1_S06_X04_a_held_lock_refuses_the_run_and_a_free_lock_lets_it_run(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        with psycopg.connect(work_db.admin_url(), autocommit=True) as holder:
            row = holder.execute(
                "SELECT pg_try_advisory_lock(hashtext('std.run'), %s::int)", [w.binding_id]
            ).fetchone()
            assert row == (True,)
            assert lock_held(w)

            r = w.std_run()
            assert r.returncode != 0, out(r)
            assert ALREADY_ACTIVE in out(r), out(r)
            assert w.rows("SELECT run_id FROM work.run WHERE status = 'done'") == []
            assert w.mappings() == []  # a refused run evaluates nothing

            holder.execute(
                "SELECT pg_advisory_unlock(hashtext('std.run'), %s::int)", [w.binding_id]
            )

        run = w.run_ok()
        assert run["matcher_calls"].get("tier0") == N, run
