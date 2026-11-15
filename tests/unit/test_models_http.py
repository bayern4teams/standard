"""Unit tests of `standard.models.client` and `systemone` over real HTTP (30-phase-2.md P2-S02):
a stdlib server (`model_server.py`) records what the client sends. The expected request bodies,
header and status sets are written from the plan's table, not taken from the code."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from model_server import ModelServer

from standard.config import Settings
from standard.models import ModelError
from standard.models.client import GpuUnavailable, ModelClient
from standard.models.systemone import ask

KEY = "k-test-key"
SCHEMA = {"type": "object"}
VLLM_MODELS = {"data": [{"id": "m", "owned_by": "vllm", "max_model_len": 8}]}


def settings_for(folder: Path, url: str, **keys: Any) -> Settings:
    with contextlib.chdir(folder):  # no .env here: the owner's file is never read
        return Settings(
            std_admin_url="x://x",
            std_ref_url="x://x",
            std_work_url="x://x",
            std_gpu_api_key=KEY,
            std_embed_url=url, std_embed_model="em",
            std_rerank_url=url, std_rerank_model="rm",
            std_decision_url=url, std_decision_model="dm",
            std_llm_url=url, std_llm_model="m",
            **keys,
        )  # fmt: skip


@contextlib.contextmanager
def serving(answer: Any) -> Iterator[ModelServer]:
    server = ModelServer(answer)
    try:
        yield server
    finally:
        server.close()


def always(status: int, payload: Any = None) -> Any:
    return lambda method, path, body: (status, {} if payload is None else payload)


def test_embed_request_is_the_plan_body_with_the_bearer_key(tmp_path: Path) -> None:
    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        return 200, {"data": [{"index": i, "embedding": [1.0]} for i in range(2)]}

    with serving(answer) as server:
        ModelClient(settings_for(tmp_path, server.url)).embed(["a", "b"])

    (request,) = server.requests
    assert (request["method"], request["path"]) == ("POST", "/embeddings")
    assert request["body"] == {"model": "em", "input": ["a", "b"], "encoding_format": "float"}
    assert request["auth"] == f"Bearer {KEY}"


def test_rerank_request_is_the_plan_body(tmp_path: Path) -> None:
    results = {"results": [{"index": 0, "relevance_score": 0.5}]}

    with serving(always(200, results)) as server:
        ModelClient(settings_for(tmp_path, server.url)).rerank("q", ["d"])

    (request,) = server.requests
    assert (request["method"], request["path"]) == ("POST", "/rerank")
    assert request["body"] == {"model": "rm", "query": "q", "documents": ["d"], "top_n": 1}


def test_chat_is_deterministic_and_wraps_the_schema_per_engine(tmp_path: Path) -> None:
    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        if path == "/models":
            return 200, VLLM_MODELS
        return 200, {"choices": [{"message": {"content": "{}"}}]}

    messages = [{"role": "user", "content": "hi"}]
    with serving(answer) as server:
        client = ModelClient(settings_for(tmp_path, server.url))
        client.chat(messages)
        client.chat(messages, schema=SCHEMA)

    plain, _, structured = server.requests  # the middle one is the engine detection
    assert plain["path"] == "/chat/completions"
    assert plain["body"] == {"model": "m", "messages": messages, "temperature": 0, "seed": 0}
    assert structured["body"] == {
        "model": "m",
        "messages": messages,
        "temperature": 0,
        "seed": 0,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": SCHEMA},
        },
    }


def test_systemone_request_is_the_plan_body(tmp_path: Path) -> None:
    questions = [{"id": "q1", "type": "choice", "criteria": {"yes": "y", "no": "n"}}]
    reply = {"answers": {"q1": {"probabilities": {"yes": 0.75, "no": 0.25}}}}

    with serving(always(200, reply)) as server:
        out = ask(ModelClient(settings_for(tmp_path, server.url)), "state", questions)

    (request,) = server.requests
    assert request["path"] == "/systemone"
    assert request["body"] == {"model": "dm", "state": "state", "questions": questions}
    assert out == {"q1": {"yes": 0.75, "no": 0.25}}


def test_timeouts_come_from_the_settings(tmp_path: Path) -> None:
    def slow(method: str, path: str, body: Any) -> tuple[int, Any]:
        time.sleep(1.5)
        return 200, {}

    settings = settings_for(tmp_path, "http://127.0.0.1:9", std_gpu_connect_timeout_s=3.5)
    assert ModelClient(settings)._http.timeout.connect == 3.5
    with serving(slow) as server:
        client = ModelClient(settings_for(tmp_path, server.url, std_gpu_read_timeout_s=0.4))
        started = time.monotonic()
        with pytest.raises(GpuUnavailable):
            client.request("llm", "GET", "/models")
        assert time.monotonic() - started < 1.3  # the 0.4 s read timeout, not the 120 s default


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504, 505, 507, 508, 511, 520, 529, 599])
def test_status_429_and_5xx_except_501_are_retryable(tmp_path: Path, status: int) -> None:
    with serving(always(status)) as server, pytest.raises(GpuUnavailable):
        ModelClient(settings_for(tmp_path, server.url)).request("llm", "GET", "/models")


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422, 501])
def test_other_statuses_are_errors_that_no_retry_fixes(tmp_path: Path, status: int) -> None:
    with serving(always(status)) as server, pytest.raises(ModelError) as excinfo:
        ModelClient(settings_for(tmp_path, server.url)).request("llm", "GET", "/models")

    assert not isinstance(excinfo.value, GpuUnavailable)


@pytest.mark.parametrize(
    ("call", "reply"),
    [
        (lambda c: c.embed(["a", "b", "c"]), {"data": []}),
        (lambda c: c.embed(["a", "b", "c"]), {"data": [{"index": 0, "embedding": [1.0]}]}),
        (lambda c: c.embed(["a"]), {}),
        (lambda c: c.embed(["a"]), {"data": [{"index": 0}]}),
        (lambda c: c.chat([{"role": "user", "content": "x"}]), {}),
        (lambda c: c.chat([{"role": "user", "content": "x"}]), {"choices": []}),
        (lambda c: c.chat([{"role": "user", "content": "x"}]), {"choices": [{}]}),
        (lambda c: c.models("llm"), {"data": [{"name": "no id"}]}),
        (lambda c: c.rerank("q", ["d"]), {"results": [{"index": 0, "relevance_score": "nan"}]}),
        (lambda c: c.rerank("q", ["d"]), {"results": [{"index": 0, "relevance_score": "inf"}]}),
    ],
)
def test_a_malformed_200_body_is_a_model_error_with_a_fix(
    tmp_path: Path, call: Any, reply: dict[str, Any]
) -> None:
    with serving(always(200, reply)) as server, pytest.raises(ModelError) as excinfo:
        call(ModelClient(settings_for(tmp_path, server.url)))

    assert "Fix:" in str(excinfo.value) or "ask owner" in str(excinfo.value)
    assert not isinstance(excinfo.value, GpuUnavailable)


def test_an_unparsable_url_is_a_model_error_that_names_the_setting(tmp_path: Path) -> None:
    client = ModelClient(settings_for(tmp_path, "http://[::1"))

    with pytest.raises(ModelError, match="STD_LLM_URL"):
        client.request("llm", "GET", "/models")
