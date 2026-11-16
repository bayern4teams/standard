"""Helpers of the P2-S08 contract tests (30-phase-2.md P2-S08, phase commands and orchestration).

Scope (owner, 2026-11-15): the embedder, the reranker and the decision model are not available. The
phases `tier0`, `tier1` (lexical, `match/tier1.py::retrieve`) and `tier3` (P2-S06) are tested; the
phases `rerank` and `tier2` and the plan's T01 (gpu, the full sequence) are not written.

The plan names `std run --binding ID --phase P`, `std run --db NAME`, the events `phase.start`
and `phase.end` "with counts", exit code 5 with the message "start <model> on the GPU
(90-owner-actions.md §5), then re-run" and "values that can't be processed are queued". It names no
event payload, no output line and no queue rule. The surface the tests use is the smallest one;
every choice is listed in evidence/P2-S08/progress.md for the owner:

- `std run --binding ID --phase tier0|tier1|tier3` and `std run --db NAME --phase P` (every
  confirmed binding of the database; a binding that is only `suggested` is not run).
- Events: per phase run one `phase.start` and one `phase.end` on `work.decision_event`, with
  `subject_kind = 'binding'`, `subject_id = str(binding_id)` and `payload` keys `phase` (the phase
  name, both events) and `processed` (an int, `phase.end` only: the values the phase handled).
- A model call is a POST to the endpoint (`/chat/completions`, `/embeddings`); the `/models` health
  check is a GET and does not count.
- "Without changing any state" is read as: `work.value_mapping`, `work.candidate_set`,
  `work.suggestion` and `work.work_queue` are the same before and after.
- The tier-1 input is `work.value_mapping` (current row, state `needs_review`, `ambiguous` or
  `unresolved`); its output `work.candidate_set(stage = 'retrieved')` for the current fingerprint
  (`pipeline.fingerprint`), best candidate first, each with `entity_id` and `lexical`.
- The queue is `work.work_queue` (`phase`, `reason = 'gpu_unavailable'`).
- A phase the policy does not enable for the type exits 0 and prints a line with the word
  "skipped" and the entity type.

Nothing here imports `standard.*` at module level (03 §2).
"""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from p2_s06_world import (
    CLOSED_PORT_URL,
    drop_planted,
    gpu_world,
    model_server,
    register,
    set_env,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env

EXIT_ENDPOINT_DOWN = 5  # 30-phase-2.md P2-S08
DOWN_MESSAGE = "start {model} on the GPU (90-owner-actions.md §5), then re-run"
OLD_FP = "0" * 64  # a fingerprint that is not the current one
OPEN_STATES = ("needs_review", "ambiguous", "unresolved")
CANDIDATE = re.compile(r"^- (-?\d+):", re.M)
JOB = re.compile(r"job(\d+)")
FINAL = '{{"entity_id": {entity}, "match_type": "exact", "evidence": [], "reason": "r"}}'
SNAPSHOT_SQL = {
    "mapping": "SELECT mapping_id, value_id, state, entity_id, valid_to IS NULL FROM "
    "work.value_mapping ORDER BY 1",
    "candidate_set": "SELECT value_id, ref_fingerprint, stage, candidates::text, created_at FROM "
    "work.candidate_set ORDER BY 1, 2, 3",
    "suggestion": "SELECT suggestion_id, value_id, tier FROM work.suggestion ORDER BY 1",
    "work_queue": "SELECT value_id, phase, reason, attempts FROM work.work_queue ORDER BY 1, 2",
}


def snapshot(work: WorkDb) -> dict[str, list[Any]]:
    """The state a phase may change (see the module text), as rows."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        return {k: conn.execute(q).fetchall() for k, q in SNAPSHOT_SQL.items()}


def rows(work: WorkDb, query: str, *args: Any) -> list[tuple[Any, ...]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        return conn.execute(query, list(args)).fetchall()


def phase(env: Path, phase_name: str, *target: str) -> subprocess.CompletedProcess[str]:
    """`std run <target> --phase <phase_name>`; `target` is `--binding ID` or `--db NAME`."""
    return run_std(["run", *target, "--phase", phase_name], env)


def printed(done: subprocess.CompletedProcess[str]) -> str:
    return done.stdout + done.stderr


def phase_events(work: WorkDb, binding_id: int) -> list[tuple[str, dict[str, Any]]]:
    """`(action, payload)` of the phase events of a binding, oldest first."""
    return [
        (a, p)
        for a, p in rows(
            work,
            "SELECT action, payload FROM work.decision_event WHERE action IN "
            "('phase.start', 'phase.end') AND subject_kind = 'binding' AND subject_id = %s "
            "ORDER BY event_id",
            str(binding_id),
        )
    ]


def assert_paired(
    events: list[tuple[str, dict[str, Any]]], phase_name: str, processed: list[int]
) -> None:
    """One `phase.start` then one `phase.end` per run of `phase_name`; the `phase.end` counts are
    `processed`, one per run, oldest first."""
    actions = [a for a, _ in events]
    assert actions == ["phase.start", "phase.end"] * len(processed), (
        f"the phase events are not start/end pairs: {actions}"
    )
    assert all(p.get("phase") == phase_name for _, p in events), (
        f"an event does not name the phase '{phase_name}': {events}"
    )
    ends = [p.get("processed") for a, p in events if a == "phase.end"]
    assert ends == processed, f"phase.end counts {ends}, expected {processed}"


# --------------------------------------------------------------------------- stdref and work


@contextlib.contextmanager
def planted_orgs(refdb: PgServer, names: list[str]) -> Iterator[list[int]]:
    """One committed organization entity (a negative ID, one trusted name) per name; removed at the
    end. Yields the IDs in the order of `names`."""
    base = -(70_000_000 + int(uuid.uuid4().hex[:6], 16) * 1000)
    ids = [base - i for i in range(len(names))]
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as c:
        try:
            c.execute(
                "INSERT INTO ref.entity (entity_id, entity_type, status, version, "
                "created_event_id) SELECT i, 'organization', 'active', 1, 0 "
                "FROM unnest(%s::bigint[]) AS i",
                [ids],
            )
            for eid, name in zip(ids, names, strict=True):
                c.execute(
                    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, "
                    "name_type, source_kind, trusted) VALUES (%s, 'organization', %s, %s, "
                    "'alias', 'p2s08', true)",
                    [eid, name, name],
                )
            yield ids
        finally:
            drop_planted(c, ids)


def tag() -> str:
    return uuid.uuid4().hex[:10]


def plant_db(
    work: WorkDb, db_name: str, specs: list[tuple[str, str, list[str]]]
) -> list[tuple[int, list[int]]]:
    """One source database `db_name` with one binding per spec `(status, entity_type, names)`
    (status `confirmed` or `suggested`) and one observed value per name. Returns
    `(binding_id, value_ids)` per spec."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p2-s08', 'system', 'binding.confirm', 'run', 'p2-s08') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) "
            "RETURNING db_id",
            [db_name, db_name.upper()],
        ).fetchone()
        assert ev is not None and db is not None
        out = []
        for i, (status, entity_type, names) in enumerate(specs):
            b = conn.execute(
                "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
                "data_type, entity_type, status, event_id) "
                "VALUES (%s, 'public', 't', %s, 'text', %s, %s, %s) RETURNING binding_id",
                [db[0], f"c{i}", entity_type, status, ev[0]],
            ).fetchone()
            assert b is not None
            ids = []
            for name in names:
                v = conn.execute(
                    "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                    "display_value, occurrences) VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
                    [b[0], name, name],
                ).fetchone()
                assert v is not None
                ids.append(int(v[0]))
            out.append((int(b[0]), ids))
        return out


def add_policy(
    work: WorkDb,
    version: int,
    entity_type: str,
    *,
    tiers: list[int],
    tier3: str | None = None,
    embedder: str | None = None,
) -> None:
    """A new current policy version of the type (the table is append-only)."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p2-s08', 'system', 'policy.change', 'policy', %s) RETURNING event_id",
            [entity_type],
        ).fetchone()
        assert ev is not None
        conn.execute(
            "INSERT INTO work.match_policy_version (entity_type, version, error_target, "
            "audit_rate, k, tier3_model, embedder_model, enabled_tiers, tier0_paused, event_id, "
            "tier3_band_low, tier3_band_high) VALUES (%s, %s, 0.01, 0.05, 4, %s, %s, %s, false, "
            "%s, 0.35, 0.875)",
            [entity_type, version, tier3, embedder, tiers, ev[0]],
        )


def current_fingerprint(refdb: PgServer, work: WorkDb, version: int) -> str:
    from standard.match.pipeline import fingerprint

    with (
        psycopg.connect(refdb.app_url("stdref"), autocommit=True) as ref,
        psycopg.connect(work.app_url(), autocommit=True) as w,
    ):
        return fingerprint(ref, w, version)


def plant_mapping(
    work: WorkDb, value_id: int, fp: str, state: str, entity_id: int | None = None
) -> None:
    """The current mapping row of a value as tier 0 leaves it."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p2-s08', 'system', 'suggestion.record', 'run', 'p2-s08') RETURNING event_id"
        ).fetchone()
        assert ev is not None
        conn.execute(
            "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier,"
            " reason, ref_fingerprint, event_id) VALUES (%s, %s, %s, %s, 'tier0.none', 0, "
            "'p2s08', %s, %s)",
            [value_id, state, entity_id, "exact" if entity_id else None, fp, ev[0]],
        )


def plant_retrieved(work: WorkDb, value_id: int, fp: str, entity_id: int) -> None:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        conn.execute(
            "INSERT INTO work.candidate_set (value_id, ref_fingerprint, stage, candidates) "
            "VALUES (%s, %s, 'retrieved', %s::jsonb)",
            [
                value_id,
                fp,
                json.dumps([{"entity_id": entity_id, "name_id": None, "lexical": 0.5}]),
            ],
        )


# --------------------------------------------------------------------------- tier 1 world


@dataclass
class Tier1World:
    """Organization values as tier 0 leaves them, in one binding, none with candidates yet."""

    binding_id: int
    values: list[int]
    entities: list[int]  # entities[i] has exactly the name of values[i]
    fp: str
    env: Path


@contextlib.contextmanager
def tier1_world(
    refdb: PgServer,
    work: WorkDb,
    tmp_path: Path,
    n: int,
    states: list[str] | None = None,
    llm: FakeLlm | None = None,
) -> Iterator[Tier1World]:
    """`n` organization values, each with one stdref entity of the same trusted name, and a current
    mapping of `states[i]` (default `needs_review`; `resolved` names the value's own entity).
    The `.env` points the embedder at a closed port: an organization is not a vector type, so
    tier 1 must not need it. With `llm`, tier 3 is enabled: its model is registered, in the policy
    and in `.env` with the URL of `llm`."""
    t = tag()
    names = [f"zz p2s08 {t} job{i}" for i in range(n)]
    with planted_orgs(refdb, names) as entities:
        ((binding_id, values),) = plant_db(work, "p2s08", [("confirmed", "organization", names)])
        add_policy(
            work, 2, "organization", tiers=[0, 1, 3] if llm else [0, 1],
            tier3=llm.model if llm else None,
        )  # fmt: skip
        fp = current_fingerprint(refdb, work, 2)
        for i, vid in enumerate(values):
            state = states[i] if states else "needs_review"
            plant_mapping(work, vid, fp, state, entities[i] if state == "resolved" else None)
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work.name)
        set_env(env, STD_EMBED_URL=CLOSED_PORT_URL, STD_EMBED_MODEL="p2s08-embed")
        if llm:
            set_env(
                env,
                STD_LLM_URL=llm.server.url,
                STD_LLM_MODEL=llm.model,
                STD_GPU_MAX_RETRIES="0",
                STD_GPU_CONNECT_TIMEOUT_S="2",
            )
            register(env, llm.model, "llm", "p2s08-llm")
        yield Tier1World(binding_id, values, entities, fp, env)


# --------------------------------------------------------------------------- tier 3 with a model


class FakeLlm:
    """The reasoning LLM as a real HTTP server of the P2-S02 kind (`tests/unit/model_server.py`,
    L5: the model is the boundary we do not own). It answers every question with the first
    candidate of the prompt, and records every request."""

    def __init__(self) -> None:
        self.model = f"p2s08-llm-{uuid.uuid4().hex[:8]}"
        self.server = model_server(self.answer)

    def answer(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        if path.endswith("/models"):
            return 200, {"data": [{"id": self.model, "max_model_len": 1}]}
        user = body["messages"][1]["content"]
        first = int(CANDIDATE.findall(user)[0])
        content = FINAL.format(entity=first) if body.get("tool_choice") == "none" else "ok"
        return 200, {"choices": [{"message": {"role": "assistant", "content": content}}]}

    def calls(self) -> list[dict[str, Any]]:
        """The model calls so far: the POSTs (the health check is a GET)."""
        return [r for r in self.server.requests if r["method"] == "POST"]

    def jobs(self) -> list[int]:
        """The job number of each call's value, in the order of the calls."""
        return [int(JOB.search(r["body"]["messages"][1]["content"]).group(1)) for r in self.calls()]  # type: ignore[union-attr]


@dataclass
class Tier3World:
    binding_id: int
    values: dict[int, str]
    llm: FakeLlm
    env: Path
    extra: list[Any] = field(default_factory=list)


@contextlib.contextmanager
def tier3_world(
    refdb: PgServer, work: WorkDb, tmp_path: Path, n: int, tiers: list[int]
) -> Iterator[Tier3World]:
    """The planted tier-3 world of P2-S06 (`gpu_world`: `n` values left by tier 1, the tier-3 model
    registered and in the policy) with the fake LLM as the tier-3 endpoint."""
    llm = FakeLlm()
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work.name)
    set_env(
        env,
        STD_LLM_URL=llm.server.url,
        STD_LLM_MODEL=llm.model,
        STD_GPU_MAX_RETRIES="0",
        STD_GPU_CONNECT_TIMEOUT_S="2",
    )
    try:
        with gpu_world(refdb, work, env, n, tiers=tiers, models={"tier3": llm.model}) as w:
            yield Tier3World(w.binding_id, w.values, llm, env)
    finally:
        llm.server.close()
