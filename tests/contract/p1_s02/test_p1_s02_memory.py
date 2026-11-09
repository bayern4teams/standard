"""P1-S02 contract test T05: 2,000,000 rows, 500,000 distinct values, peak RSS and a SELECT-only
source (20-phase-1.md P1-S02; design.md D12; 03 §10).

The stream runs in a child process (p1_s02_runner.py) under a wrapper that reports
getrusage(RUSAGE_CHILDREN).ru_maxrss, the number GNU time reports as "Maximum resident set size"
(#204; the same wrapper as P0-S16 T05). "< 500 MB" is read as decimal megabytes, the stricter of MB
and MiB. The source database is shown to see only SELECT by the method of 03 §10: the write
counters of `pg_stat_user_tables` and `information_schema.columns` before and after the run are
identical. The run uses the admin user of the fixture database, which could write, so the proof
does not come from permissions.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psycopg
from p1_s02_helpers import Case, make_binding, pg_database, read_values, read_variants, wait_until
from support.cli import REPO, TIMEOUT_S, child_env
from support.containers import PgServer, WorkDb
from support.evidence import save_json

N_ROWS = 2_000_000
N_DISTINCT = 500_000
RSS_LIMIT_BYTES = 500_000_000

RSS_WRAPPER = (
    "import resource, subprocess, sys\n"
    "rc = subprocess.run(sys.argv[1:]).returncode\n"
    "kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss\n"
    "print(f'MAXRSS_KB={kb}', file=sys.stderr)\n"
    "sys.exit(rc)\n"
)
MAXRSS = re.compile(r"MAXRSS_KB=(\d+)")
RUNNER = Path(__file__).with_name("p1_s02_runner.py")

COUNTERS = (
    "SELECT schemaname, relname, n_tup_ins, n_tup_upd, n_tup_del FROM pg_stat_user_tables "
    "ORDER BY schemaname, relname"
)
COLUMNS = (
    "SELECT table_schema, table_name, column_name, data_type, ordinal_position "
    "FROM information_schema.columns "
    "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') ORDER BY 1, 2, 5"
)
OTHER_BACKENDS = (
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
    "AND pid <> pg_backend_pid()"
)


def _snapshot(db: PgServer) -> tuple[list[Any], list[Any]]:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        return (
            [tuple(r) for r in conn.execute(COUNTERS).fetchall()],
            [tuple(r) for r in conn.execute(COLUMNS).fetchall()],
        )


def _quiet(db: PgServer) -> bool:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        row = conn.execute(OTHER_BACKENDS).fetchone()
    return row is not None and row[0] == 0


def _stable(db: PgServer) -> tuple[list[Any], list[Any]]:
    """A snapshot that is unchanged one second later (the statistics are flushed)."""
    wait_until(lambda: _quiet(db), "the other sessions on the source database to end")
    snap = _snapshot(db)
    for _ in range(60):
        time.sleep(1)
        again = _snapshot(db)
        if again == snap:
            return snap
        snap = again
    raise AssertionError("pg_stat_user_tables kept changing for 60 s")


def test_P1_S02_T05_two_million_rows_peak_rss_and_select_only_source(
    src_pg: PgServer, work_db: WorkDb
) -> None:
    with pg_database(src_pg) as db:
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("CREATE TABLE public.t (id int PRIMARY KEY, v text)")
            # N_DISTINCT = 500000 and N_ROWS = 2000000: every value appears four times
            conn.execute(
                "INSERT INTO public.t SELECT i, 'value ' || (i % 500000) "
                "FROM generate_series(1, 2000000) i"
            )
            conn.execute("VACUUM ANALYZE public.t")
            counts = conn.execute("SELECT count(*), count(DISTINCT v) FROM public.t").fetchone()
        assert counts == (N_ROWS, N_DISTINCT), "fixture table"
        binding_id = make_binding(work_db, Case("atomic", None, False), "postgres", "public", {})
        before = _stable(db)

        cmd = [sys.executable, "-c", RSS_WRAPPER, "uv", "run", "--frozen", "--project", str(REPO)]
        cmd += ["python", str(RUNNER), str(binding_id)]
        env = child_env(
            {"P1S02_WORK_URL": work_db.app_url(), "P1S02_SRC_URL": db.admin_url(db.database)}
        )
        r = subprocess.run(
            cmd, env=env, capture_output=True, text=True, timeout=TIMEOUT_S, check=False
        )
        tail = ((r.stdout or "") + (r.stderr or ""))[-3000:]
        assert r.returncode == 0, f"the stream run exited {r.returncode}:\n{tail}"
        m = MAXRSS.search(r.stderr or "")
        assert m, f"no MAXRSS_KB line from the wrapper:\n{tail}"
        rss = int(m.group(1)) * 1024
        after = _stable(db)

        values = read_values(work_db, binding_id)
        variants = read_variants(work_db, binding_id)
        save_json(
            "t05_stream_rss",
            {
                "max_rss_bytes": rss,
                "limit_bytes": RSS_LIMIT_BYTES,
                "rows": N_ROWS,
                "distinct": len(values),
            },
        )
        assert len(values) == N_DISTINCT and len(variants) == N_DISTINCT
        assert sum(v["occurrences"] for v in values.values()) == N_ROWS
        assert rss < RSS_LIMIT_BYTES, f"peak RSS {rss} bytes, the limit is {RSS_LIMIT_BYTES}"
        assert after[0] == before[0], "pg_stat_user_tables write counters changed: not SELECT-only"
        assert after[1] == before[1], "information_schema.columns changed during the run"
