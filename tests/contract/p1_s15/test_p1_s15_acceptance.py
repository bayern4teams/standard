"""P1-S15 contract test T05: the read-only acceptance on the owner's input databases
(20-phase-1.md P1-S15; 03 §10; #101).

The plan's sentence has an OWNER-ONLY part no automated test may perform: "confirm 1-3 bindings
with the owner (owner-only commands, run by the owner)". This test pins everything testable
around it, as P0-S17 T04 and P3-S10 T04 pin their G-SRC gates:

1. every `SRC_<NAME>_*` block of the repository's `.env` exists (else the G-SRC gate message),
2. the owner's stdwork of the same `.env` (`STD_WORK_URL`) is configured and reachable (else an
   owner-gate message — the acceptance runs in the owner's context, 90-owner-actions.md §3),
3. on that stdwork every source has been profiled with the write mode confirmed to **R** and
   carries **1-3 confirmed bindings** — the outcome of the owner-run owner-only commands;
   without them the test fails with the gate message naming them (it never runs or fakes them:
   02 §4, #101),
4. with those preconditions met, one `std run --binding ID` per binding and the no-write proof
   of 03 §10 around each run (PostgreSQL: `pg_stat_user_tables` counters and
   `information_schema.columns` identical before/after; ClickHouse: 0 write queries of the app's
   user in `system.query_log`, or identical active `system.parts`/`system.columns` without that
   right), 0 new `work.write_batch` rows (no write-back runs in acceptance, #101), and evidence
   with the current-mapping state counts per binding.

The evidence goes to `evidence/P1-S15/acceptance/<db>.json` — this step's own folder, not the
shared `evidence/acceptance-<date>/` of P0-S17, so a rerun can never touch an accepted round
(progress.md, choice 1). An agent never confirms bindings or write modes on the owner's sources
and never drives this test past its gates; only the owner's run can.
"""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlsplit

import psycopg
import pytest
from support.cli import REPO, run_std
from support.containers import repo_env, write_env
from support.evidence import register_secret
from test_p0_s17_acceptance import _read_only_proof

SRC_KEY = re.compile(r"^SRC_([A-Za-z0-9_]+)_(KIND|HOST|PORT|DATABASE|USER|PASSWORD|SECURE)$", re.I)
SECRET_KEY = re.compile(r"(PASSWORD|SECRET|API_KEY|TOKEN)", re.I)

STATE_COUNTS_SQL = (
    "SELECT m.state, count(*) FROM work.value_mapping m "
    "JOIN work.observed_value v USING (value_id) "
    "WHERE v.binding_id = %s AND m.valid_to IS NULL GROUP BY m.state ORDER BY m.state"
)
BATCHES_SQL = "SELECT count(*) FROM work.write_batch WHERE binding_id = %s"


def src_blocks() -> dict[str, dict[str, str]]:
    """The SRC_<NAME>_* blocks of the repository's .env: lower-case NAME -> {KEY: value}."""
    blocks: dict[str, dict[str, str]] = {}
    for key, value in repo_env().items():
        if m := SRC_KEY.match(key):
            blocks.setdefault(m[1].lower(), {})[m[2].upper()] = value
    return blocks


def _gate(text: str) -> NoReturn:
    pytest.fail(f"P1-S15-T05 owner gate: {text}", pytrace=False)


def _work_conn() -> psycopg.Connection[Any]:
    url = repo_env().get("STD_WORK_URL", "")
    if not url:
        _gate(
            "no STD_WORK_URL in the repository's .env — the acceptance runs in the owner's "
            "context, where stdwork is the owner's real work database (90-owner-actions.md §3)"
        )
    try:
        return psycopg.connect(url, autocommit=True)
    except psycopg.Error as exc:
        _gate(
            "the owner's stdwork at STD_WORK_URL is not reachable "
            f"({type(exc).__name__}: {str(exc)[:200]}) — start the owner's stack before "
            "the acceptance (90-owner-actions.md §3)"
        )


def _preconditions(work_url: str, name: str) -> list[int]:
    """The owner-run part pinned as a precondition: profiled, mode R, 1-3 confirmed bindings."""
    with psycopg.connect(work_url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT s.db_id, s.write_mode FROM work.source_db s WHERE s.name = %s", [name]
        ).fetchone()
        if row is None:
            _gate(
                f"{name}: no work.source_db row — the owner profiles it and confirms the mode R "
                f"with the owner-only commands (`std profile run --db {name}`, `std writemode "
                f"confirm --db {name} --mode R`, typed by the owner, 02 §4)"
            )
        db_id, mode = row
        if mode != "R":
            _gate(
                f"{name}: work.source_db.write_mode is {mode!r}, not 'R' — the owner confirms "
                f"`std writemode confirm --db {name} --mode R` (T05: mode R)"
            )
        binding_ids = [
            r[0]
            for r in conn.execute(
                "SELECT binding_id FROM work.source_binding WHERE db_id = %s AND status = "
                "'confirmed' ORDER BY binding_id",
                [db_id],
            ).fetchall()
        ]
    if not 1 <= len(binding_ids) <= 3:
        _gate(
            f"{name}: {len(binding_ids)} confirmed bindings, T05 expects the owner to confirm "
            "1-3 bindings with the owner-only commands (`std bindings confirm`, `std actions "
            "confirm`, typed by the owner in a terminal, #101) — an agent never runs them on "
            "the owner's sources"
        )
    return binding_ids


def _owner_env(tmp_path: Path) -> Path:
    """A `.env` with the owner's own configuration: the STD_*, SRC_* and BACKUP_DIR lines of the
    repository's .env (acceptance runs where the owner configured it)."""
    env = write_env(tmp_path / "env")  # the folder, mode 600 and the placeholder keys
    with env.open("a", encoding="utf-8") as f:
        for line in (REPO / ".env").read_text(encoding="utf-8").splitlines():
            key = line.partition("=")[0]
            if re.match(r"^(STD_|SRC_|BACKUP_DIR)", key):
                f.write(line + "\n")
                value = line.partition("=")[2]
                if SECRET_KEY.search(key):
                    register_secret(value)
    for key, value in repo_env().items():
        if (pw := urlsplit(value).password) and key.startswith("STD_") and key.endswith("_URL"):
            register_secret(pw)
    return env


@pytest.mark.acceptance
def test_P1_S15_T05_run_on_every_source_database_in_mode_r_writes_nothing(tmp_path: Path) -> None:
    blocks = src_blocks()
    if not blocks:
        pytest.fail(
            "G-SRC: no SRC_<NAME>_* block in the repository's .env. Fix: the owner adds one "
            "block per input database, with a read-only user (90-owner-actions.md §3), then "
            "reruns verify.sh",
            pytrace=False,
        )
    work_url = repo_env().get("STD_WORK_URL", "")
    with contextlib.closing(_work_conn()) as conn:  # the gate; the connection is then closed
        assert conn.execute("SELECT 1").fetchone() is not None
    binding_ids = {name: _preconditions(work_url, name) for name in blocks}
    # all gates passed — this is the owner's acceptance context
    env = _owner_env(tmp_path)
    out_dir = REPO / "evidence" / "P1-S15" / "acceptance"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, block in blocks.items():
        per_binding: list[dict[str, Any]] = []
        for binding_id in binding_ids[name]:
            with psycopg.connect(work_url, autocommit=True) as conn:
                row = conn.execute(BATCHES_SQL, [binding_id]).fetchone()
            assert row is not None
            batches_before = int(row[0])
            results: list[Any] = []

            def run(binding_id: int = binding_id, results: list[Any] = results) -> None:
                results.append(run_std(["run", "--binding", str(binding_id)], env))

            proof = _read_only_proof(name, block, run)
            r = results[0]
            assert r.returncode == 0, (
                f"`std run --binding {binding_id}` exited {r.returncode}:"
                f"\n{((r.stdout or '') + (r.stderr or ''))[-2000:]}"
            )
            with psycopg.connect(work_url, autocommit=True) as conn:
                counts = dict(conn.execute(STATE_COUNTS_SQL, [binding_id]).fetchall())
                row = conn.execute(BATCHES_SQL, [binding_id]).fetchone()
            assert row is not None
            batches_after = int(row[0])
            assert batches_after == batches_before, (
                f"{name} binding {binding_id}: {batches_after - batches_before} write batches"
                " during acceptance — no write-back runs in acceptance (#101)"
            )
            per_binding.append(
                {
                    "binding_id": binding_id,
                    "state_counts": {str(k): int(v) for k, v in counts.items()},
                    "write_batches": batches_after,
                    "no_write_proof": proof,
                }
            )
        summary = {
            "step": "P1-S15 T05",
            "db": name,
            "kind": block["KIND"],
            "write_mode": "R",
            "bindings": per_binding,
        }
        path = out_dir / f"{name}.json"
        path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        assert json.loads(path.read_text(encoding="utf-8"))["write_mode"] == "R"
