"""Red-team probes of P2-S02 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P2-S02/redteam/test_rt_p2s02.py -s`. Every probe prints
`RT <id> ...` lines; the verdict is read from those lines. Probes assert nothing about the
verdict, so that every probe runs and prints; they fail only on a probe error.

The "endpoint" of most probes is a stdlib `http.server` started here in a thread (like T08's
slow server): it records what the client sent and answers what the probe says. It is a simulated
endpoint, NOT the owner's GPU server (only the LLM endpoint is live, and the probes never call it).
"""

from __future__ import annotations

import contextlib
import json
import os
import random
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[3] / "tests"), str(HERE.parents[3] / "tests/contract/p2_s02")]

from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db, write_env  # noqa: E402, F401

from standard.config import Settings  # noqa: E402
from standard.models import ModelError  # noqa: E402
from standard.models.client import GpuUnavailable, ModelClient  # noqa: E402
from standard.models.gpuqueue import backoff, send  # noqa: E402
from standard.models.systemone import ask  # noqa: E402

KEY = "KEYSECRETRT0123456789"
URL_TOKEN = "urltokenRT9876543210"


def emit(rt: str, text: str) -> None:
    print(f"RT {rt} {text}", flush=True)


class Srv:
    """A real HTTP server on 127.0.0.1 that records requests and answers `fn(method, path, body)
    -> (status, payload, delay_s)`; payload is JSON-encoded unless it is bytes."""

    def __init__(self, fn: Callable[[str, str, Any], tuple[int, Any, float]]) -> None:
        self.fn, self.requests = fn, []
        self.lock, self.inflight, self.peak = threading.Lock(), 0, 0
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _do(self) -> None:
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = None
                with outer.lock:
                    outer.inflight += 1
                    outer.peak = max(outer.peak, outer.inflight)
                    outer.requests.append(
                        {
                            "method": self.command,
                            "path": self.path,
                            "auth": self.headers.get("Authorization"),
                            "body": body,
                            "t": time.monotonic(),
                        }
                    )
                try:
                    status, payload, delay = outer.fn(self.command, self.path, body)
                    time.sleep(delay)
                    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                    with contextlib.suppress(OSError):
                        self.send_response(status)
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                finally:
                    with outer.lock:
                        outer.inflight -= 1

            do_GET = do_POST = _do

            def log_message(self, *a: object) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def paths(self) -> list[str]:
        return [f"{r['method']} {r['path']}" for r in self.requests]


def settings_for(folder: Path, work_url: str = "x://x", **kw: Any) -> Settings:
    with contextlib.chdir(folder):  # no .env here
        return Settings(
            std_admin_url="x://x", std_ref_url="x://x", std_work_url=work_url, **kw
        )


def good(method: str, path: str, body: Any) -> tuple[int, Any, float]:
    if path == "/models":
        return 200, {"data": [{"id": "m", "owned_by": "vllm", "max_model_len": 8}]}, 0
    if path == "/embeddings":
        n = len(body["input"])
        return 200, {"data": [{"index": i, "embedding": [float(i)]} for i in reversed(range(n))]}, 0
    if path == "/rerank":
        res = [
            {"index": i, "relevance_score": float(len(d))} for i, d in enumerate(body["documents"])
        ]
        return 200, {"results": sorted(res, key=lambda r: -r["relevance_score"])}, 0
    if path == "/chat/completions":
        return 200, {"choices": [{"message": {"role": "assistant", "content": "{}"}}]}, 0
    if path == "/systemone":
        return 200, {"answers": {"q1": {"probabilities": {"yes": 0.7, "no": 0.3}}}}, 0
    return 200, {}, 0


# ------------------------------------------------------------------ A: request and response shapes


def test_a_shapes(tmp_path: Path) -> None:
    srv = Srv(good)
    try:
        s = settings_for(
            tmp_path,
            std_gpu_api_key=KEY,
            std_gpu_connect_timeout_s=3,
            std_gpu_read_timeout_s=7,
            std_embed_url=srv.url, std_embed_model="em",
            std_rerank_url=srv.url, std_rerank_model="rm",
            std_decision_url=srv.url + "/", std_decision_model="dm",
            std_llm_url=srv.url, std_llm_model="m",
        )  # fmt: skip
        c = ModelClient(s)
        out = c.embed(["a", "bb", "ccc"])
        r = srv.requests[-1]
        emit("A1", f"embed out={out} (expect [[0.0],[1.0],[2.0]]) path={r['path']} body={r['body']}")
        emit("A1", f"auth={r['auth']!r} (expect 'Bearer <key>': {r['auth'] == 'Bearer ' + KEY})")
        scores = c.rerank("q", ["a", "bbb", "cc"])
        r = srv.requests[-1]
        emit("A2", f"rerank scores={scores} (doc order, expect [1.0,3.0,2.0]) body={r['body']}")
        c.chat([{"role": "user", "content": "hi"}])
        r = srv.requests[-1]
        emit("A3", f"chat no schema path={r['path']} body={r['body']}")
        schema = {"type": "object"}
        c.chat([{"role": "user", "content": "hi"}], schema=schema)
        c.chat([{"role": "user", "content": "hi"}], schema=schema, tools=[{"type": "function"}])
        r = srv.requests[-1]
        emit("A3", f"chat schema+tools (vllm) body={r['body']}")
        n_models = srv.paths().count("GET /models")
        emit("A3", f"engine detected once: GET /models count={n_models} (expect 1)")
        a = ask(c, "state", [{"id": "q1", "type": "choice", "criteria": {"yes": "y", "no": "n"}}])
        r = srv.requests[-1]
        emit("A4", f"systemone out={a} path={r['path']} body={r['body']}")
        emit("A4", f"decision url with trailing slash -> path {r['path']!r}")
        to = c._http.timeout
        emit("A5", f"timeouts connect={to.connect} read={to.read} write={to.write} pool={to.pool}")
        try:
            ModelClient(
                settings_for(tmp_path, std_llm_url=srv.url, std_llm_model="other")
            ).models("llm")
        except Exception as e:
            emit("A6", f"models mismatch -> {type(e).__name__}: {e}")
        # llama.cpp engine form
        srv2 = Srv(
            lambda m, p, b: (200, {"data": [{"id": "m", "architecture": {"x": 1}}]}, 0)
            if p == "/models"
            else good(m, p, b)
        )
        c2 = ModelClient(settings_for(tmp_path, std_llm_url=srv2.url, std_llm_model="m"))
        c2.chat([{"role": "user", "content": "hi"}], schema=schema)
        emit("A7", f"llamacpp response_format={srv2.requests[-1]['body'].get('response_format')}")
        srv2.close()
        # health
        for label, fn in {
            "health200": lambda m, p, b: (200, {}, 0),
            "health404_models200": lambda m, p, b: (404 if p == "/health" else 200, {}, 0),
            "both500": lambda m, p, b: (500, {}, 0),
            "health503_models200": lambda m, p, b: (503 if p == "/health" else 200, {}, 0),
        }.items():
            sv = Srv(fn)
            hc = ModelClient(settings_for(tmp_path, std_llm_url=sv.url, std_llm_model="m"))
            emit("A8", f"{label}: health={hc.health('llm')} requests={sv.paths()}")
            sv.close()
        hc = ModelClient(settings_for(tmp_path, std_llm_url="http://127.0.0.1:9", std_llm_model="m"))
        emit("A8", f"closed port: health={hc.health('llm')}")
        # no key: header absent?
        sv = Srv(good)
        nk = ModelClient(settings_for(tmp_path, std_llm_url=sv.url, std_llm_model="m"))
        nk.models("llm")
        emit("A9", f"no key configured -> auth header {sv.requests[-1]['auth']!r}")
        sv.close()
        # unknown role / empty url
        for role in ("nope", "rerank"):
            try:
                ModelClient(settings_for(tmp_path)).models(role)
            except Exception as e:
                emit("A10", f"role={role!r}: {type(e).__name__}: {e}")
    finally:
        srv.close()


# ------------------------------------------------------------------ B: error classification


def test_b_classification(tmp_path: Path) -> None:
    for status in (400, 401, 403, 404, 408, 422, 429, 500, 501, 502, 503, 504, 505, 507, 508,
                   511, 520, 522, 524, 529):  # fmt: skip
        sv = Srv(lambda m, p, b, st=status: (st, {"error": "x"}, 0))
        c = ModelClient(settings_for(tmp_path, std_llm_url=sv.url, std_llm_model="m"))
        try:
            c.request("llm", "GET", "/models")
            kind = "OK"
        except GpuUnavailable:
            kind = "RETRY(GpuUnavailable)"
        except ModelError:
            kind = "NO-RETRY(ModelError)"
        emit("B1", f"HTTP {status}: {kind}")
        sv.close()
    for label, payload in {"not-json": b"<html>", "list": b"[]", "empty-obj": b"{}"}.items():
        sv = Srv(lambda m, p, b, pl=payload: (200, pl, 0))
        c = ModelClient(settings_for(tmp_path, std_llm_url=sv.url, std_llm_model="m"))
        try:
            c.request("llm", "GET", "/models")
            emit("B2", f"200 {label}: accepted")
        except Exception as e:
            emit("B2", f"200 {label}: {type(e).__name__}: {e}")
        sv.close()
    # raw (non-ModelError) failures on odd 200 bodies
    cases = {
        "chat {}": lambda c: c.chat([{"role": "user", "content": "x"}]),
        "chat choices=[]": lambda c: c.chat([{"role": "user", "content": "x"}]),
        "embed {}": lambda c: c.embed(["a"]),
        "embed data=[]": lambda c: c.embed(["a", "b", "c"]),
        "embed 1 of 3": lambda c: c.embed(["a", "b", "c"]),
        "embed missing index": lambda c: c.embed(["a", "b"]),
        "models data[]no id": lambda c: c.models("llm"),
        "rerank 2 of 3": lambda c: c.rerank("q", ["a", "b", "c"]),
        "rerank dup index": lambda c: c.rerank("q", ["a", "b"]),
        "rerank nan": lambda c: c.rerank("q", ["a"]),
    }
    bodies = {
        "chat {}": {},
        "chat choices=[]": {"choices": []},
        "embed {}": {},
        "embed data=[]": {"data": []},
        "embed 1 of 3": {"data": [{"index": 0, "embedding": [1.0]}]},
        "embed missing index": {"data": [{"embedding": [2.0]}, {"embedding": [1.0]}]},
        "models data[]no id": {"data": [{"object": "model"}]},
        "rerank 2 of 3": {"results": [{"index": 0, "relevance_score": 1}, {"index": 1, "relevance_score": 2}]},
        "rerank dup index": {"results": [{"index": 0, "relevance_score": 1}, {"index": 0, "relevance_score": 2}]},
        "rerank nan": {"results": [{"index": 0, "relevance_score": "nan"}]},
    }  # fmt: skip
    for label, call in cases.items():
        sv = Srv(lambda m, p, b, body=bodies[label]: (200, body, 0))
        c = ModelClient(
            settings_for(
                tmp_path, std_llm_url=sv.url, std_llm_model="m",
                std_embed_url=sv.url, std_embed_model="m", std_rerank_url=sv.url, std_rerank_model="m",
            )
        )  # fmt: skip
        try:
            out = call(c)
            emit("B3", f"{label}: returned {out!r}")
        except Exception as e:
            emit("B3", f"{label}: raised {type(e).__name__}: {e!s:.80}")
        sv.close()


# ------------------------------------------------------------------ C: backoff


def test_c_backoff() -> None:
    bad = 0
    for n in range(1, 13):
        for seed in range(2000):
            d = backoff(n, random.Random(seed))
            lo, hi = 2 ** (n - 1) * 0.5, min(60, 2 ** (n - 1) * 1.5)
            if not (min(lo, 60) <= d <= hi):
                bad += 1
    emit("C1", f"backoff n=1..12 x 2000 seeds: {bad} outside [min(60,base*2^(n-1)*0.5), min(60,..*1.5)]")
    for n in (0, -1, 1024, 1100, 5000):
        try:
            emit("C2", f"backoff({n}) = {backoff(n, random.Random(1))}")
        except Exception as e:
            emit("C2", f"backoff({n}) raised {type(e).__name__}: {e}")


# ------------------------------------------------------------------ D: DB, send, retries, queue


def plant(wdb: WorkDb, n: int = 3, status: str = "confirmed", names: list[str] | None = None) -> tuple[int, list[int]]:
    tag = uuid.uuid4().hex[:8]
    with psycopg.connect(wdb.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('rt', 'system', 'suggestion.record', 'run', 'rt') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) "
            "RETURNING db_id",
            [f"rt{tag}", f"RT{tag.upper()}"],
        ).fetchone()
        assert ev and db
        b = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, status, event_id) "
            "VALUES (%s, 'public', 't', 'c', 'text', 'skill', %s, %s) RETURNING binding_id",
            [db[0], status, ev[0]],
        ).fetchone()
        assert b
        ids = []
        for i in range(n):
            v = names[i] if names else f"v{i}"
            row = conn.execute(
                "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                "display_value, occurrences) VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
                [b[0], v, v],
            ).fetchone()
            assert row
            ids.append(int(row[0]))
    return int(b[0]), ids


def q(wdb: WorkDb, sql: str, args: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(wdb.admin_url(), autocommit=True) as c:
        return c.execute(sql, args).fetchall()


def n_events(wdb: WorkDb, action: str, binding: int) -> int:
    return q(wdb, "SELECT count(*) FROM work.decision_event WHERE action=%s AND subject_id=%s",
             [action, str(binding)])[0][0]  # fmt: skip


def test_d1_unconfirmed_binding(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    sv = Srv(good)
    try:
        for status in ("suggested", "rejected"):
            b, ids = plant(work_db, 2, status)
            s = settings_for(
                tmp_path, work_db.app_url(), std_llm_url=sv.url, std_llm_model="m",
                std_embed_url=sv.url, std_embed_model="m", std_gpu_max_retries=0,
            )  # fmt: skip
            before = len(sv.requests)
            try:
                out = send(s, "llm", b)
                emit("D1", f"status={status}: send returned {out!r}; endpoint got {len(sv.requests) - before} request(s): "
                     f"{sv.requests[before:][:1] and sv.requests[before]['body']}")  # fmt: skip
            except Exception as e:
                emit("D1", f"status={status}: refused {type(e).__name__}: {e!s:.100}")
        b, ids = plant(work_db, 2, "suggested")
        s = settings_for(tmp_path, work_db.app_url(), std_llm_url="http://127.0.0.1:9", std_llm_model="m",
                         std_gpu_max_retries=0, std_gpu_connect_timeout_s=1)  # fmt: skip
        try:
            out = send(s, "llm", b)
            emit("D1", f"unconfirmed + closed port: {out!r}; queue rows={q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id = ANY(%s)', [ids])}")  # fmt: skip
        except Exception as e:
            emit("D1", f"unconfirmed + closed port refused: {e}")
    finally:
        sv.close()


def run_case(
    work_db: WorkDb, tmp_path: Path, fn: Callable[[str, str, Any], tuple[int, Any, float]],
    role: str = "llm", retries: int = 2, n: int = 3,
) -> tuple[Srv, int, Any, list[tuple[Any, ...]]]:  # fmt: skip
    sv = Srv(fn)
    b, ids = plant(work_db, n)
    s = settings_for(
        tmp_path, work_db.app_url(), std_llm_url=sv.url, std_llm_model="m", std_embed_url=sv.url,
        std_embed_model="m", std_gpu_max_retries=retries, std_gpu_connect_timeout_s=1,
        std_gpu_read_timeout_s=2,
    )  # fmt: skip
    try:
        out: Any = send(s, role, b)
    except Exception as e:
        out = f"RAISED {type(e).__name__}: {e!s:.120}"
    sv.close()
    return sv, b, out, ids  # type: ignore[return-value]


def test_d2_retry_sequences(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    for status in (503, 429, 500, 400, 401, 501, 507, 529):
        t0 = time.monotonic()
        sv, b, out, ids = run_case(work_db, tmp_path, lambda m, p, bd, st=status: (st, {"e": 1}, 0))
        dt = time.monotonic() - t0
        gaps = [round(b2["t"] - a["t"], 2) for a, b2 in zip(sv.requests, sv.requests[1:])]
        emit(
            "D2",
            f"HTTP {status}: requests={len(sv.requests)} gaps={gaps} retry_ev={n_events(work_db, 'gpu.retry', b)} "
            f"queue_ev={n_events(work_db, 'gpu.queue', b)} queue_rows={q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])[0][0]} "
            f"took={dt:.1f}s out={str(out)[:110]!r}",
        )  # fmt: skip
    # first 503 then 200: recovers
    state = {"n": 0}

    def flaky(m: str, p: str, bd: Any) -> tuple[int, Any, float]:
        state["n"] += 1
        return (503, {}, 0) if state["n"] == 1 else good(m, p, bd)

    sv, b, out, ids = run_case(work_db, tmp_path, flaky, role="embed")
    emit("D2", f"503 then 200 (embed): out={out!r} retry_ev={n_events(work_db, 'gpu.retry', b)} queue_ev={n_events(work_db, 'gpu.queue', b)} requests={sv.paths()}")  # fmt: skip
    # 503 twice then 400: retried events kept, no queue
    seq = iter([503, 503, 400])
    sv, b, out, ids = run_case(work_db, tmp_path, lambda m, p, bd: (next(seq), {}, 0))
    emit("D2", f"503,503,400: out={out!r} retry_ev={n_events(work_db, 'gpu.retry', b)} queue_ev={n_events(work_db, 'gpu.queue', b)} queue_rows={q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])[0][0]}")  # fmt: skip
    # events payload and reason
    rows = q(work_db, "SELECT action, reason, payload::text FROM work.decision_event WHERE action IN ('gpu.retry','gpu.queue') ORDER BY event_id DESC LIMIT 4")  # fmt: skip
    for r in rows:
        emit("D2", f"event {r}")


def test_d3_errors_not_modelerror(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    for label, body in {"chat 200 {}": {}, "chat 200 choices=[]": {"choices": []}}.items():
        sv, b, out, ids = run_case(work_db, tmp_path, lambda m, p, bd, bo=body: (200, bo, 0), role="llm")
        emit("D3", f"{label}: {out!r}")
    sv, b, out, ids = run_case(work_db, tmp_path, lambda m, p, bd: (200, {"data": []}, 0), role="embed")
    emit("D3", f"embed returns 0 vectors for 3 values: send says {out!r}; queue_rows={q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])[0][0]}")  # fmt: skip
    sv, b, out, ids = run_case(work_db, tmp_path, lambda m, p, bd: (200, {"data": [{"index": 0, "embedding": [1.0]}]}, 0), role="embed")
    emit("D3", f"embed returns 1 vector for 3 values: send says {out!r}")  # fmt: skip


def test_d4_cli_secrets_and_traceback(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    from p2_s02_world import set_env

    b, ids = plant(work_db, 3)
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    srv = Srv(lambda m, p, bd: (503, {"echo": KEY, "url": URL_TOKEN}, 0))
    texts: list[str] = []
    cases = {
        "closed port": f"http://127.0.0.1:9/{URL_TOKEN}",
        "503 echo body": f"{srv.url}/{URL_TOKEN}",
        "bad ipv6": f"http://[::1/{URL_TOKEN}",
        "bad port": f"http://127.0.0.1:99999/{URL_TOKEN}",
        "ftp scheme": f"ftp://127.0.0.1/{URL_TOKEN}",
        "no scheme": f"127.0.0.1:9/{URL_TOKEN}",
        "userinfo": f"http://user:pw{URL_TOKEN}@127.0.0.1:9/",
    }
    for label, url in cases.items():
        set_env(env, STD_LLM_URL=url, STD_LLM_MODEL="m", STD_GPU_API_KEY=KEY, STD_GPU_MAX_RETRIES="1",
                STD_GPU_CONNECT_TIMEOUT_S="1", STD_GPU_READ_TIMEOUT_S="2")  # fmt: skip
        done = run_std(["model", "send", "--role", "llm", "--binding", str(b)], env)
        out = done.stdout + done.stderr
        leak = [t for t in (KEY, URL_TOKEN) if t in out]
        emit("D4", f"{label}: exit={done.returncode} traceback={'Traceback' in out} leak_in_output={leak} out={out.strip()[-160:]!r}")  # fmt: skip
        texts.append(out)
    srv.close()
    dump = q(work_db, "SELECT coalesce(string_agg(to_json(e)::text, ' '), '') FROM work.decision_event e")[0][0]
    dump += q(work_db, "SELECT coalesce(string_agg(to_json(w)::text, ' '), '') FROM work.work_queue w")[0][0]  # fmt: skip
    emit("D4", f"DB scan of decision_event + work_queue ({len(dump)} chars): key={KEY in dump} url_token={URL_TOKEN in dump}")  # fmt: skip
    emit("D4", f"all CLI output: key={any(KEY in t for t in texts)} url_token={any(URL_TOKEN in t for t in texts)}")  # fmt: skip
    # second run of the same failing batch: duplicates?
    set_env(env, STD_LLM_URL="http://127.0.0.1:9", STD_GPU_MAX_RETRIES="0")
    for _ in range(2):
        run_std(["model", "send", "--role", "llm", "--binding", str(b)], env)
    emit("D5", f"after 2 more failing runs: queue rows for the binding={q(work_db, 'SELECT count(*), max(attempts), count(DISTINCT value_id) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])}")  # fmt: skip
    # a binding that does not exist and a value from another binding
    done = run_std(["model", "send", "--role", "llm", "--binding", "999999"], env)
    emit("D5", f"unknown binding: exit={done.returncode} {(done.stdout + done.stderr).strip()[-120:]!r}")


def test_d6_concurrent_and_midflight(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    b, ids = plant(work_db, 50)
    s = settings_for(tmp_path, work_db.app_url(), std_llm_url="http://127.0.0.1:9", std_llm_model="m",
                     std_gpu_max_retries=0, std_gpu_connect_timeout_s=1)  # fmt: skip
    errs: list[str] = []

    def go() -> None:
        try:
            send(s, "llm", b)
        except Exception as e:
            errs.append(f"{type(e).__name__}: {e}")

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    emit("D6", f"6 concurrent sends: errors={errs} queue rows={q(work_db, 'SELECT count(*), count(DISTINCT value_id), max(attempts) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])} queue_events={n_events(work_db, 'gpu.queue', b)}")  # fmt: skip
    # connection state while the first HTTP call is in flight
    sv = Srv(lambda m, p, bd: (200, {"choices": [{"message": {"content": "x"}}]}, 3.0))
    b2, _ = plant(work_db, 3)
    s2 = settings_for(tmp_path, work_db.app_url(), std_llm_url=sv.url, std_llm_model="m", std_gpu_read_timeout_s=10)
    th = threading.Thread(target=lambda: send(s2, "llm", b2))
    th.start()
    time.sleep(1.5)
    states = q(work_db, "SELECT usename, state, now()-xact_start > interval '1 second' FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND usename NOT IN ('std_admin','postgres')")  # fmt: skip
    th.join(15)
    sv.close()
    emit("D7", f"std_app sessions while the HTTP call is in flight: {states}")


def test_d8_concurrency(tmp_path: Path) -> None:
    sv = Srv(lambda m, p, b: (200, {"data": [{"index": 0, "embedding": [1.0]}]}, 0.4))
    s = settings_for(tmp_path, std_embed_url=sv.url, std_embed_model="m", std_gpu_max_concurrency=2)
    c = ModelClient(s)
    ts = [threading.Thread(target=lambda: c.embed(["a"])) for _ in range(8)]
    t0 = time.monotonic()
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    emit("D8", f"8 threads, max_concurrency=2: server peak in flight={sv.peak} took={time.monotonic() - t0:.1f}s")
    sv.close()
    # max_concurrency=0
    s0 = settings_for(tmp_path, std_embed_url="http://127.0.0.1:9", std_embed_model="m", std_gpu_max_concurrency=0)
    res: list[str] = []

    def hang() -> None:
        try:
            ModelClient(s0).embed(["a"])
        except Exception as e:
            res.append(type(e).__name__)

    t = threading.Thread(target=hang, daemon=True)
    t.start()
    t.join(4)
    emit("D8", f"max_concurrency=0: finished within 4 s? {not t.is_alive()} result={res}")
    s_neg = settings_for(tmp_path, std_embed_url="http://127.0.0.1:9", std_embed_model="m", std_gpu_max_concurrency=-1)
    try:
        ModelClient(s_neg).embed(["a"])
    except Exception as e:
        emit("D8", f"max_concurrency=-1: {type(e).__name__}: {e}")


def test_d9_big_batch_and_hostile_values(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    sv = Srv(good)
    n = 20000
    b, ids = plant(work_db, n)
    s = settings_for(tmp_path, work_db.app_url(), std_embed_url=sv.url, std_embed_model="m", std_gpu_read_timeout_s=30)
    t0 = time.monotonic()
    out = send(s, "embed", b)
    emit("D9", f"{n} values: {out!r} requests={sv.paths()} first body input length={len(sv.requests[0]['body']['input'])} took={time.monotonic() - t0:.1f}s")  # fmt: skip
    sv.close()
    hostile = ["x'; DROP TABLE work.work_queue; --", "a\nb", "日本語\U0001f600", '"quoted"', "$$", "\\u0000", " lead", "z" * 5000]
    sv = Srv(good)
    b, ids = plant(work_db, len(hostile), names=hostile)
    s = settings_for(tmp_path, work_db.app_url(), std_embed_url=sv.url, std_embed_model="m")
    send(s, "embed", b)
    got = sv.requests[0]["body"]["input"]
    emit("D9", f"hostile values round-trip byte-exact to the endpoint: {got == hostile} (order by value_id)")
    sv.close()
    s = settings_for(tmp_path, work_db.app_url(), std_llm_url="http://127.0.0.1:9", std_llm_model="m", std_gpu_max_retries=0, std_gpu_connect_timeout_s=1)  # fmt: skip
    b, ids = plant(work_db, len(hostile), names=hostile)
    out = send(s, "llm", b)
    emit("D9", f"hostile values queued: {out[:40]!r} queue_rows={q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])[0][0]} work_queue table still there")  # fmt: skip


def test_d10_backoff_wait_in_send(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    s = settings_for(tmp_path, work_db.app_url(), std_llm_url="http://127.0.0.1:9", std_llm_model="m",
                     std_gpu_max_retries=2, std_gpu_connect_timeout_s=1)  # fmt: skip
    b, ids = plant(work_db, 3)
    t0 = time.monotonic()
    send(s, "llm", b)
    dt = time.monotonic() - t0
    emit("D10", f"closed port, max_retries=2: took {dt:.2f}s (expect between 1.5 and 4.5 s: waits 0.5-1.5 then 1-3)")
    rows = q(work_db, "SELECT payload::text, reason FROM work.decision_event WHERE action='gpu.retry' AND subject_id=%s ORDER BY event_id", [str(b)])  # fmt: skip
    emit("D10", f"gpu.retry events: {rows}")
    emit("D10", f"queue attempts={q(work_db, 'SELECT attempts, phase, reason, next_try_at <= now() FROM work.work_queue WHERE value_id=%s', [ids[0]])}")  # fmt: skip
