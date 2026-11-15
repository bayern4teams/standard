"""Helpers of the P2-S10 contract tests (30-phase-2.md P2-S10, `std policy approve`).

P2-S09 (the benchmark harness) is not built, so the tests write their own report folder in the
format its plan text gives. The plan fixes the file names and what they hold, not every field name.
Readings chosen here (the smallest that fits the text; each is a question to the lead):

- `recommendation.json` is one object keyed by entity type. Each value has the policy columns by
  their column names: `k`, `enabled_tiers`, `tier2_model`, `tier3_model`, `embedder_model`,
  `reranker_model`, `tier3_band_low`, `tier3_band_high`, `calibration` (an object).
- `metrics.json` is one object keyed by entity type (the summary the command shows; no test reads
  its values).
- `run.json` records the SHA-256 of the report files as `{"sha256": {"<file name>": "<hex>"}}`
  for `metrics.json` and `recommendation.json` (P2-S09 item 6: the plan says what `run.json` holds
  but names no field for the file hashes).
- The typed confirmation is `approve policy <type> <sha8>` (P2-S10); the plan does not say which
  hash `<sha8>` is. The tests type back whatever the command prints after `type exactly: `
  (as in P2-S01) and only check its shape: eight lower-case hex digits.

Nothing here imports `standard.*` (03 §2).
"""

from __future__ import annotations

import hashlib
import json
import os
import pty
import re
import select
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
from support.cli import REPO, child_env
from support.containers import PgServer, WorkDb, write_env

ACTOR = "test-owner"
OWNER_TIMEOUT_S = 600
TYPE_EXACTLY = re.compile(r"type exactly: (.*?)\r?\n")
# 02 §4: an owner-only command without a terminal.
OWNER_ONLY = "owner-only command: run it yourself in a terminal"
SEED_POLICY_CHANGES = 12  # stdwork/0004 writes one policy.change per entity type
TYPE = "occupation"
OTHER_TYPE = "skill"

# Models the recommendation names: (model_key, register role, family).
MODELS = {
    "embedder": ("bge-m3", "embedder", "bge"),
    "reranker": ("qwen3-reranker-4b", "reranker", "qwen"),
    "tier2": ("gemma-3-27b", "decision", "gemma"),
    "tier3": ("gpt-oss-120b", "llm", "gpt-oss"),
}

RECOMMENDATION: dict[str, dict[str, Any]] = {
    TYPE: {
        "k": 20,
        "enabled_tiers": [0, 1, 2, 3],
        "tier2_model": "gemma-3-27b",
        "tier3_model": "gpt-oss-120b",
        "embedder_model": "bge-m3",
        "reranker_model": "qwen3-reranker-4b",
        "tier3_band_low": 0.35,
        "tier3_band_high": 0.875,
        "calibration": {"tier2": {"x": [0.0, 0.5, 1.0], "y": [0.0, 0.625, 1.0]}},
    },
    OTHER_TYPE: {
        "k": 10,
        "enabled_tiers": [0, 1],
        "tier2_model": None,
        "tier3_model": None,
        "embedder_model": "bge-m3",
        "reranker_model": None,
        "tier3_band_low": None,
        "tier3_band_high": None,
        "calibration": {},
    },
}
METRICS: dict[str, dict[str, Any]] = {
    TYPE: {"tier0": {"precision": 0.995, "coverage": 0.5}, "recall_at_k": {"20": 0.992}},
    OTHER_TYPE: {"tier0": {"precision": 0.99, "coverage": 0.25}, "recall_at_k": {"10": 0.99}},
}
REPORT_FILES = ("metrics.json", "recommendation.json")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_env(folder: Path, refdb: PgServer, work: WorkDb) -> Path:
    return write_env(folder / "env", refdb=refdb, work_db=work.name)


def write_report(folder: Path) -> Path:
    """A report folder as P2-S09 writes it: the two files and `run.json` with their SHA-256."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "metrics.json").write_text(json.dumps(METRICS, indent=2), encoding="utf-8")
    (folder / "recommendation.json").write_text(
        json.dumps(RECOMMENDATION, indent=2), encoding="utf-8"
    )
    run = {"name": "test-run", "sha256": {name: sha256(folder / name) for name in REPORT_FILES}}
    (folder / "run.json").write_text(json.dumps(run, indent=2), encoding="utf-8")
    return folder


def approve_args(report: Path, entity_type: str = TYPE, *extra: str) -> list[str]:
    return [
        "policy", "approve", "--report", str(report), "--type", entity_type, *extra,
        "--actor", ACTOR, "--actor-type", "human",
    ]  # fmt: skip


def register_args(key: str, role: str, family: str) -> list[str]:
    return [
        "model", "register", "--key", key, "--role", role, "--family", family,
        "--served-name", key, "--licence", "MIT", "--actor", ACTOR, "--actor-type", "human",
    ]  # fmt: skip


def owner_run(
    env: Path, args: list[str], answer: Callable[[str], str] | None = None
) -> tuple[int, str]:
    """Run `std <args>` under a pseudo-terminal. When the command prints `type exactly: X`, type
    `answer(X)` (default: X itself) and Enter. Returns (exit code, everything it printed)."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=env.parent,
        env=child_env(),
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    buf = b""
    typed = False
    deadline = time.monotonic() + OWNER_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
                shown = TYPE_EXACTLY.findall(buf.decode("utf-8", "replace"))
                if shown and not typed:
                    text = shown[0] if answer is None else answer(shown[0])
                    os.write(master, (text + "\n").encode())
                    typed = True
            elif proc.poll() is not None:
                break
        else:
            proc.kill()
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    return code, buf.decode("utf-8", "replace")


def register_models(env: Path) -> None:
    """Register the four models the recommendation names, the way the P2-S01 tests do."""
    for key, role, family in MODELS.values():
        code, printed = owner_run(env, register_args(key, role, family))
        assert code == 0, f"`std model register {key}` exited {code}:\n{printed[-2000:]}"


def policy_rows(work: WorkDb) -> list[tuple[Any, ...]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        return conn.execute(
            "SELECT entity_type, version, error_target, audit_rate, k, enabled_tiers, tier2_model, "
            "tier3_model, embedder_model, reranker_model, tier3_band_low, tier3_band_high, "
            "calibration, tier0_paused, event_id FROM work.match_policy_version "
            "ORDER BY entity_type, version"
        ).fetchall()


def event_count(work: WorkDb, action: str) -> int:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        row = conn.execute(
            "SELECT count(*) FROM work.decision_event WHERE action = %s", [action]
        ).fetchone()
    assert row is not None
    return int(row[0])


def event_payloads(work: WorkDb, action: str) -> list[str]:
    """The payload and evidence of every event of the action, as JSON text."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        rows = conn.execute(
            "SELECT payload::text || evidence::text FROM work.decision_event WHERE action = %s",
            [action],
        ).fetchall()
    return [r[0] for r in rows]
