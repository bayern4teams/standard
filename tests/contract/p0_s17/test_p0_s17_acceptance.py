"""P0-S17 contract test T04: read-only acceptance on the owner's input databases (10-phase-0.md
P0-S17, gate G-SRC; 03 §10; X0.2).

The owner adds one `SRC_<NAME>_*` block per input database to the repository's `.env`, with a
read-only user (90-owner-actions.md §3). Until then T04 fails with the gate message, as P0-S12 T06
does for G-VOCAB; 60-cloud-run.md §5 lists P0-S17-T04 as an owner-gate test. An agent never runs
this test against the owner's databases (owner rule, SERVER MODE).

For every block, the test copies the block into the `.env` of a test refdb and runs `std profile
run --db NAME`. Every run is in write mode R: the profile only reads. The proof of 03 §10:

- PostgreSQL: `pg_stat_user_tables` (`n_tup_ins`, `n_tup_upd`, `n_tup_del`) and
  `information_schema.columns` before and after are identical.
- ClickHouse: `system.query_log` of the app's user during the run holds 0 queries of kind Insert,
  Alter, Create, Drop or Delete; when the user cannot read `system.query_log`, `system.parts`
  (rows, bytes) and `system.columns` before and after are identical.

The summary (counts only, no names or values) goes to `evidence/acceptance-<date>/<db>.json`.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path
from typing import Any

import clickhouse_connect
import psycopg
import pytest
from clickhouse_connect.driver.exceptions import DatabaseError as ChDatabaseError
from support.cli import REPO, run_std
from support.containers import repo_env, write_env
from support.evidence import register_secret

SRC_KEY = re.compile(r"^SRC_([A-Za-z0-9_]+)_(KIND|HOST|PORT|DATABASE|USER|PASSWORD|SECURE)$", re.I)

PG_WRITE_COUNTERS = (
    "SELECT schemaname, relname, n_tup_ins, n_tup_upd, n_tup_del FROM pg_stat_user_tables "
    "ORDER BY schemaname, relname"
)
PG_COLUMNS = (
    "SELECT table_schema, table_name, column_name, data_type, ordinal_position "
    "FROM information_schema.columns "
    "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') ORDER BY 1, 2, 5"
)
CH_WRITE_KINDS = ("Insert", "Alter", "Create", "Drop", "Delete")  # 03 §10
CH_QUERY_KINDS = (
    "SELECT query_kind, count() FROM system.query_log WHERE user = {u:String} "
    "AND event_time >= {t0:DateTime} GROUP BY query_kind"
)
CH_PARTS = (
    "SELECT database, table, sum(rows), sum(bytes_on_disk) FROM system.parts "
    "WHERE active AND database = {db:String} GROUP BY database, table ORDER BY table"
)
CH_COLUMNS = (
    "SELECT table, name, type, position FROM system.columns WHERE database = {db:String} "
    "ORDER BY table, position"
)
SUMMARY_SQL = (
    "SELECT count(*), count(DISTINCT (schema_name, table_name)), count(DISTINCT schema_name) "
    "FROM work.profile_column WHERE run_id = %s"
)
RUN_SQL = (
    "SELECT r.run_id, r.status, r.error FROM work.profile_run r "
    "JOIN work.source_db s USING (db_id) WHERE s.name = %s ORDER BY r.run_id DESC LIMIT 1"
)
CH_LOG_WAIT_S = 15  # system.query_log is flushed every 7.5 s by default


def src_blocks() -> dict[str, dict[str, str]]:
    """The SRC_<NAME>_* blocks of the repository's .env: lower-case NAME -> {KEY: value}."""
    blocks: dict[str, dict[str, str]] = {}
    for key, value in repo_env().items():
        if m := SRC_KEY.match(key):
            blocks.setdefault(m[1].lower(), {})[m[2].upper()] = value
    return blocks


def _pg_snapshot(b: dict[str, str]) -> tuple[list[Any], list[Any]]:
    with psycopg.connect(
        host=b["HOST"],
        port=int(b["PORT"]),
        dbname=b["DATABASE"],
        user=b["USER"],
        password=b["PASSWORD"],
        autocommit=True,
    ) as conn:
        return (
            [tuple(r) for r in conn.execute(PG_WRITE_COUNTERS).fetchall()],
            [tuple(r) for r in conn.execute(PG_COLUMNS).fetchall()],
        )


def _pg_stable(b: dict[str, str]) -> tuple[list[Any], list[Any]]:
    """A snapshot that is unchanged one second later (the statistics are flushed)."""
    snap = _pg_snapshot(b)
    for _ in range(60):
        time.sleep(1)
        again = _pg_snapshot(b)
        if again == snap:
            return snap
        snap = again
    raise AssertionError("pg_stat_user_tables kept changing for 60 s")


def _ch(b: dict[str, str]) -> Any:
    return clickhouse_connect.get_client(
        host=b["HOST"],
        port=int(b["PORT"]),
        username=b["USER"],
        password=b["PASSWORD"],
        database=b["DATABASE"],
        secure=b.get("SECURE", "false").lower() == "true",
    )


def _ch_parts(client: Any, db: str) -> list[Any]:
    parameters = {"db": db}
    return [
        client.query(CH_PARTS, parameters=parameters).result_rows,
        client.query(CH_COLUMNS, parameters=parameters).result_rows,
    ]


def _read_only_proof(name: str, b: dict[str, str], run: Any) -> dict[str, Any]:
    """Run `run()` (the profile) between the two readings of 03 §10 and return the proof record."""
    if b["KIND"] == "postgres":
        before = _pg_stable(b)
        run()
        after = _pg_stable(b)
        assert after[0] == before[0], f"{name}: pg_stat_user_tables write counters changed"
        assert after[1] == before[1], f"{name}: information_schema.columns changed"
        return {"method": "pg_stat_user_tables + information_schema.columns", "unchanged": True}
    client = _ch(b)
    t0 = client.query("SELECT now()").result_rows[0][0]
    parts_before = _ch_parts(client, b["DATABASE"])
    run()
    time.sleep(CH_LOG_WAIT_S)
    try:
        kinds = dict(
            client.query(CH_QUERY_KINDS, parameters={"u": b["USER"], "t0": t0}).result_rows
        )
    except ChDatabaseError:
        kinds = {}
    if kinds:
        writes = {k: n for k, n in kinds.items() if k in CH_WRITE_KINDS}
        assert not writes, f"{name}: write queries of the app's user in system.query_log: {writes}"
        return {"method": "system.query_log", "write_queries": 0}
    # no access to system.query_log (or the log holds nothing of the run): compare the tables
    assert _ch_parts(client, b["DATABASE"]) == parts_before, f"{name}: system.parts/columns changed"
    return {"method": "system.parts + system.columns", "unchanged": True}


def test_P0_S17_T04_profile_run_on_every_source_database_writes_nothing(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    blocks = src_blocks()
    if not blocks:
        pytest.fail(
            "G-SRC: no SRC_<NAME>_* block in the repository's .env. Fix: the owner adds one "
            "block per input database, with a read-only user (90-owner-actions.md §3), then "
            "reruns verify.sh",
            pytrace=False,
        )
    # fixtures only after the gate; the names are literals (check_no_mocks.py)
    refdb = request.getfixturevalue("refdb")
    work_db = request.getfixturevalue("work_db")
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    with env.open("a", encoding="utf-8") as f:
        for name, block in blocks.items():
            register_secret(block.get("PASSWORD", ""))
            f.writelines(f"SRC_{name.upper()}_{k}={v}\n" for k, v in block.items())

    out_dir = REPO / "evidence" / f"acceptance-{dt.datetime.now(dt.UTC).date().isoformat()}"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, block in blocks.items():
        results: list[Any] = []

        def run(name: str = name, results: list[Any] = results) -> None:
            results.append(run_std(["profile", "run", "--db", name], env))

        proof = _read_only_proof(name, block, run)
        r = results[0]
        assert r.returncode == 0, (
            f"`std profile run --db {name}` exited {r.returncode}:\n{(r.stdout + r.stderr)[-2000:]}"
        )
        with psycopg.connect(work_db.admin_url()) as conn:
            run_id, status, error = conn.execute(RUN_SQL, [name]).fetchone() or (None, None, None)
            columns, tables, schemas = conn.execute(SUMMARY_SQL, [run_id]).fetchone() or (0, 0, 0)
        assert (status, error) == ("done", None), f"{name}: profile_run {run_id}: {status} {error}"
        assert columns > 0, f"{name}: the profile holds no column"
        summary = {
            "db": name,
            "kind": block["KIND"],
            "profile_run_status": status,
            "schemas": schemas,
            "tables": tables,
            "columns_profiled": columns,
            "write_mode": "R",
            "no_write_proof": proof,
        }
        path = out_dir / f"{name}.json"
        path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        assert json.loads(path.read_text(encoding="utf-8"))["columns_profiled"] == columns
