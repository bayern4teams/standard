"""Helpers of the P2-S02 contract tests (30-phase-2.md P2-S02, model client, System-One adapter,
retries and queue).

The plan names the files `models/client.py`, `models/systemone.py`, `models/gpuqueue.py` and the
function `gpuqueue.backoff(n, rng)`; it names no class or method of the client and no command for
T07. The surface the tests use is the smallest one (open questions in progress.md):

- `ModelClient(settings)` in `standard.models.client`, with `health(role) -> bool`,
  `models(role) -> list[str]` (raises when the configured model is not served: "endpoint serves
  <ids>, expected <model>"), `engine(role) -> "llamacpp" | "vllm"`,
  `embed(texts) -> list[list[float]]`,
  `rerank(query, documents) -> list[float]` (scores in document order) and
  `chat(messages, schema=None) -> dict` (the `choices[0].message`). `role` is the middle word of
  the settings keys: `embed`, `rerank`, `decision`, `llm`.
- `ask(client, state, questions) -> {question id: {option: probability}}` in
  `standard.models.systemone`. `questions` stays the list `[{"id", "type", "criteria"}]` (the
  accepted P2-S02 surface); the adapter converts it to the live wire form — `POST /decide` with
  `questions` as a dict keyed by id (EXECUTE-2026-12-03 Q3).
- `std model send --role llm --binding ID`: sends the binding's observed values to the endpoint of
  the role in one batch; when the retries run out it queues them and exits 0 with "N values queued".

Endpoints come only from the owner's `.env` through `support.containers.repo_env` and the
project's `Settings`; no URL, model name or key is ever printed in an assertion message. Nothing
here imports `standard.*` at module level (03 §2).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import psycopg
import pytest
from support.containers import WorkDb, repo_env
from support.evidence import record_fact, register_secret

ROLES = ("embed", "rerank", "decision", "llm")
# 03 §5, the message of a GPU test whose endpoint is down or not configured.
ENDPOINT_DOWN = (
    "GPU endpoint {role} unreachable or not configured; owner must start the {role} model "
    "(90-owner-actions.md §5)"
)
CLOSED_PORT_URL = "http://127.0.0.1:9"  # nothing listens on the discard port: connection refused
VALUES = ("alpha", "beta", "gamma")  # one batch of values for T07 and T08


def gpu_settings(role: str, **overrides: Any) -> Any:
    """`Settings` with the owner's GPU keys (never the other keys of .env). Fails the test with
    the 03 §5 message when the URL or the model of `role` is not configured."""
    from standard.config import Settings

    owner = repo_env()
    url, model = (
        owner.get(f"STD_{role.upper()}_URL", ""),
        owner.get(f"STD_{role.upper()}_MODEL", ""),
    )
    if not url or not model:
        pytest.fail(ENDPOINT_DOWN.format(role=role), pytrace=False)
    register_secret(owner.get("STD_GPU_API_KEY", ""))
    keys = {
        k.lower(): v
        for k, v in owner.items()
        if k.startswith("STD_") and k.split("_")[1] in {"GPU", *(r.upper() for r in ROLES)}
    }
    keys.update(overrides)
    # The required database URLs are not used by the client.
    return Settings(std_admin_url="x://x", std_ref_url="x://x", std_work_url="x://x", **keys)


def gpu_client(role: str, **overrides: Any) -> Any:
    """A client for the endpoint of `role`, after the 03 §5 check: `/health` must answer 200."""
    from standard.models.client import ModelClient

    client = ModelClient(gpu_settings(role, **overrides))
    if not client.health(role):
        pytest.fail(ENDPOINT_DOWN.format(role=role), pytrace=False)
    if role == "decision":
        # Service fact of the owner's live decider (EXECUTE-2026-12-03 Q3, probed 2026-12-03): it
        # answers `/health` and `POST /decide` but serves no `/models` (HTTP 404), so the model
        # IDs cannot be recorded; the evidence records that fact instead (03 §5 records it).
        record_fact("gpu_models", role, "no /models on the decision service (live, 2026-12-03)")
    else:
        # 03 §5: the model IDs go to the evidence.
        record_fact("gpu_models", role, client.models(role))
    return client


def served_model(role: str) -> str:
    return repo_env().get(f"STD_{role.upper()}_MODEL", "")


# --------------------------------------------------------------------------- T07 and T08 world


def plant_values(work: WorkDb, names: tuple[str, ...] = VALUES) -> list[int]:
    """One confirmed binding with one observed value per name; returns the value IDs."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p2-s02', 'system', 'suggestion.record', 'run', 'p2-s02') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('p2s02', 'postgres', "
            "'P2S02') RETURNING db_id"
        ).fetchone()
        assert ev is not None and db is not None
        binding = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, status, event_id) "
            "VALUES (%s, 'public', 't', 'c', 'text', 'skill', 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], ev[0]],
        ).fetchone()
        assert binding is not None
        ids = []
        for name in names:
            row = conn.execute(
                "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                "display_value, occurrences) VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
                [binding[0], name, name],
            ).fetchone()
            assert row is not None
            ids.append(int(row[0]))
        return [int(binding[0]), *ids]


def set_env(env: Path, **values: str) -> None:
    """Set or replace keys of a `.env` written by `write_env` (the mode 600 stays)."""
    lines = [ln for ln in env.read_text(encoding="utf-8").splitlines() if ln]
    keys = {ln.partition("=")[0] for ln in lines}
    lines = [
        f"{ln.partition('=')[0]}={values[ln.partition('=')[0]]}"
        if ln.partition("=")[0] in values
        else ln
        for ln in lines
    ]
    lines += [f"{k}={v}" for k, v in values.items() if k not in keys]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")


def count_events(work: WorkDb, action: str) -> int:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        row = conn.execute(
            "SELECT count(*) FROM work.decision_event WHERE action = %s", [action]
        ).fetchone()
    assert row is not None
    return int(row[0])


def queued(work: WorkDb) -> list[tuple[int, str]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        rows = conn.execute(
            "SELECT value_id, reason FROM work.work_queue ORDER BY value_id"
        ).fetchall()
    return [(int(r[0]), str(r[1])) for r in rows]


def check_retried_then_queued(work: WorkDb, value_ids: list[int], printed: str) -> None:
    """The T07 and T08 outcome: 2 retries, the values queued as `gpu_unavailable`."""
    n = len(value_ids)
    assert re.search(rf"\b{n} values queued\b", printed), (
        f"no '{n} values queued':\n{printed[-2000:]}"
    )
    assert count_events(work, "gpu.retry") == 2, "expected 2 gpu.retry events (MAX_RETRIES=2)"
    assert count_events(work, "gpu.queue") == 1, "expected 1 gpu.queue event (one batch)"
    assert queued(work) == [(v, "gpu_unavailable") for v in value_ids]
