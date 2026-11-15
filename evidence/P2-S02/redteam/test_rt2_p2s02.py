"""Red-team probes of P2-S02, round 2 (re-check of the fixes of commit 1c9e22a). Not a contract
test. Run by path on the server: `pytest -q -p no:randomly -n 0 evidence/P2-S02/redteam/test_rt2_p2s02.py -s`.
Every probe prints `RT2 <id> ...` lines; the verdict is read from those lines. Helpers (`Srv`,
`plant`, ...) come from the round 1 probe file. The "endpoint" is a stdlib `http.server` started here:
a simulated endpoint, not the owner's GPU server.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psycopg
import pytest

import test_rt_p2s02  # noqa: F401  (sets sys.path for `support` and the p2_s02 helpers)
from p2_s02_world import set_env  # noqa: E402
from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db, write_env  # noqa: E402, F401
from test_rt_p2s02 import KEY, URL_TOKEN, Srv, good, n_events, plant, q, settings_for  # noqa: E402

from standard.config import Settings  # noqa: E402
from standard.models import ModelError  # noqa: E402
from standard.models.client import GpuUnavailable, ModelClient  # noqa: E402
from standard.models.gpuqueue import send  # noqa: E402
from standard.models.systemone import ask  # noqa: E402

KEYENV = {"STD_GPU_API_KEY": KEY}  # the fake probe key of round 1, never a real key
REPO = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def emit(rt: str, text: str) -> None:
    print(f"RT2 {rt} {text}", flush=True)


def outcome(fn: Any) -> str:
    try:
        return f"OK {fn()!r}"[:150]
    except GpuUnavailable as e:
        return f"GpuUnavailable({str(e)[:80]})"
    except ModelError as e:
        return f"ModelError({str(e)[:110]})"
    except BaseException as e:  # a raw exception is the finding
        return f"RAW {type(e).__name__}: {str(e)[:80]}"


def reads(wdb: WorkDb) -> int:
    """Index and sequential scans of work.observed_value, flushed (a counter of reads)."""
    with psycopg.connect(wdb.admin_url(), autocommit=True) as c:
        time.sleep(1.1)  # the stats collector flushes about once a second
        r = c.execute(
            "SELECT coalesce(seq_scan,0)+coalesce(idx_scan,0) FROM pg_stat_user_tables "
            "WHERE schemaname='work' AND relname='observed_value'"
        ).fetchone()
    return int(r[0]) if r else -1


# ------------------------------------------------------------------ R1: unconfirmed bindings


def test_r1_unconfirmed(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    emit("R1", "constraint: " + str(q(work_db, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='work.source_binding'::regclass AND contype='c'")))  # fmt: skip
    for role in ("llm", "embed"):
        for status in ("suggested", "rejected"):
            sv = Srv(good)
            b, ids = plant(work_db, 2, status)
            before = reads(work_db)
            res = {}
            for label, url in (("live", sv.url), ("down", "http://127.0.0.1:9")):
                s = settings_for(
                    tmp_path, work_db.app_url(), std_llm_url=url, std_llm_model="m",
                    std_embed_url=url, std_embed_model="m", std_gpu_max_retries=1,
                    std_gpu_connect_timeout_s=1,
                )  # fmt: skip
                res[label] = outcome(lambda: send(s, role, b))
            after = reads(work_db)
            emit("R1", f"role={role} status={status}: {res} | endpoint requests={len(sv.requests)} "
                 f"queue_rows={q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])[0][0]} "
                 f"gpu_events={n_events(work_db, 'gpu.retry', b) + n_events(work_db, 'gpu.queue', b)} "
                 f"observed_value scans before={before} after={after}")  # fmt: skip
            sv.close()
    # positive control for the scan counter: a confirmed binding reads the values
    sv = Srv(good)
    b, ids = plant(work_db, 2, "confirmed")
    s = settings_for(tmp_path, work_db.app_url(), std_llm_url=sv.url, std_llm_model="m")
    before = reads(work_db)
    out = outcome(lambda: send(s, "llm", b))
    emit("R1", f"control confirmed: {out} requests={len(sv.requests)} scans {before}->{reads(work_db)}")
    sv.close()
    # unknown binding, bad role with an unconfirmed binding
    b2, _ = plant(work_db, 1, "suggested")
    s = settings_for(tmp_path, work_db.app_url(), std_llm_url="http://127.0.0.1:9", std_llm_model="m")
    emit("R1", f"unknown 999999: {outcome(lambda: send(s, 'llm', 999999))}")
    emit("R1", f"negative -1: {outcome(lambda: send(s, 'llm', -1))}")
    emit("R1", f"rerank + unconfirmed: {outcome(lambda: send(s, 'rerank', b2))}")
    # CLI
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    sv = Srv(good)
    set_env(env, STD_LLM_URL=sv.url, STD_LLM_MODEL="m", STD_EMBED_URL=sv.url, STD_EMBED_MODEL="m",
            **KEYENV)  # fmt: skip
    for role in ("llm", "embed"):
        for bid in (str(b2), "999999", "-1", "1e3", "abc"):
            d = run_std(["model", "send", "--role", role, "--binding", bid], env)
            out = d.stdout + d.stderr
            emit("R1", f"CLI role={role} binding={bid}: exit={d.returncode} traceback={'Traceback' in out} out={out.strip()[-130:]!r}")  # fmt: skip
    emit("R1", f"after the CLI runs: endpoint requests={len(sv.requests)} paths={sv.paths()}")
    sv.close()
    # a flip during the request (LIMIT: a check at the start cannot see a later owner action)
    sv = Srv(lambda m, p, bd: (200, {"choices": [{"message": {"content": "x"}}]}, 1.0))
    b3, _ = plant(work_db, 2, "confirmed")
    s = settings_for(tmp_path, work_db.app_url(), std_llm_url=sv.url, std_llm_model="m")

    def flip() -> None:
        time.sleep(0.4)
        try:
            q(work_db, "UPDATE work.source_binding SET status='rejected' WHERE binding_id=%s", [b3])
        except Exception as e:
            emit("R1", f"flip failed: {type(e).__name__} {str(e)[:100]}")

    t = threading.Thread(target=flip)
    t.start()
    out = outcome(lambda: send(s, "llm", b3))
    t.join()
    emit("R1", f"status flipped to rejected 0.4 s into the request: {out} requests={len(sv.requests)}")
    sv.close()


# ------------------------------------------------------------------ R2: which statuses retry


def test_r2_statuses(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    codes = [206, 300, 301, 302, 307, 308, *range(400, 600)]
    retry: list[int] = []
    err: list[int] = []
    other: list[str] = []
    for code in codes:
        sv = Srv(lambda m, p, b, c=code: (c, {}, 0))
        s = settings_for(tmp_path, std_llm_url=sv.url, std_llm_model="m")
        r = outcome(lambda: ModelClient(s).request("llm", "GET", "/models"))
        sv.close()
        if r.startswith("GpuUnavailable"):
            retry.append(code)
        elif r.startswith("ModelError"):
            err.append(code)
        else:
            other.append(f"{code}:{r[:60]}")
    expect = [429, *[c for c in range(500, 600) if c != 501]]  # the plan: 429 and 5xx; 501 per T06
    emit("R2", f"retry set == plan set (429, 5xx except 501): {retry == expect}; retried={len(retry)} not-retried-but-expected={sorted(set(expect) - set(retry))} retried-but-unexpected={sorted(set(retry) - set(expect))}")  # fmt: skip
    emit("R2", f"ModelError (no retry) count={len(err)} includes 501={501 in err} includes 408={408 in err}; other outcomes={other}")  # fmt: skip
    # through send: events and queue per status (1 retry allowed)
    for code in (429, 500, 501, 507, 529, 599, 400, 404, 408):
        sv = Srv(lambda m, p, bd, c=code: (c, {}, 0))
        b, ids = plant(work_db, 2)
        s = settings_for(
            tmp_path, work_db.app_url(), std_llm_url=sv.url, std_llm_model="m",
            std_gpu_max_retries=1, std_gpu_connect_timeout_s=1,
        )  # fmt: skip
        t0 = time.monotonic()
        out = outcome(lambda: send(s, "llm", b))
        emit("R2", f"send HTTP {code}: requests={len(sv.requests)} gpu.retry={n_events(work_db, 'gpu.retry', b)} gpu.queue={n_events(work_db, 'gpu.queue', b)} queue_rows={q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])[0][0]} took={time.monotonic() - t0:.1f}s out={out[:70]!r}")  # fmt: skip
        sv.close()
    # a 503 then 200 sequence and 429 with a Retry-After-like body
    calls = {"n": 0}

    def seq(m: str, p: str, bd: Any) -> tuple[int, Any, float]:
        calls["n"] += 1
        return (529, {}, 0) if calls["n"] == 1 else (200, {"choices": [{"message": {"content": "x"}}]}, 0)

    sv = Srv(seq)
    b, ids = plant(work_db, 2)
    s = settings_for(tmp_path, work_db.app_url(), std_llm_url=sv.url, std_llm_model="m", std_gpu_max_retries=2)
    emit("R2", f"529 then 200: {outcome(lambda: send(s, 'llm', b))} requests={len(sv.requests)} gpu.retry={n_events(work_db, 'gpu.retry', b)} queue_rows={q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])[0][0]}")  # fmt: skip
    sv.close()


# ------------------------------------------------------------------ R3: odd answers


def call_with(payload: Any, path_ok: str, fn: Any, tmp_path: Path) -> str:
    raw = payload if isinstance(payload, bytes) else None

    def answer(m: str, p: str, bd: Any) -> tuple[int, Any, float]:
        if p == "/models":
            return 200, {"data": [{"id": "m", "owned_by": "vllm", "max_model_len": 8}]}, 0
        return 200, (raw if raw is not None else payload), 0

    sv = Srv(answer)
    s = settings_for(
        tmp_path, std_embed_url=sv.url, std_embed_model="m", std_rerank_url=sv.url,
        std_rerank_model="m", std_decision_url=sv.url, std_decision_model="m",
        std_llm_url=sv.url, std_llm_model="m",
    )  # fmt: skip
    try:
        return outcome(lambda: fn(ModelClient(s)))
    finally:
        sv.close()


def emb(i: int, v: Any = None, **kw: Any) -> dict[str, Any]:
    return {"index": i, "embedding": [float(i)] if v is None else v, **kw}


def test_r3_embed(tmp_path: Path) -> None:
    three = ["a", "b", "c"]
    cases: dict[str, Any] = {
        "ok": {"data": [emb(0), emb(1), emb(2)]},
        "0 vectors": {"data": []},
        "1 of 3": {"data": [emb(0)]},
        "2 of 3": {"data": [emb(0), emb(1)]},
        "4 for 3": {"data": [emb(0), emb(1), emb(2), emb(3)]},
        "no embedding key": {"data": [{"index": 0}, {"index": 1}, {"index": 2}]},
        "embedding is a string": {"data": [emb(0, "abc"), emb(1, "abc"), emb(2, "abc")]},
        "embedding null": {"data": [emb(0, []), emb(1, []), emb(2, [])]},
        "indexes 5,6,7": {"data": [emb(5), emb(6), emb(7)]},
        "duplicate indexes 0,0,0": {"data": [emb(0, [1.0]), emb(0, [2.0]), emb(0, [3.0])]},
        "indexes 0,0,2": {"data": [emb(0, [1.0]), emb(0, [2.0]), emb(2, [3.0])]},
        "indexes as strings": {"data": [emb(0, index="x"), emb(1, index="y"), emb(2, index="z")]},
        "no index at all": {"data": [{"embedding": [1.0]}, {"embedding": [2.0]}, {"embedding": [3.0]}]},
        "ragged dimensions": {"data": [emb(0, [1.0]), emb(1, [1.0, 2.0]), emb(2, [])]},
        "NaN component": {"data": [emb(0, [float("nan")]), emb(1), emb(2)]},
        "data is an object": {"data": {"a": 1}},
        "data null": {"data": None},
        "top-level list": [1, 2],
        "400-digit integer": b'{"data":[{"index":0,"embedding":[1' + b"0" * 400 + b']},{"index":1,"embedding":[1]},{"index":2,"embedding":[1]}]}',
    }  # fmt: skip
    for name, payload in cases.items():
        emit("R3-embed", f"{name}: {call_with(payload, '/embeddings', lambda c: c.embed(three), tmp_path)}")


def test_r3_rerank(tmp_path: Path) -> None:
    docs = ["a", "b", "c"]

    def r(i: Any, s: Any) -> dict[str, Any]:
        return {"index": i, "relevance_score": s}

    cases: dict[str, Any] = {
        "ok": {"results": [r(0, 0.1), r(1, 0.2), r(2, 0.3)]},
        "indexes 1,2,3": {"results": [r(1, 0.1), r(2, 0.2), r(3, 0.3)]},
        "duplicate 0,0,1": {"results": [r(0, 0.1), r(0, 0.2), r(1, 0.3)]},
        "0,1,1,2 (dup, 4 entries)": {"results": [r(0, 0.1), r(1, 0.2), r(1, 0.9), r(2, 0.3)]},
        "0,1,2,3 (extra)": {"results": [r(0, 0.1), r(1, 0.2), r(2, 0.3), r(3, 0.4)]},
        "2 of 3": {"results": [r(0, 0.1), r(1, 0.2)]},
        "index strings": {"results": [r("0", 0.1), r("1", 0.2), r("2", 0.3)]},
        "NaN literal": {"results": [r(0, float("nan")), r(1, 0.2), r(2, 0.3)]},
        "Infinity literal": {"results": [r(0, float("inf")), r(1, 0.2), r(2, 0.3)]},
        "-Infinity literal": {"results": [r(0, float("-inf")), r(1, 0.2), r(2, 0.3)]},
        "null score": {"results": [r(0, None), r(1, 0.2), r(2, 0.3)]},
        "true as score": {"results": [r(0, True), r(1, 0.2), r(2, 0.3)]},
        "score string 0.5": {"results": [r(0, "0.5"), r(1, 0.2), r(2, 0.3)]},
        "score list": {"results": [r(0, [1]), r(1, 0.2), r(2, 0.3)]},
        "missing score": {"results": [{"index": 0}, r(1, 0.2), r(2, 0.3)]},
        "results is an object": {"results": {"a": 1}},
        "no results": {},
        "400-digit score": b'{"results":[{"index":0,"relevance_score":1' + b"0" * 400 + b'},{"index":1,"relevance_score":1},{"index":2,"relevance_score":1}]}',
    }  # fmt: skip
    for name, payload in cases.items():
        emit("R3-rerank", f"{name}: {call_with(payload, '/rerank', lambda c: c.rerank('q', docs), tmp_path)}")


def test_r3_systemone(tmp_path: Path) -> None:
    qs = [
        {"id": "q1", "type": "choice", "criteria": {"yes": "y", "no": "n"}},
        {"id": "q2", "type": "choice", "criteria": {"yes": "y", "no": "n"}},
    ]

    def a(p1: Any, p2: Any = None) -> dict[str, Any]:
        return {"answers": {"q1": {"probabilities": p1}, "q2": {"probabilities": p2 or {"yes": 0.5, "no": 0.5}}}}

    cases: dict[str, Any] = {
        "ok": a({"yes": 0.7, "no": 0.3}),
        "q2 missing": {"answers": {"q1": {"probabilities": {"yes": 0.7, "no": 0.3}}}},
        "answers null": {"answers": None},
        "answers list": {"answers": [1, 2]},
        "no answers key": {},
        "q1 has no probabilities": {"answers": {"q1": {}, "q2": {"probabilities": {"yes": 1, "no": 0}}}},
        "sum 0.9": a({"yes": 0.45, "no": 0.45}),
        "sum 1.8": a({"yes": 0.9, "no": 0.9}),
        "sum 0": a({"yes": 0, "no": 0}),
        "NaN probability": a({"yes": float("nan"), "no": 0.3}),
        "negative, sum 1": a({"yes": 1.5, "no": -0.5}),
        "unknown option maybe": a({"maybe": 1.0}),
        "one option missing": a({"yes": 1.0}),
        "empty probabilities": a({}),
        "probabilities null": a(None, {"yes": 1, "no": 0}),
        "strings": a({"yes": "0.7", "no": "0.3"}),
        "extra answer id ignored": {"answers": {**a({"yes": 0.7, "no": 0.3})["answers"], "q9": {"probabilities": {"x": 1}}}},
        "400-digit probability": b'{"answers":{"q1":{"probabilities":{"yes":1' + b"0" * 400 + b',"no":0}},"q2":{"probabilities":{"yes":1,"no":0}}}}',
    }  # fmt: skip
    for name, payload in cases.items():
        emit("R3-systemone", f"{name}: {call_with(payload, '/systemone', lambda c: ask(c, 's', qs), tmp_path)}")


def test_r3_chat_models_misc(tmp_path: Path) -> None:
    msgs = [{"role": "user", "content": "x"}]
    chat = {
        "ok": {"choices": [{"message": {"content": "x"}}]},
        "no choices": {},
        "choices empty": {"choices": []},
        "choices [{}]": {"choices": [{}]},
        "message null": {"choices": [{"message": None}]},
        "message string": {"choices": [{"message": "abc"}]},
        "choices object": {"choices": {"a": 1}},
        "choices null": {"choices": None},
    }
    for name, payload in chat.items():
        emit("R3-chat", f"{name}: {call_with(payload, '/chat/completions', lambda c: c.chat(msgs), tmp_path)}")
    sv = Srv(lambda m, p, b: (200, {"data": {"a": 1}}, 0))
    s = settings_for(tmp_path, std_llm_url=sv.url, std_llm_model="m")
    emit("R3-models", f"data is an object: {outcome(lambda: ModelClient(s).models('llm'))}")
    emit("R3-engine", f"data is an object: {outcome(lambda: ModelClient(s).engine('llm'))}")
    sv.close()
    for name, payload in {"data null": {"data": None}, "data strings": {"data": ["m"]}, "id null": {"data": [{"id": None}]}, "no data": {}}.items():
        sv = Srv(lambda m, p, b, pl=payload: (200, pl, 0))
        s = settings_for(tmp_path, std_llm_url=sv.url, std_llm_model="m")
        emit("R3-models", f"{name}: models={outcome(lambda: ModelClient(s).models('llm'))} engine={outcome(lambda: ModelClient(s).engine('llm'))}")  # fmt: skip
        sv.close()
    # transport oddities that are neither TransportError nor a bad body
    import socket

    def serve_once(reply: bytes) -> tuple[str, threading.Thread]:
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(1)

        def run() -> None:
            c, _ = ls.accept()
            c.recv(65536)
            c.sendall(reply)
            c.close()
            ls.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        return f"http://127.0.0.1:{ls.getsockname()[1]}", t

    junk = b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 8\r\n\r\nNOTGZIP!"
    url, t = serve_once(junk)
    s = settings_for(tmp_path, std_llm_url=url, std_llm_model="m")
    emit("R3-transport", f"200 with Content-Encoding gzip and a body that is not gzip: {outcome(lambda: ModelClient(s).request('llm', 'GET', '/models'))}")  # fmt: skip
    t.join(2)
    url, t = serve_once(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\n\xff\xfe\x00\x01")
    s = settings_for(tmp_path, std_llm_url=url, std_llm_model="m")
    emit("R3-transport", f"200 with invalid UTF-8 body: {outcome(lambda: ModelClient(s).request('llm', 'GET', '/models'))}")  # fmt: skip
    t.join(2)
    url, t = serve_once(b"garbage not http\r\n\r\n")
    s = settings_for(tmp_path, std_llm_url=url, std_llm_model="m")
    emit("R3-transport", f"not HTTP: {outcome(lambda: ModelClient(s).request('llm', 'GET', '/models'))}")
    t.join(2)


def test_r3_cli(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    b, ids = plant(work_db, 3)
    for label, fn in {
        "embed count mismatch": lambda m, p, bd: (200, {"data": [{"index": 0, "embedding": [1.0]}]}, 0),
        "embed body echoes secrets": lambda m, p, bd: (200, {"echo": KEY + URL_TOKEN}, 0),
        "llm no choices": lambda m, p, bd: (200, {}, 0),
    }.items():
        sv = Srv(fn)
        set_env(env, STD_LLM_URL=sv.url, STD_LLM_MODEL="m", STD_EMBED_URL=sv.url, STD_EMBED_MODEL="m",
                **KEYENV, STD_GPU_MAX_RETRIES="1")  # fmt: skip
        role = "llm" if label.startswith("llm") else "embed"
        d = run_std(["model", "send", "--role", role, "--binding", str(b)], env)
        out = d.stdout + d.stderr
        emit("R3-cli", f"{label}: exit={d.returncode} traceback={'Traceback' in out} fix={'Fix:' in out} leak={[t for t in (KEY, URL_TOKEN) if t in out]} out={out.strip()[-170:]!r}")  # fmt: skip
        sv.close()
    emit("R3-cli", f"queue rows for the binding: {q(work_db, 'SELECT count(*) FROM work.work_queue WHERE value_id=ANY(%s)', [ids])[0][0]}")  # fmt: skip
    for url in (f"http://[::1/{URL_TOKEN}", f"http://127.0.0.1:99999/{URL_TOKEN}"):
        set_env(env, STD_LLM_URL=url, STD_LLM_MODEL="m", **KEYENV)
        d = run_std(["model", "send", "--role", "llm", "--binding", str(b)], env)
        out = d.stdout + d.stderr
        emit("R3-cli", f"bad URL: exit={d.returncode} traceback={'Traceback' in out} leak={[t for t in (KEY, URL_TOKEN) if t in out]} out={out.strip()[-170:]!r}")  # fmt: skip


# ------------------------------------------------------------------ R4: concurrency setting


def test_r4_concurrency(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    for value in (0, -1, 1, 2, 10**9):
        try:
            settings_for(tmp_path, std_gpu_max_concurrency=value)
            emit("R4", f"{value}: accepted")
        except Exception as e:
            emit("R4", f"{value}: {type(e).__name__} {str(e).splitlines()[1] if len(str(e).splitlines()) > 1 else ''}"[:200])  # fmt: skip
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    b, _ = plant(work_db, 2)
    for value in ("0", "-1", "abc", "1.5", "", " 0 ", "00", "+0"):
        set_env(env, STD_GPU_MAX_CONCURRENCY=value, STD_LLM_URL=f"http://127.0.0.1:9/{URL_TOKEN}", STD_LLM_MODEL="m", **KEYENV)  # fmt: skip
        t0 = time.monotonic()
        d = run_std(["model", "send", "--role", "llm", "--binding", str(b)], env, timeout=60)
        out = d.stdout + d.stderr
        emit("R4", f"CLI STD_GPU_MAX_CONCURRENCY={value!r}: exit={d.returncode} took={time.monotonic() - t0:.1f}s traceback={'Traceback' in out} leak={[t for t in (KEY, URL_TOKEN) if t in out]} out={out.strip()[-200:]!r}")  # fmt: skip
    # the semaphore still caps at 2 with the new validator (round 1 D8 positive)
    sv = Srv(lambda m, p, bd: (200, {"data": [{"index": 0, "embedding": [1.0]}]}, 0.3))
    s = settings_for(tmp_path, std_embed_url=sv.url, std_embed_model="m", std_gpu_max_concurrency=2)
    c = ModelClient(s)
    ts = [threading.Thread(target=lambda: c.embed(["a"])) for _ in range(8)]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    emit("R4", f"8 threads, cap 2: server peak in flight={sv.peak}")
    sv.close()


# ------------------------------------------------------------------ R6: secrets in the new messages


def test_r6_secrets(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    b, ids = plant(work_db, 3)
    bu, _ = plant(work_db, 2, "suggested")
    outs: list[str] = []
    echo = {"echo": KEY, "url": URL_TOKEN, "data": [], "choices": []}
    cases = {
        "embed count mismatch, body echoes": ("embed", b, 200, echo, URL_TOKEN),
        "llm malformed 200 echoes": ("llm", b, 200, echo, URL_TOKEN),
        "llm 507 echoes": ("llm", b, 507, echo, URL_TOKEN),
        "llm 501 echoes": ("llm", b, 501, echo, URL_TOKEN),
        "unconfirmed binding": ("llm", bu, 200, echo, URL_TOKEN),
    }
    for label, (role, bid, status, body, tok) in cases.items():
        sv = Srv(lambda m, p, bd, st=status, bo=body: (st, bo, 0))
        set_env(env, STD_LLM_URL=f"{sv.url}/{tok}", STD_LLM_MODEL="m", STD_EMBED_URL=f"{sv.url}/{tok}", STD_EMBED_MODEL="m",
                **KEYENV, STD_GPU_MAX_RETRIES="1", STD_GPU_MAX_CONCURRENCY="2")  # fmt: skip
        d = run_std(["model", "send", "--role", role, "--binding", str(bid)], env)
        out = d.stdout + d.stderr
        outs.append(out)
        emit("R6", f"{label}: exit={d.returncode} traceback={'Traceback' in out} leak={[t for t in (KEY, URL_TOKEN) if t in out]} out={out.strip()[-150:]!r}")  # fmt: skip
        sv.close()
    for value in ("0",):
        set_env(env, STD_GPU_MAX_CONCURRENCY=value, STD_LLM_URL=f"http://127.0.0.1:9/{URL_TOKEN}")
        d = run_std(["model", "send", "--role", "llm", "--binding", str(b)], env)
        outs.append(d.stdout + d.stderr)
    dump = q(work_db, "SELECT coalesce(string_agg(to_json(e)::text, ' '), '') FROM work.decision_event e")[0][0]
    dump += q(work_db, "SELECT coalesce(string_agg(to_json(w)::text, ' '), '') FROM work.work_queue w")[0][0]  # fmt: skip
    emit("R6", f"DB scan decision_event + work_queue ({len(dump)} chars): key={KEY in dump} url_token={URL_TOKEN in dump}")  # fmt: skip
    emit("R6", f"all CLI output: key={any(KEY in o for o in outs)} url_token={any(URL_TOKEN in o for o in outs)}")  # fmt: skip
    emit("R6", f"gpu events for the unconfirmed binding={n_events(work_db, 'gpu.retry', bu) + n_events(work_db, 'gpu.queue', bu)}")  # fmt: skip
    # the in-process path: a ModelError text from each new branch, direct
    sv = Srv(lambda m, p, bd: (200, echo, 0))
    s = settings_for(tmp_path, std_embed_url=f"{sv.url}/{URL_TOKEN}", std_embed_model="m", std_gpu_api_key=KEY, std_llm_url=f"{sv.url}/{URL_TOKEN}", std_llm_model="m")  # fmt: skip
    texts = [outcome(lambda: ModelClient(s).embed(["a"])), outcome(lambda: ModelClient(s).chat([{"role": "user", "content": "x"}])), outcome(lambda: ModelClient(s).models("llm"))]  # fmt: skip
    emit("R6", f"in-process texts leak: {[t for t in texts if KEY in t or URL_TOKEN in t]} texts={texts}")
    sv.close()


# ------------------------------------------------------------------ R5: do the unit tests catch wrong code


MUTANTS: dict[str, tuple[str, list[str]]] = {
    "none": ("control, no mutation", ["tests/unit/test_models_http.py", "tests/unit/test_models_client.py", "tests/unit/test_gpuqueue.py", "tests/contract/p2_s02/test_p2_s02_backoff.py", "tests/contract/p2_s02/test_p2_s02_queue.py"]),
    "retry_old_set": ("RETRYABLE = 429,500,502,503,504 (round 1 set)", ["tests/unit/test_models_http.py", "tests/unit/test_gpuqueue.py"]),
    "retry_none": ("nothing is retryable on a status", ["tests/unit/test_models_http.py", "tests/unit/test_gpuqueue.py"]),
    "retry_501": ("501 also retried", ["tests/unit/test_models_http.py", "tests/unit/test_gpuqueue.py"]),
    "retry_4xx_408": ("408 also retried", ["tests/unit/test_models_http.py", "tests/unit/test_gpuqueue.py"]),
    "no_wait": ("backoff returns 0 (no sleep)", ["tests/unit/test_gpuqueue.py", "tests/contract/p2_s02/test_p2_s02_backoff.py", "tests/contract/p2_s02/test_p2_s02_queue.py"]),
    "flat_wait": ("backoff returns a constant 1.0 s (no exponent)", ["tests/unit/test_gpuqueue.py", "tests/contract/p2_s02/test_p2_s02_backoff.py", "tests/contract/p2_s02/test_p2_s02_queue.py"]),
    "no_count_check": ("parse_embeddings without the count check", ["tests/unit/test_models_http.py", "tests/unit/test_models_client.py", "tests/unit/test_gpuqueue.py"]),
    "no_shaped": ("shaped() is a pass-through", ["tests/unit/test_models_http.py"]),
    "rerank_nan_ok": ("parse_rerank without the finite check", ["tests/unit/test_models_http.py", "tests/unit/test_models_client.py"]),
    "auth_removed": ("no Authorization header", ["tests/unit/test_models_http.py"]),
    "no_confirm": ("require_confirmed is a no-op", ["tests/unit/test_gpuqueue.py"]),
}


def test_r5_mutants() -> None:
    which = os.environ.get("RT_MUTANTS", ",".join(k for k, v in MUTANTS.items() if v[1])).split(",")
    for name in which:
        desc, files = MUTANTS[name]
        env = {**os.environ, "RT_MUTANT": name, "PYTHONPATH": f"{HERE}:{os.environ.get('PYTHONPATH', '')}"}
        t0 = time.monotonic()
        d = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-n", "0", "-p", "mutants_plugin", "--no-header", *files],
            cwd=REPO, env=env, capture_output=True, text=True, timeout=900,
        )  # fmt: skip
        lines = (d.stdout + d.stderr).strip().splitlines()
        failed = [ln.split(" - ")[0].replace("FAILED ", "") for ln in lines if ln.startswith("FAILED ")]
        emit("R5", f"mutant {name} ({desc}): rc={d.returncode} took={time.monotonic() - t0:.0f}s summary={lines[-1] if lines else ''!r}")  # fmt: skip
        for f in failed[:6]:
            emit("R5", f"   killed by {f[-110:]}")
