"""P1-S09 contract test T04: mode D waits for autovacuum (20-phase-1.md P1-S09 step 7, #119).

In mode D the app user has no right to VACUUM. Between chunks `apply` polls `pg_stat_user_tables`
until the table's dead tuples are fewer than the chunk size, for at most
`STD_AUTOVACUUM_MAX_WAIT_S` seconds. On timeout the batch is `waiting_vacuum`, the exit code is 4
and the message tells the DBA what to do.
"""

from __future__ import annotations

import random
import re
import time
from pathlib import Path

from p1_s04_world import out, pg_run
from p1_s09_world import EXIT_WAITING_VACUUM, MAX_WAIT, oracle, scalar, world
from support.containers import PgServer, WorkDb

CAP_S = 10
ROWS = 20_000


def test_P1_S09_T04_mode_d_with_autovacuum_off_stops_with_exit_four_and_waiting_vacuum(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with world(refdb, src_pg, work_db, tmp_path, rng, mode="D", rows=ROWS, values=150) as w:
        assert w.app is not None
        pg_run(w.db, ["ALTER TABLE public.t SET (autovacuum_enabled = false)"])
        want = oracle(w.work, w.binding_id)
        assert want, "nothing planted"

        started = time.monotonic()
        r = w.apply(chunk_rows=2_000, extra_env={MAX_WAIT: str(CAP_S)})
        elapsed = time.monotonic() - started

        printed = out(r)
        assert r.returncode == EXIT_WAITING_VACUUM, f"exit {r.returncode}, not 4:\n{printed}"
        assert elapsed >= CAP_S, f"apply stopped after {elapsed:.1f} s, before the {CAP_S} s cap"
        [batch] = w.batches()
        assert batch["status"] == "waiting_vacuum", batch
        assert 1 <= batch["chunks_done"] < batch["chunks_total"], batch
        # The message of step 7, with the table named: the DBA lowers the autovacuum thresholds
        # (the plan output has the statement) and re-runs apply.
        assert re.search(r"autovacuum has not cleaned [^;\n]*\bt\b[^;\n]*;", printed), printed
        assert "DBA can lower its autovacuum thresholds" in printed, printed
        assert "see plan output" in printed, printed
        assert "re-run apply to resume" in printed, printed
        # It wrote some rows, and none of them wrong (the check of T01 is for a finished apply).
        written = scalar(w.db, "SELECT count(*) FROM public.t WHERE skills_std_status IS NOT NULL")
        assert written > 0, "no chunk was written before the wait"
