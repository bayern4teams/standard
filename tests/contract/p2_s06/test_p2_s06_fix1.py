"""P2-S06 fix round 1, X-series (REDTEAM.md findings F1 and F2, both medium).

The LLM is a real HTTP server of the P2-S02 kind (`tests/unit/model_server.py`, L5: the model is
the boundary we do not own); everything else is real: Postgres, the `std` command, the tools.
Each run has three values; the second one ("job1") gets the hostile reply, the others a normal one.

X01 (F1): a model reply of a shape the client cannot use (a tool call without `function` or `id`,
`arguments` as an object, `tool_calls` as a string) must not escape tier 3 as KeyError or
TypeError. Expected, from the existing code and the schema: `work.run.status` is CHECKed to
`running`, `done` or `failed` (0001_core.sql), and `pipeline.run` and tier 3's own `ModelError`
path both close the row as `failed` with the error text, so the row must not stay `running`. A
value without an answer gets no suggestion. When the run fails, the CLI line carries a `Fix:` about
the model reply (J11), not the generic "std db migrate ... SRC_* block" that is for an input
database. The failure is recorded: `work.run.error`, or a `work.work_queue` row for the value.

X02 (F2): a NUL character in the search text, `entity_type`, `reason` or a tool-call argument, or
`NaN` in the answer JSON, must not abort the whole run: the other values still get their
suggestion in the same run (30-phase-2.md P2-S06: a bad tool call gets an error message, not an
exception; one value's bad answer is that value's problem). The bad value either fails cleanly
(no suggestion, a recorded failure) or is answered after the bad part was refused; both are fine.

The surface is described in p2_s06_world.py. Nothing here imports `standard.*`.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest
from p2_s06_world import gpu_world, model_server, set_env
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env
from support.evidence import register_secret

JOB = re.compile(r"job(\d+)")
CANDIDATE = re.compile(r"^- (-?\d+):", re.M)
BAD_JOB = 1  # of jobs 0, 1, 2
N_VALUES = 3
# What a CLI line for an unusable model reply must not say: this is the Fix of an input database.
WRONG_FIX = ("SRC_", "std db migrate")

FINAL_NORMAL = '{{"entity_id": {entity}, "match_type": "exact", "evidence": [], "reason": "r"}}'

# F1: the second reply of job 1 (the first reply of its conversation) has this tool_calls value.
MALFORMED_CALLS: dict[str, Any] = {
    "no_function": [{"id": "x", "type": "function"}],
    "no_id": [{"type": "function", "function": {"name": "get_entity", "arguments": "{}"}}],
    "arguments_object": [
        {
            "id": "x",
            "type": "function",
            "function": {"name": "get_entity", "arguments": {"entity_id": 1}},
        }
    ],
    "tool_calls_string": "get_entity",
}


def tool_call(name: str, arguments: dict[str, Any] | str) -> list[dict[str, Any]]:
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return [{"id": "c1", "type": "function", "function": {"name": name, "arguments": raw}}]


def reply(content: str | None, calls: Any = None) -> tuple[int, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if calls is not None:
        message["tool_calls"] = calls
    return 200, {"choices": [{"message": message}]}


class Scenario:
    """Three values, a fake LLM that behaves for jobs 0 and 2 and runs `hostile` for job 1."""

    def __init__(self, refdb: PgServer, work_db: WorkDb, tmp_path: Path, hostile: Any) -> None:
        self.work, self.hostile = work_db, hostile
        self.model = f"x-llm-{uuid.uuid4().hex[:8]}"
        self.key = f"x-key-{uuid.uuid4().hex}"
        register_secret(self.key)
        self.server = model_server(self.answer)
        self.env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
        set_env(
            self.env,
            STD_LLM_URL=self.server.url,
            STD_LLM_MODEL=self.model,
            STD_GPU_API_KEY=self.key,
            STD_GPU_MAX_RETRIES="0",
            STD_GPU_CONNECT_TIMEOUT_S="2",
        )
        self.refdb, self.world, self.out, self.code = refdb, None, "", -1

    def answer(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        if path.endswith("/models"):
            return 200, {"data": [{"id": self.model, "max_model_len": 1}]}
        user = body["messages"][1]["content"]
        job = int(JOB.search(user).group(1))  # type: ignore[union-attr]
        first = int(CANDIDATE.findall(user)[0])
        last = body.get("tool_choice") == "none"
        rounds = sum(1 for m in body["messages"] if m["role"] == "assistant")
        if job == BAD_JOB:
            bad = self.hostile(rounds, last, first)
            if bad is not None:
                return bad
        return reply(FINAL_NORMAL.format(entity=first) if last else "ok")

    def __enter__(self) -> Scenario:
        self.cm = gpu_world(
            self.refdb, self.work, self.env, N_VALUES, tiers=[0, 1, 3], models={"tier3": self.model}
        )
        self.world = self.cm.__enter__()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.cm.__exit__(*exc)
        self.server.close()

    def go(self) -> None:
        binding = str(self.world.binding_id)
        done = run_std(["run", "--binding", binding, "--phase", "tier3"], self.env)
        self.out = done.stdout + done.stderr
        self.code = done.returncode

    def q(self, query: str, *args: Any) -> list[Any]:
        with psycopg.connect(self.work.admin_url(), autocommit=True) as conn:
            return conn.execute(query, list(args)).fetchall()

    def suggested(self) -> list[int]:
        """The jobs (0, 1, 2) that have a tier-3 suggestion."""
        ids = list(self.world.values)
        rows = self.q("SELECT value_id FROM work.suggestion WHERE tier = 3")
        have = {r[0] for r in rows}
        return [job for job, vid in enumerate(ids) if vid in have]

    def runs(self) -> list[tuple[str, str | None]]:
        return self.q("SELECT status, error FROM work.run ORDER BY run_id")

    def queued(self) -> int:
        return self.q("SELECT count(*) FROM work.work_queue")[0][0]


def check_run_closed(s: Scenario) -> str:
    """The run row is final and the failure is recorded; returns its status."""
    printed = f"\nexit {s.code}, runs {s.runs()}, output:\n{s.out[-1500:]}"
    runs = s.runs()
    assert len(runs) == 1, f"expected one run row{printed}"
    status, error = runs[0]
    assert status in ("done", "failed"), (
        f"the run row stays '{status}' after the run ended: the audit table says a dead run is "
        f"active{printed}"
    )
    assert (status == "failed") == (s.code != 0), f"status and exit code disagree{printed}"
    if status == "failed":
        assert error, f"a failed run has no error text{printed}"
    else:
        assert BAD_JOB in s.suggested() or s.queued() > 0, (
            f"the unusable value has no suggestion and left no record at all{printed}"
        )
    return status


@pytest.mark.parametrize("shape", sorted(MALFORMED_CALLS))
def test_P2_S06_X01_a_malformed_model_reply_fails_the_value_not_the_audit_trail(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, shape: str
) -> None:
    def hostile(rounds: int, last: bool, first: int) -> tuple[int, Any] | None:
        return reply(None, MALFORMED_CALLS[shape]) if rounds == 0 and not last else None

    with Scenario(refdb, work_db, tmp_path, hostile) as s:
        s.go()
        printed = f"\nexit {s.code}, runs {s.runs()}, output:\n{s.out[-1500:]}"
        status = check_run_closed(s)
        assert BAD_JOB not in s.suggested(), f"the unusable reply produced a suggestion{printed}"
        assert 0 in s.suggested(), f"the value before the bad one lost its suggestion{printed}"
        if status == "failed":
            line = s.out.lower()
            assert "fix:" in line, f"the CLI line has no Fix{printed}"
            assert not any(w in s.out for w in WRONG_FIX), (
                f"the Fix is about the input database, not the model reply{printed}"
            )
            assert "llm" in line or "model" in line, f"the Fix does not name the model{printed}"


def nul_search(rounds: int, last: bool, first: int) -> tuple[int, Any] | None:
    if rounds == 0 and not last:
        arguments = {"text": "a\u0000b", "entity_type": "organization"}
        return reply(None, tool_call("search_reference", arguments))
    return None


def nul_entity_type(rounds: int, last: bool, first: int) -> tuple[int, Any] | None:
    if rounds == 0 and not last:
        arguments = {"text": "ab", "entity_type": "org\u0000"}
        return reply(None, tool_call("search_reference", arguments))
    return None


def nul_argument(rounds: int, last: bool, first: int) -> tuple[int, Any] | None:
    if rounds == 0 and not last:
        return reply(None, tool_call("get_entity", '{"entity_id": 1, "note": "\\u0000"}'))
    return None


def nul_reason(rounds: int, last: bool, first: int) -> tuple[int, Any] | None:
    if last:
        answer = {"entity_id": None, "match_type": "none", "evidence": [], "reason": "a\u0000b"}
        return reply(json.dumps(answer))
    return None


def nan_answer(rounds: int, last: bool, first: int) -> tuple[int, Any] | None:
    if last:  # `NaN` is not JSON, but Python's json.loads reads it
        return reply(
            '{"entity_id": null, "match_type": "none", "reason": "r", '
            '"evidence": [{"entity_id": 1, "quote": NaN}]}'
        )
    return None


HOSTILE = {
    f.__name__: f for f in (nul_search, nul_entity_type, nul_argument, nul_reason, nan_answer)
}


@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_P2_S06_X02_a_nul_character_or_nan_fails_one_value_not_the_run(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, name: str
) -> None:
    with Scenario(refdb, work_db, tmp_path, HOSTILE[name]) as s:
        s.go()
        printed = f"\nexit {s.code}, runs {s.runs()}, output:\n{s.out[-1500:]}"
        check_run_closed(s)
        have = s.suggested()
        assert 0 in have, f"the value before the bad one lost its suggestion{printed}"
        assert 2 in have, f"the value after the bad one was never processed{printed}"
        assert not any(w in s.out for w in WRONG_FIX), (
            f"the Fix is about the input database, not the model reply{printed}"
        )
