"""HTTP client of the model endpoints (30-phase-2.md P2-S02, D28): embeddings, rerank, chat and
System-One over httpx, synchronously.

One call is one HTTP request. A request that may succeed later (connect error, timeout, HTTP 429
or 5xx) raises `GpuUnavailable`; `gpuqueue` retries per batch and queues what still fails. Any
other failure raises `ModelError`. Messages never carry a URL or a key (02 §3.2).
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from typing import Any

import httpx

from standard.config import Settings
from standard.models import ModelError

ROLES = ("embed", "rerank", "decision", "llm")
SEED = 0  # chat is deterministic: temperature 0 and a fixed seed (the plan, Determinism)


def retryable(status: int) -> bool:
    """HTTP 429 and 5xx, except 501: "not implemented" never gets better (a model that is not a
    decision model)."""
    return status == 429 or (500 <= status < 600 and status != 501)


class GpuUnavailable(ModelError):
    """The endpoint did not answer in a way that a retry may fix."""


def detect_engine(body: dict[str, Any]) -> str | None:
    """`llamacpp` or `vllm` from the `/models` body: llama.cpp entries have `architecture`, vLLM
    entries `max_model_len` (the plan; `owned_by` is also checked). None when neither matches."""
    for entry in body.get("data") or []:
        owner = str(entry.get("owned_by", "")).lower()
        if owner == "vllm" or "max_model_len" in entry:
            return "vllm"
        if owner == "llamacpp" or "architecture" in entry:
            return "llamacpp"
    return None


def response_format(engine: str, schema: dict[str, Any]) -> dict[str, Any]:
    """The structured-output field of the engine: vLLM wraps the schema, llama.cpp does not."""
    if engine == "vllm":
        return {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}
    return {"type": "json_schema", "schema": schema}


def parse_embeddings(body: dict[str, Any], n: int) -> list[list[float]]:
    """`data[].embedding` in input order (sorted by `index`); one vector per input."""
    vectors = [d["embedding"] for d in sorted(body["data"], key=lambda d: d.get("index", 0))]
    if len(vectors) != n:
        raise ModelError(
            f"embed endpoint answered {len(vectors)} vectors for {n} inputs. Fix: check that "
            "STD_EMBED_MODEL is an embedding model and the endpoint is not overloaded"
        )
    return vectors


def parse_rerank(body: dict[str, Any], n: int) -> list[float]:
    """`results[].relevance_score` in document order (by `index`); another shape is an error."""
    try:
        scores = {r["index"]: float(r["relevance_score"]) for r in body["results"]}
        found = [scores[i] for i in range(n)]
        if not all(math.isfinite(x) for x in found):
            raise ValueError("a score is not a finite number")
        return found
    except (KeyError, TypeError, ValueError) as exc:
        raise ModelError(
            "rerank shape differs: ask owner (expected results[].index and relevance_score)"
        ) from exc


def shaped[T](role: str, path: str, expected: str, parse: Callable[[], T]) -> T:
    """`parse()`, or a `ModelError` when the 200 body of `path` lacks what the client reads."""
    try:
        return parse()
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise ModelError(
            f"{role} endpoint answered a body of another shape on {path} (expected {expected}). "
            f"Fix: check that STD_{role.upper()}_URL is a {role} server and that it serves "
            f"STD_{role.upper()}_MODEL"
        ) from exc


class ModelClient:
    """The endpoints of `Settings`, by role: `embed`, `rerank`, `decision` or `llm`."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        key = settings.std_gpu_api_key.get_secret_value()
        self._http = httpx.Client(
            headers={"Authorization": f"Bearer {key}"} if key else {},
            timeout=httpx.Timeout(
                settings.std_gpu_read_timeout_s, connect=settings.std_gpu_connect_timeout_s
            ),
        )
        self._engines: dict[str, str] = {}  # by endpoint URL: detected once
        self._slots: dict[str, threading.Semaphore] = {}  # by endpoint URL: requests in flight
        self._lock = threading.Lock()

    def _endpoint(self, role: str) -> tuple[str, str]:
        url = str(getattr(self.settings, f"std_{role}_url", "")).rstrip("/")
        model = str(getattr(self.settings, f"std_{role}_model", ""))
        if role not in ROLES or not url:
            raise ModelError(
                f"no endpoint for role {role!r}. Fix: set STD_{role.upper()}_URL and "
                f"STD_{role.upper()}_MODEL in .env (roles: {', '.join(ROLES)})"
            )
        return url, model

    def _send(self, role: str, method: str, path: str, body: Any = None) -> httpx.Response:
        url, _ = self._endpoint(role)
        with self._lock:
            slots = self._slots.setdefault(
                url, threading.Semaphore(self.settings.std_gpu_max_concurrency)
            )
        with slots:
            try:
                return self._http.request(method, url + path, json=body)
            except httpx.InvalidURL as exc:
                raise ModelError(
                    f"the {role} endpoint URL is not valid. Fix: set STD_{role.upper()}_URL in "
                    ".env to http://HOST:PORT/v1"
                ) from exc
            except httpx.TransportError as exc:  # connect error, timeout, reset
                raise GpuUnavailable(
                    f"{role} endpoint did not answer ({type(exc).__name__}). Fix: start the "
                    f"{role} model, or check STD_{role.upper()}_URL and the timeouts in .env"
                ) from exc
            except httpx.RequestError as exc:  # not transport: bad gzip, redirect loop
                raise ModelError(
                    f"{role} endpoint answered something unreadable ({type(exc).__name__}). "
                    f"Fix: check STD_{role.upper()}_URL in .env and any proxy in front of the model"
                ) from exc

    def request(self, role: str, method: str, path: str, body: Any = None) -> dict[str, Any]:
        """One request, the JSON object of the answer."""
        response = self._send(role, method, path, body)
        if retryable(response.status_code):
            raise GpuUnavailable(f"{role} endpoint answered HTTP {response.status_code} on {path}")
        if response.status_code != 200:
            raise ModelError(
                f"{role} endpoint answered HTTP {response.status_code} on {path}. "
                f"Fix: check STD_{role.upper()}_MODEL and STD_GPU_API_KEY in .env"
            )
        try:
            result = response.json()
        except (ValueError, RecursionError) as exc:  # RecursionError: body nested too deep
            raise ModelError(
                f"{role} endpoint answered with no usable JSON on {path}. "
                f"Fix: check STD_{role.upper()}_URL in .env"
            ) from exc
        if not isinstance(result, dict):
            raise ModelError(f"{role} endpoint answered with no JSON object on {path}")
        return result

    def health(self, role: str) -> bool:
        """`/health` (llama.cpp, vLLM), else `/models`: 200 is up."""
        try:
            return (
                self._send(role, "GET", "/health").status_code == 200
                or self._send(role, "GET", "/models").status_code == 200
            )
        except GpuUnavailable:
            return False

    def models(self, role: str) -> list[str]:
        """The model IDs of `/models`; the configured model must be among them."""
        _, model = self._endpoint(role)
        body = self.request(role, "GET", "/models")
        ids = shaped(role, "/models", "data[].id", lambda: [str(d["id"]) for d in body["data"]])
        if model not in ids:
            raise ModelError(
                f"endpoint serves {', '.join(ids) or 'no model'}, expected {model}. "
                f"Fix: set STD_{role.upper()}_MODEL in .env to a served model"
            )
        return ids

    def engine(self, role: str) -> str:
        url, _ = self._endpoint(role)
        if url not in self._engines:
            body = self.request(role, "GET", "/models")
            found = shaped(role, "/models", "data[]", lambda: detect_engine(body))
            if found is None:
                raise ModelError(
                    f"the {role} endpoint is neither llama.cpp nor vLLM: stop and ask the owner"
                )
            self._engines[url] = found
        return self._engines[url]

    def embed(self, texts: list[str]) -> list[list[float]]:
        _, model = self._endpoint("embed")
        body = {"model": model, "input": texts, "encoding_format": "float"}
        reply = self.request("embed", "POST", "/embeddings", body)
        return shaped(
            "embed", "/embeddings", "data[].embedding", lambda: parse_embeddings(reply, len(texts))
        )

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        _, model = self._endpoint("rerank")
        body = {"model": model, "query": query, "documents": documents, "top_n": len(documents)}
        return parse_rerank(self.request("rerank", "POST", "/rerank", body), len(documents))

    def chat(
        self,
        messages: list[dict[str, Any]],
        schema: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
    ) -> dict[str, Any]:
        """`choices[0].message`: JSON content for a schema, or `tool_calls`. `tool_choice` is the
        OpenAI field ("none" makes the model answer in text)."""
        _, model = self._endpoint("llm")
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "seed": SEED,
        }
        if schema is not None:
            body["response_format"] = response_format(self.engine("llm"), schema)
        if tools is not None:
            body["tools"] = tools
        if tool_choice is not None:
            body["tool_choice"] = tool_choice
        reply = self.request("llm", "POST", "/chat/completions", body)
        return shaped(
            "llm",
            "/chat/completions",
            "choices[0].message",
            lambda: dict(reply["choices"][0]["message"]),
        )
