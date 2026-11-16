"""Red-team probes of P2-S06 tier 3, round 4 (fix 8c1ee98: endpoint envelope errors raise ModelError).
Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 -s evidence/P2-S06/redteam/test_rt4_p2s06.py -k <group>`.
Groups: client (raw-socket fake endpoint, `ModelClient` only, no database), runs (std run, real
Postgres, fake LLM from the round 1-3 harness). Every probe prints `RT 4.<id> ...` lines.
Fake servers only (stdlib sockets / tests/unit/model_server.py); no real LLM call.
"""

from __future__ import annotations

import contextlib
import gzip
import json
import resource
import socket
import socketserver
import struct
import threading
import time
import zlib
from pathlib import Path
from typing import Any

import test_rt3_p2s06 as r3
from test_rt_p2s06 import Ctx, PgServer, Run, WorkDb, emit, final, msg, refdb, short, work_db  # noqa: F401

from standard.config import Settings
from standard.models import ModelError
from standard.models.client import GpuUnavailable, ModelClient

CANARY = "RT4CANARY-KEY"
MODELS = json.dumps({"data": [{"id": "m", "max_model_len": 1}]}).encode()
CHAT_OK = json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode()
EMB_OK = json.dumps({"data": [{"index": 0, "embedding": [1.0]}]}).encode()
RERANK_OK = json.dumps({"results": [{"index": 0, "relevance_score": 0.5}]}).encode()


def head(status: int, length: int | None, extra: dict[str, str] | None = None, chunked: bool = False) -> bytes:
    lines = [f"HTTP/1.1 {status} X"]
    if length is not None:
        lines.append(f"Content-Length: {length}")
    if chunked:
        lines.append("Transfer-Encoding: chunked")
    lines += [f"{k}: {v}" for k, v in (extra or {}).items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def reply(body: bytes, extra: dict[str, str] | None = None) -> bytes:
    return head(200, len(body), extra) + body


class RawServer:
    """`behave(n, path, sock)` is called per request; it writes the raw reply (and may close)."""

    def __init__(self, behave: Any) -> None:
        self.count = 0
        outer = self

        class H(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                s: socket.socket = self.request
                buf = b""
                while True:  # keep-alive: several requests per connection
                    while b"\r\n\r\n" not in buf:
                        try:
                            chunk = s.recv(65536)
                        except OSError:
                            return
                        if not chunk:
                            return
                        buf += chunk
                    hd, _, rest = buf.partition(b"\r\n\r\n")
                    size = 0
                    for ln in hd.split(b"\r\n")[1:]:
                        if ln.lower().startswith(b"content-length:"):
                            size = int(ln.split(b":")[1])
                    while len(rest) < size:
                        rest += s.recv(65536)
                    buf = rest[size:]
                    path = hd.split(b" ")[1].decode()
                    outer.count += 1
                    try:
                        if behave(outer.count, path, s) == "close":
                            return
                    except OSError:
                        return

        class S(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = True

        self.srv = S(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.srv.server_address[1]}"

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


def settings(url: str, folder: Path, **kw: Any) -> Settings:
    with contextlib.chdir(folder):
        return Settings(
            std_admin_url="x://x", std_ref_url="x://x", std_work_url="x://x", std_gpu_api_key=CANARY,
            std_embed_url=url, std_embed_model="m", std_rerank_url=url, std_rerank_model="m",
            std_llm_url=url, std_llm_model="m", std_gpu_read_timeout_s=kw.pop("read", 2),
            std_gpu_connect_timeout_s=2, **kw,
        )


def rst(s: socket.socket) -> None:
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.close()


def trunc_gz() -> bytes:
    full = gzip.compress(CHAT_OK * 50)
    return full[: len(full) // 2]


def bad_crc_gz() -> bytes:
    full = bytearray(gzip.compress(CHAT_OK))
    full[-6] ^= 0xFF  # CRC32 byte
    return bytes(full)


def bomb(mb: int) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, 31)
    out = c.compress(b'{"a":"' + b"0" * (mb * 1024 * 1024) + b'"}') + c.flush()
    return out


GZ = {"Content-Encoding": "gzip"}


def cases() -> dict[str, Any]:
    """name -> behave(n, path, sock) for the chat/embed/rerank request (not /models)."""

    def wrap(fn: Any) -> Any:
        def behave(n: int, path: str, s: socket.socket) -> Any:
            if path.endswith("/models"):
                s.sendall(reply(MODELS))
                return None
            return fn(n, path, s)
        return behave

    def send_then_close(raw: bytes, mode: str = "close") -> Any:
        def f(n: int, path: str, s: socket.socket) -> str:
            s.sendall(raw)
            if mode == "rst":
                rst(s)
            return "close"
        return f

    def slow(n: int, path: str, s: socket.socket) -> str:
        body = CHAT_OK
        s.sendall(head(200, len(body)))
        for i in range(len(body)):
            time.sleep(0.5)
            s.sendall(body[i : i + 1])
        return "close"

    def lie_short(n: int, path: str, s: socket.socket) -> None:
        # Content-Length smaller than the body: the rest pollutes the keep-alive connection
        s.sendall(head(200, 5) + CHAT_OK)

    def chunk_garbage(n: int, path: str, s: socket.socket) -> str:
        s.sendall(head(200, None, chunked=True) + b"zzz\r\nhello\r\n0\r\n\r\n")
        return "close"

    def chunk_trunc(n: int, path: str, s: socket.socket) -> str:
        s.sendall(head(200, None, chunked=True) + b"64\r\nhello")
        return "close"

    def chunk_ok_deep(n: int, path: str, s: socket.socket) -> None:
        body = b'{"choices":[{"message":{"content":"x","e":' + b"[" * 100000 + b"]" * 100000 + b"}}]}"
        s.sendall(head(200, None, chunked=True) + f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n")

    c = {
        "gzip_bad_header": send_then_close(reply(b"not gzip", GZ), "keep"),
        "gzip_truncated": send_then_close(reply(trunc_gz(), GZ), "keep"),
        "gzip_bad_crc": send_then_close(reply(bad_crc_gz(), GZ), "keep"),
        "gzip_trailing_garbage": send_then_close(reply(gzip.compress(CHAT_OK) + b"GARBAGE", GZ), "keep"),
        "deflate_bad": send_then_close(reply(b"not deflate", {"Content-Encoding": "deflate"}), "keep"),
        "enc_unknown": send_then_close(reply(CHAT_OK, {"Content-Encoding": "foo"}), "keep"),
        "enc_gzip_gzip_bad": send_then_close(reply(gzip.compress(b"x"), {"Content-Encoding": "gzip, gzip"}), "keep"),
        "enc_zstd_bad": send_then_close(reply(b"nope", {"Content-Encoding": "zstd"}), "keep"),
        "enc_br_bad": send_then_close(reply(b"nope", {"Content-Encoding": "br"}), "keep"),
        "bad_utf8_200": send_then_close(reply(b"\xff\xfe\xfa{"), "keep"),
        "bad_utf8_gz_200": send_then_close(reply(gzip.compress(b"\xff\xfe\xfa"), GZ), "keep"),
        "cl_longer_close": send_then_close(head(200, 1000) + CHAT_OK[:10]),
        "cl_longer_rst": send_then_close(head(200, 1000) + CHAT_OK[:10], "rst"),
        "cl_garbage": send_then_close(b"HTTP/1.1 200 X\r\nContent-Length: abc\r\n\r\nxx"),
        "cl_negative": send_then_close(b"HTTP/1.1 200 X\r\nContent-Length: -5\r\n\r\nxx"),
        "status_garbage": send_then_close(b"garbage not http\r\n\r\n"),
        "empty_close": send_then_close(b""),
        "chunk_garbage": chunk_garbage,
        "chunk_trunc": chunk_trunc,
        "deep_100k_chunked": chunk_ok_deep,
        "gzip_bomb_ok": None,  # added below with size
        "slow_drip": slow,
        "cl_short_pollution": lie_short,
    }
    return {k: wrap(v) for k, v in c.items() if v is not None}


def try_call(client: ModelClient, what: str) -> str:
    t0 = time.monotonic()
    try:
        if what == "chat":
            r = client.chat([{"role": "user", "content": "x"}])
            out = f"OK {short(r, 60)}"
        elif what == "embed":
            out = f"OK {short(client.embed(['a']), 60)}"
        else:
            out = f"OK {short(client.rerank('q', ['a']), 60)}"
    except GpuUnavailable as exc:
        out = f"GpuUnavailable: {short(exc, 160)}"
    except ModelError as exc:
        out = f"ModelError: {short(exc, 200)}"
    except BaseException as exc:  # noqa: BLE001
        out = f"ESCAPED {type(exc).__name__}: {short(exc, 160)}"
    return f"{out} [{time.monotonic() - t0:.1f}s]"


def test_rt4_client_envelope(tmp_path: Path) -> None:
    for name, behave in cases().items():
        srv = RawServer(behave)
        try:
            client = ModelClient(settings(srv.url, tmp_path, read=1.0 if name == "slow_drip" else 2))
            emit(f"4.client.{name}", try_call(client, "chat"))
            if name in ("gzip_bad_header", "deep_100k_chunked", "bad_utf8_200", "cl_short_pollution"):
                emit(f"4.client.{name}.second", try_call(client, "chat"))  # same connection again
        finally:
            srv.close()


def test_rt4_client_deep_roles(tmp_path: Path) -> None:
    """RecursionError at every .json() call: models, embeddings, rerank, chat, health."""
    deep = lambda n: b"[" * n + b"]" * n  # noqa: E731
    for n in (900, 1500, 5000, 100000):
        body = b'{"data":[{"index":0,"embedding":' + deep(n) + b',"id":"m","max_model_len":1}],"results":[{"index":0,"relevance_score":' + deep(n) + b'}],"choices":[{"message":{"content":"x"}}]}'

        def behave(k: int, path: str, s: socket.socket, body: bytes = body) -> None:
            s.sendall(reply(body))

        srv = RawServer(behave)
        try:
            cl = ModelClient(settings(srv.url, tmp_path))
            emit(f"4.deep{n}.embed", try_call(cl, "embed"))
            emit(f"4.deep{n}.rerank", try_call(cl, "rerank"))
            emit(f"4.deep{n}.chat", try_call(cl, "chat"))
            for label, fn in (("models", lambda: cl.models("llm")), ("engine", lambda: cl.engine("llm")), ("health", lambda: cl.health("llm"))):
                try:
                    emit(f"4.deep{n}.{label}", f"OK {short(fn(), 60)}")
                except ModelError as exc:
                    emit(f"4.deep{n}.{label}", f"{type(exc).__name__}: {short(exc, 120)}")
                except BaseException as exc:  # noqa: BLE001
                    emit(f"4.deep{n}.{label}", f"ESCAPED {type(exc).__name__}: {short(exc, 160)}")
        finally:
            srv.close()


def test_rt4_client_bomb(tmp_path: Path) -> None:
    """A gzip bomb: 300 MB of text in ~300 KB, then 1.5 GB in ~1.5 MB (child RSS and time)."""
    for mb in (300, 1500):
        data = bomb(mb)
        srv = RawServer(lambda n, path, s, data=data: s.sendall(reply(MODELS if path.endswith("/models") else data, GZ if not path.endswith("/models") else None)))
        try:
            cl = ModelClient(settings(srv.url, tmp_path, read=30))
            before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
            emit(f"4.bomb{mb}", f"wire={len(data)}B {try_call(cl, 'chat')} maxrss {before}MB -> {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024}MB")
        finally:
            srv.close()


def test_rt4_client_retry_semantics(tmp_path: Path) -> None:
    """Transient errors still raise GpuUnavailable (retry), 503 then 200 passes through `retrying`."""
    # 1. timeout: server never answers
    srv = RawServer(lambda n, p, s: (time.sleep(3), None)[1] if not p.endswith("/models") else s.sendall(reply(MODELS)))
    try:
        emit("4.retry.timeout", try_call(ModelClient(settings(srv.url, tmp_path, read=1.0)), "chat"))
    finally:
        srv.close()
    # 2. connection refused
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    emit("4.retry.refused", try_call(ModelClient(settings(f"http://127.0.0.1:{port}", tmp_path)), "chat"))
    # 3. 503 x2 then 200, through tenacity as gpuqueue does
    from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_none

    srv = RawServer(lambda n, p, s: s.sendall(reply(MODELS) if p.endswith("/models") else (head(503, 0) if n < 3 else reply(CHAT_OK))))
    try:
        cl = ModelClient(settings(srv.url, tmp_path))
        r = Retrying(stop=stop_after_attempt(4), wait=wait_none(), retry=retry_if_exception_type(GpuUnavailable), reraise=True)
        emit("4.retry.503_then_200", f"{short(r(cl.chat, [{'role': 'user', 'content': 'x'}]), 80)} requests={srv.count}")
    finally:
        srv.close()
    # 4. subclass relations
    import httpx

    emit("4.retry.classes", f"DecodingError<TransportError={issubclass(httpx.DecodingError, httpx.TransportError)} "
         f"ReadTimeout<TransportError={issubclass(httpx.ReadTimeout, httpx.TransportError)} "
         f"TooManyRedirects<TransportError={issubclass(httpx.TooManyRedirects, httpx.TransportError)} "
         f"GpuUnavailable<ModelError={issubclass(GpuUnavailable, ModelError)}")
    # 5. canary never in messages
    srv = RawServer(lambda n, p, s: s.sendall(reply(b"bad", GZ)))
    try:
        t = try_call(ModelClient(settings(srv.url, tmp_path)), "chat")
        emit("4.retry.canary", f"key_in_msg={CANARY in t} url_in_msg={srv.url in t} msg={t}")
    finally:
        srv.close()


# ------------------------------------------------------------------ run-level (std run, Postgres)
def test_rt4_runs_envelope(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    from test_rt3_p2s06 import Raw, swallow_case

    for every in (True, False):
        k = "all" if every else "job1"
        swallow_case(refdb, work_db, tmp_path, f"gzip_bad_{k}", lambda c: (200, Raw(b"this is not gzip data at all", r3.GZ)), every=every)
        swallow_case(refdb, work_db, tmp_path, f"gzip_trunc_{k}", lambda c: (200, Raw(trunc_gz(), r3.GZ)), every=every)
        swallow_case(refdb, work_db, tmp_path, f"gzip_crc_{k}", lambda c: (200, Raw(bad_crc_gz(), r3.GZ)), every=every)
        swallow_case(refdb, work_db, tmp_path, f"deep100k_{k}", lambda c: (200, Raw(r3.DEEP_BODY)), every=every)
        swallow_case(refdb, work_db, tmp_path, f"badutf8_gz_{k}", lambda c: (200, Raw(gzip.compress(b"\xff\xfe"), r3.GZ)), every=every)
        swallow_case(refdb, work_db, tmp_path, f"deflate_bad_{k}", lambda c: (200, Raw(b"zz", {"Content-Encoding": "deflate"})), every=every)


def test_rt4_runs_retry(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    """503 x2 then 200 for each value must succeed (retries 3); gzip-bad then healed in the same run is not retried."""
    seen = {"n": 0}

    def script(c: Ctx) -> tuple[int, Any]:
        seen["n"] += 1
        if seen["n"] <= 2:
            return 503, {"e": 1}
        return r3.ok_reply(c)  # type: ignore[no-any-return]

    try:
        with Run(refdb, work_db, tmp_path / "r503", script, n=3, extra={"STD_GPU_MAX_RETRIES": "3"}) as r:
            first = r.go()
            r3.report("503_503_200", r, first)
    except Exception as exc:
        emit("4.503_503_200.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")

    # a bad-gzip answer once, then good: ModelError is not retried -> run fails; healed rerun completes
    seen2 = {"n": 0}

    def script2(c: Ctx) -> tuple[int, Any]:
        seen2["n"] += 1
        if seen2["n"] == 1:
            return 200, r3.Raw(b"not gzip", r3.GZ)
        return r3.ok_reply(c)  # type: ignore[no-any-return]

    try:
        with Run(refdb, work_db, tmp_path / "rgz1", script2, n=3, extra={"STD_GPU_MAX_RETRIES": "3"}) as r:
            first = r.go()
            r3.report("gz_once.first", r, first)
            second = r.go()
            r3.report("gz_once", r, first, second)
    except Exception as exc:
        emit("4.gz_once.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")

    # a mix: value 1 gets 503 forever (queued), value 2 bad gzip -> failed? order matters
    def script3(c: Ctx) -> tuple[int, Any]:
        if c.job == 1:
            return 503, {"e": 1}
        return 200, r3.Raw(b"not gzip", r3.GZ)

    try:
        with Run(refdb, work_db, tmp_path / "rmix", script3, n=3, extra={"STD_GPU_MAX_RETRIES": "1"}) as r:
            first = r.go()
            r3.report("mix_503_gzip", r, first)
    except Exception as exc:
        emit("4.mix.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")


def test_rt4_runs_exit5(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    """Endpoint down at the start: refused port (exit 5 per repo convention), and bad gzip on /models (exit?)."""
    seen = {"n": 0}

    def script(c: Ctx) -> tuple[int, Any]:
        return r3.ok_reply(c)  # type: ignore[no-any-return]

    try:
        with Run(refdb, work_db, tmp_path / "refused", script, n=3) as r:
            s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
            import p2_s06_world as w  # noqa: F401
            w.set_env(r.env, STD_LLM_URL=f"http://127.0.0.1:{port}")
            first = r.go()
            emit("4.exit.refused", f"rc={first.returncode} runs={short([(x[1], short(x[4], 100)) for x in r.runs()], 300)} out={short(r.out[-300:])}")
    except Exception as exc:
        emit("4.exit.refused.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")
    # /models answered with bad gzip
    srv = RawServer(lambda n, p, s: s.sendall(reply(b"bad", GZ)))
    try:
        with Run(refdb, work_db, tmp_path / "modelsbad", script, n=3) as r:
            import p2_s06_world as w
            w.set_env(r.env, STD_LLM_URL=srv.url)
            first = r.go()
            emit("4.exit.models_badgzip", f"rc={first.returncode} runs={short([(x[1], short(x[4], 100)) for x in r.runs()], 300)} out={short(r.out[-300:])}")
    except Exception as exc:
        emit("4.exit.models_badgzip.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")
    finally:
        srv.close()


def test_rt4_client_heal(tmp_path: Path) -> None:
    """Transient network errors are retried by the gpuqueue policy: RST twice then 200; refused until the server starts."""
    from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_fixed

    def policy() -> Retrying:
        return Retrying(stop=stop_after_attempt(6), wait=wait_fixed(0.3), retry=retry_if_exception_type(GpuUnavailable), reraise=True)

    msgs = [{"role": "user", "content": "x"}]
    srv = RawServer(lambda n, p, s: s.sendall(reply(MODELS)) if p.endswith("/models") else (rst(s) or "close") if n < 3 else s.sendall(reply(CHAT_OK)))
    try:
        cl = ModelClient(settings(srv.url, tmp_path))
        emit("4.heal.rst_twice_then_200", f"{short(policy()(cl.chat, msgs), 70)} requests={srv.count}")
    finally:
        srv.close()
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    cl = ModelClient(settings(f"http://127.0.0.1:{port}", tmp_path))
    started: list[RawServer] = []

    def start_later() -> None:
        time.sleep(0.8)
        sv = RawServer.__new__(RawServer)
        started.append(sv)

    # the server comes up on the same port after ~1 s
    def boot() -> None:
        time.sleep(1.0)
        class H(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                self.request.recv(65536)
                self.request.sendall(reply(CHAT_OK))
        class S(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True
        sv = S(("127.0.0.1", port), H)
        started.append(sv)
        sv.serve_forever()

    threading.Thread(target=boot, daemon=True).start()
    try:
        emit("4.heal.refused_then_up", short(policy()(cl.chat, msgs), 70))
    except Exception as exc:
        emit("4.heal.refused_then_up", f"FAIL {type(exc).__name__}: {short(exc, 120)}")
    for sv in started:
        with contextlib.suppress(Exception):
            sv.shutdown()


def test_rt4_client_health_badgzip(tmp_path: Path) -> None:
    """`health` says it returns False when the endpoint is down; a bad-gzip answer on /health and /models?"""
    srv = RawServer(lambda n, p, s: s.sendall(reply(b"bad", GZ)))
    try:
        cl = ModelClient(settings(srv.url, tmp_path))
        try:
            emit("4.health.badgzip", f"returned {cl.health('llm')}")
        except BaseException as exc:  # noqa: BLE001
            emit("4.health.badgzip", f"RAISED {type(exc).__name__}: {short(exc, 100)}")
    finally:
        srv.close()
    srv = RawServer(lambda n, p, s: s.sendall(head(503, 0)))
    try:
        emit("4.health.http503", f"returned {ModelClient(settings(srv.url, tmp_path)).health('llm')}")
    finally:
        srv.close()
