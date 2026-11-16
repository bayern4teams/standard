"""P2-S06 fix round 2, Y-series (REDTEAM.md round 2: F10, F11, F12, all medium; tier 3 only).

Same world and oracle as the round-1 X-series (test_p2_s06_fix1.py, imported, not copied): a fake
LLM over HTTP (`tests/unit/model_server.py`, L5), three values per run, the second one ("job1")
gets the hostile reply. The expected behaviour is the one X01 and X02 lock for the same classes:

- the run row is final (`done` or `failed`, never `running`; `work.run.status` CHECK in
  0001_core.sql) and status and exit code agree (X01, `check_run_closed`);
- one value's bad model output fails that value only: the value before and the value after it get
  their suggestion in the same run (X02, 30-phase-2.md P2-S06: "a bad tool call gets an error
  message, not an exception");
- the CLI line never carries the wrong Fix of an input database (X01/X02, `WRONG_FIX`).

Y01 (F10): a lone surrogate (`\\ud800`, not encodable in UTF-8 or in jsonb) in the reason, an
evidence key, tool arguments, the raw text of an invalid answer or a tool name.
Y02 (F11): `1e999` and `-1e999` parse as inf, which jsonb cannot store; like the `NaN` of X02,
the answer is an `invalid_answer` for that value.
Y03 (F12): JSON nested 5,000 and 50,000 deep in the final content, in the evidence and in tool
arguments. After a run with a hostile reply, a rerun against a healthy model must end `done`,
answer every value, and leave no `running` row (the stale row of a dead run must not block it).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.containers import PgServer, WorkDb
from test_p2_s06_fix1 import (
    BAD_JOB,
    WRONG_FIX,
    Scenario,
    check_run_closed,
    reply,
    tool_call,
)

LONE = "\ud800"  # a lone high surrogate; JSON text spells it \ud800
# (where, depth). Content 5,000 deep is left out: Python 3.13's JSON decoder reads it, the answer is
# then a list and counts as invalid_answer today, so a test for it cannot fail first (L3). Measured
# on the server in fix round 2: content-5000 passes on the unfixed code, the other five fail.
DEEP = [
    ("content", 50_000),
    ("evidence", 5_000),
    ("evidence", 50_000),
    ("arguments", 5_000),
    ("arguments", 50_000),
]


def answer(**part: str) -> str:
    """A final answer as JSON text; each part is JSON text too, so a test can plant `1e999`."""
    p = {"entity_id": "null", "match_type": '"none"', "evidence": "[]", "reason": '"r"', **part}
    return "{" + ", ".join(f'"{k}": {v}' for k, v in p.items()) + "}"


def nest(depth: int) -> str:
    return "[" * depth + "]" * depth


Hostile = Any  # (rounds, last, first) -> (status, payload) | None


def on_final(text_of: Any) -> Hostile:
    def hostile(rounds: int, last: bool, first: int) -> tuple[int, Any] | None:
        return reply(text_of(first)) if last else None

    return hostile


def on_tool(calls_of: Any) -> Hostile:
    def hostile(rounds: int, last: bool, first: int) -> tuple[int, Any] | None:
        return reply(None, calls_of(first)) if rounds == 0 and not last else None

    return hostile


def run_and_check(s: Scenario) -> list[int]:
    """Run once; the run row is final, the values around the bad one are answered."""
    s.go()
    printed = f"\nexit {s.code}, runs {s.runs()}, output:\n{s.out[-1500:]}"
    check_run_closed(s)
    have = s.suggested()
    assert 0 in have, f"the value before the bad one lost its suggestion{printed}"
    assert 2 in have, f"the value after the bad one was never processed{printed}"
    assert not any(w in s.out for w in WRONG_FIX), (
        f"the Fix is about the input database, not the model reply{printed}"
    )
    return have


def invalid_answer_recorded(s: Scenario) -> None:
    """The bad value has a suggestion that says `invalid_answer` (the way X02's NaN case ends)."""
    row = s.q(
        "SELECT entity_id, match_type, evidence FROM work.suggestion "
        "WHERE tier = 3 AND value_id = %s",
        list(s.world.values)[BAD_JOB],
    )
    printed = f"\nsuggestion of the bad value: {row}\noutput:\n{s.out[-1500:]}"
    assert len(row) == 1, f"the bad value has no suggestion{printed}"
    entity_id, match_type, evidence = row[0]
    assert entity_id is None and match_type == "none", f"the bad answer was taken{printed}"
    assert evidence.get("invalid_answer") is True, f"no invalid_answer mark{printed}"


def rerun_is_not_stuck(s: Scenario) -> None:
    """A rerun against a healthy model ends `done`, answers all three values, and no run row of
    either run is left `running`."""
    s.hostile = lambda rounds, last, first: None
    s.go()
    printed = f"\nexit {s.code}, runs {s.runs()}, output:\n{s.out[-1500:]}"
    assert s.code == 0, f"the rerun failed{printed}"
    runs = s.runs()
    assert len(runs) == 2, f"expected two run rows{printed}"
    assert all(status in ("done", "failed") for status, _ in runs), (
        f"a run row stays 'running' after the reruns ended{printed}"
    )
    assert runs[1][0] == "done", f"the rerun is not done{printed}"
    assert s.suggested() == [0, 1, 2], f"after the rerun a value has no suggestion{printed}"


# ------------------------------------------------------------------------------------------ Y01

SURROGATE: dict[str, Hostile] = {
    "reason": on_final(lambda f: answer(reason='"x\\ud800y"')),
    "evidence_key": on_final(lambda f: answer(evidence='[{"\\udc00": 1}]')),
    "raw_text_of_invalid_answer": on_final(lambda f: f"{LONE} not json"),
    "search_argument": on_tool(
        lambda f: tool_call(
            "search_reference", {"text": f"a{LONE}b", "entity_type": "organization"}
        )
    ),
    "get_entity_argument": on_tool(
        lambda f: tool_call("get_entity", f'{{"entity_id": {f}, "note": "\\ud83d"}}')
    ),
    "tool_name": on_tool(lambda f: tool_call(f"get{LONE}entity", {"entity_id": f})),
}


@pytest.mark.parametrize("name", sorted(SURROGATE))
def test_P2_S06_Y01_a_lone_surrogate_fails_one_value_not_the_run(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, name: str
) -> None:
    with Scenario(refdb, work_db, tmp_path, SURROGATE[name]) as s:
        assert {0, 2} <= set(run_and_check(s))
        if name == "tool_name":  # the run row of F10 stayed 'running' for ever
            rerun_is_not_stuck(s)


# ------------------------------------------------------------------------------------------ Y02

INF_ANSWER: dict[str, Hostile] = {
    "inf_in_evidence": on_final(lambda f: answer(evidence='[{"entity_id": 1, "quote": 1e999}]')),
    "neg_inf_in_evidence": on_final(
        lambda f: answer(evidence='[{"entity_id": 1, "quote": -1e999}]')
    ),
    "inf_in_evidence_list": on_final(lambda f: answer(evidence="[1e999]")),
}
INF_ARGS: dict[str, Hostile] = {
    "inf_in_arguments": on_tool(
        lambda f: tool_call("get_entity", f'{{"entity_id": {f}, "x": 1e999}}')
    ),
    "neg_inf_in_arguments": on_tool(
        lambda f: tool_call("get_entity", f'{{"entity_id": {f}, "x": -1e999}}')
    ),
    "inf_as_entity_id_argument": on_tool(lambda f: tool_call("get_entity", '{"entity_id": 1e999}')),
}


@pytest.mark.parametrize("name", sorted(INF_ANSWER))
def test_P2_S06_Y02_infinity_in_the_answer_is_an_invalid_answer_for_that_value(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, name: str
) -> None:
    with Scenario(refdb, work_db, tmp_path, INF_ANSWER[name]) as s:
        assert {0, 2} <= set(run_and_check(s))
        invalid_answer_recorded(s)


@pytest.mark.parametrize("name", sorted(INF_ARGS))
def test_P2_S06_Y02_infinity_in_tool_arguments_fails_one_value_not_the_run(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, name: str
) -> None:
    with Scenario(refdb, work_db, tmp_path, INF_ARGS[name]) as s:
        assert {0, 2} <= set(run_and_check(s))


# ------------------------------------------------------------------------------------------ Y03


def deep_hostiles(depth: int) -> dict[str, Hostile]:
    return {
        "content": on_final(lambda f: nest(depth)),
        "evidence": on_final(lambda f: answer(evidence=nest(depth))),
        "arguments": on_tool(
            lambda f: tool_call("get_entity", f'{{"entity_id": {f}, "x": {nest(depth)}}}')
        ),
    }


@pytest.mark.parametrize(("where", "depth"), DEEP)
def test_P2_S06_Y03_deeply_nested_json_fails_one_value_and_the_run_row_ends_final(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, where: str, depth: int
) -> None:
    with Scenario(refdb, work_db, tmp_path, deep_hostiles(depth)[where]) as s:
        assert {0, 2} <= set(run_and_check(s))
        rerun_is_not_stuck(s)
