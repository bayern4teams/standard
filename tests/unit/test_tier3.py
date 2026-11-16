"""Unit tests of the tier-3 loop and answer checks that need no database (30-phase-2.md P2-S06).

The model is a real HTTP server (`model_server.py`) that plays the LLM; the tools used here never
reach stdref (an unknown tool, bad arguments), so `ref` is None. Expected values are written from
the plan: the cap of tool calls, `tool_choice: "none"` for the last call, `invalid_entity`.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

import pytest
from model_server import ModelServer

from standard.config import Settings
from standard.match import tier3
from standard.models.client import ModelClient

ANSWER = {"entity_id": 7, "match_type": "exact", "evidence": [], "reason": "r"}


def test_unknown_tool_and_bad_arguments_give_an_error_not_an_exception() -> None:
    unknown = tier3.call_tool(None, None, "drop_all_tables", {})  # type: ignore[arg-type]
    assert "drop_all_tables" in unknown["error"]
    for name, arguments in [
        ("get_entity", {"entity_id": "7"}),
        ("get_children", {"entity_id": 7, "limit": "all"}),
        ("search_reference", {"text": 1, "entity_type": "organization"}),
        ("get_parents", "not an object"),
    ]:
        assert "error" in tier3.call_tool(None, None, name, arguments)  # type: ignore[arg-type]


def test_answer_outside_the_known_entities_is_none_with_invalid_entity() -> None:
    entity_id, match_type, fields = tier3._answer(json.dumps(ANSWER), {1, 2})
    assert (entity_id, match_type) == (None, "none")
    assert fields["invalid_entity"] is True and fields["answered_entity_id"] == 7
    assert tier3._answer(json.dumps(ANSWER), {7})[:2] == (7, "exact")
    assert tier3._answer(json.dumps({**ANSWER, "entity_id": None}), {7})[:2] == (None, "none")
    assert tier3._answer("not json", {7})[2]["invalid_answer"] is True
    assert tier3._answer(json.dumps({**ANSWER, "match_type": "x"}), {7})[0] is None


@pytest.fixture
def server() -> Any:
    seen: list[dict[str, Any]] = []

    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        if path.endswith("/models"):
            return 200, {"data": [{"id": "m", "max_model_len": 1}]}
        seen.append(body)
        message: dict[str, Any]
        if body.get("tool_choice") == "none":
            message = {"role": "assistant", "content": json.dumps(ANSWER)}
        else:  # always asks for one more tool call
            call = {"id": "c", "type": "function", "function": {"name": "nope", "arguments": "{}"}}
            message = {"role": "assistant", "content": None, "tool_calls": [call, call]}
        return 200, {"choices": [{"message": message}]}

    s = ModelServer(answer)
    s.seen = seen  # type: ignore[attr-defined]
    yield s
    s.close()


def test_the_cap_stops_the_tool_calls_and_the_last_request_forbids_tools(
    server: Any, tmp_path: Path
) -> None:
    with contextlib.chdir(tmp_path):  # no .env here
        settings = Settings(
            std_admin_url="x://x", std_ref_url="x://x", std_work_url="x://x",
            std_llm_url=server.url, std_llm_model="m", std_tier3_max_tool_calls=3,
        )  # fmt: skip
    row = {"value_id": 1, "display_value": "v", "context": {"country": "DE", "none": None}}
    binding = {"table_name": "t", "column_name": "c", "entity_type": "organization"}
    entity_id, match_type, evidence, sha = tier3._decide(
        settings,
        None,
        ModelClient(settings),
        binding,
        row,
        {7: "seven"},  # type: ignore[arg-type]
    )
    assert len(evidence["transcript"]) == 3  # 3 executed; the 4th call of the batch is refused
    assert server.seen[-1]["tool_choice"] == "none"
    assert [b.get("tool_choice") for b in server.seen[:-1]] == [None, None]
    assert (entity_id, match_type) == (7, "exact")  # 7 is in the top k
    assert len(sha) == 64
    first_user = server.seen[0]["messages"][1]["content"]
    assert "Value: v" in first_user and "country: DE" in first_user and "none:" not in first_user
