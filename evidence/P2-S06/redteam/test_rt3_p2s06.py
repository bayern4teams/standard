"""Red-team probes of P2-S06 tier 3, round 3 (the fix 9aaa50a: strict model-output boundary). Not a
contract test. Reuses the round-1/2 harness. Run by path on the server:
`pytest -q -p no:randomly -n 0 -s evidence/P2-S06/redteam/test_rt3_p2s06.py -k <group>`.
Every probe prints `RT 3.<variant>...` lines; the verdict is read from those lines. Fake LLM only
(`tests/unit/model_server.py` or a header-capable copy below); no real LLM call.
Groups: boundary (valid/invalid values at the cap, numbers, emoji pairs), swallow (what the broad
`except Exception` hides: bad gzip, deep response body, db kills, proxy env), big (50 MB payloads),
mem (address-space limit), unit (differential test of the depth check).
"""

from __future__ import annotations

import json
import os
import random
import resource
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psycopg
import test_rt2_p2s06 as r2
import test_rt_p2s06 as r1
from support.cli import REPO, child_env
from test_rt_p2s06 import Ctx, PgServer, Run, WorkDb, emit, final, msg, refdb, short, tc, work_db  # noqa: F401


# --------------------------------------------------------------------- a fake server with headers
class Raw:
    """A reply of raw bytes with extra headers (the stock fake server fixes its headers)."""

    def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
        self.data, self.headers = data, headers or {}


class HdrServer:
    def __init__(self, answer: Any) -> None:
        self.requests: list[Any] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_any(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(size) if size else b""
                body = json.loads(raw) if raw else None
                outer.requests.append(body)
                status, payload = answer(self.command, self.path, body)
                headers: dict[str, str] = {}
                if isinstance(payload, Raw):
                    data, headers = payload.data, payload.headers
                else:
                    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = handle_any

            def log_message(self, *a: object) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


r1.model_server = HdrServer  # type: ignore[assignment]  # Run builds its server through this name

ok_reply = lambda c: msg(final(c.cands[0])) if c.last else msg("ok")  # noqa: E731


def nestobj(n: int, inner: str = "1") -> str:
    return '{"a":' * n + inner + "}" * n


# --------------------------------------------------------------------- boundary variants
VAR3: dict[str, tuple[str, Any]] = {}


def v(name: str, phase: str, reply: Any) -> None:
    VAR3[name] = (phase, reply)


E = r2.ans
# the cap: the answer object is depth 1; evidence nests inside it
for n in (62, 63, 64):
    v(f"evid_arr_{n}", "final", lambda c, n=n: msg(E(evidence=r2.nest(n))))
for n in (63, 64):
    v(f"evid_obj_{n}", "final", lambda c, n=n: msg(E(evidence="[" + nestobj(n - 1) + "]")))
for n in (62, 63, 64):
    v(f"args_arr_{n}", "tool", lambda c, n=n: msg(None, [tc("get_entity", '{"entity_id": %d, "x": %s}' % (c.cands[0], r2.nest(n)))]))
v("brackets_in_string", "final", lambda c: msg(E(evidence='["' + "[" * 5000 + '", "' + "{" * 5000 + '"]')))
v("escaped_quote_brackets", "final", lambda c: msg(E(evidence='["\\"' + "[" * 5000 + '\\\\", "\\\\\\\\"]')))
v("backslash_end_then_brackets", "final", lambda c: msg(E(evidence='["a\\\\", ' + "[" * 70 + "]" * 70 + "]")))  # 70 deep: must be refused
# numbers
v("n_1E400_evid", "final", lambda c: msg(E(evidence="[1E400]")))
v("n_neg1E400_args", "tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": %d, "x": -1E400}' % c.cands[0])]))
v("n_neg_zero_int", "final", lambda c: msg(E(evidence="[-0, -0.0, 0e0, -0e-5]")))
v("n_underflow", "final", lambda c: msg(E(evidence="[0.1e-999, 1e-400, -1e-400, 5e-324, 2e-324]")))
v("n_underflow_args", "tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": %d, "x": 0.1e-999}' % c.cands[0])]))
v("n_int_4300", "final", lambda c: msg(E(evidence="[" + "9" * 4300 + "]")))
v("n_int_4301", "final", lambda c: msg(E(evidence="[" + "9" * 4301 + "]")))
v("n_int_5000_args", "tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": %d, "x": %s}' % (c.cands[0], "9" * 5000))]))
v("n_int_5000_entity", "final", lambda c: msg(E(entity="9" * 5000, mt='"exact"')))
v("n_int_4000_entity", "final", lambda c: msg(E(entity="9" * 4000, mt='"exact"')))
v("n_float_longmantissa", "final", lambda c: msg(E(evidence="[0." + "0" * 6000 + "1]")))
v("n_float_hugedigits", "final", lambda c: msg(E(evidence="[" + "9" * 6000 + ".5]")))
v("n_nan_key", "final", lambda c: msg(E(evidence='[{"NaN": 1, "Infinity": 2, "-Infinity": 3}]')))
v("n_negnan", "final", lambda c: msg(E(evidence="[-NaN]")))
v("n_nan_nested_obj_args", "tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": %d, "x": {"y": [NaN]}}' % c.cands[0])]))
v("n_exp_huge_in_exp", "final", lambda c: msg(E(evidence="[1e99999999999999999999]")))
v("n_float_in_reason_key", "final", lambda c: msg(E(reason="1.5")))  # reason must be a str: stored str(1.5)
# emoji and surrogates
v("emoji_reason", "final", lambda c: msg(E(reason='"x\\ud83d\\ude00y"')))
v("emoji_literal_reason", "final", lambda c: msg(E(reason='"x\U0001f600y"')))
v("emoji_key_evidence", "final", lambda c: msg(E(evidence='[{"k\\ud83d\\ude00": "v\\ud83d\\ude00"}]')))
v("emoji_args", "tool", lambda c: msg(None, [tc("search_reference", '{"text": "caf\\ud83d\\ude00", "entity_type": "organization"}')]))
v("emoji_tool_name", "tool", lambda c: msg(None, [tc("get\U0001f600", {})]))
v("emoji_invalid_raw", "final", lambda c: msg("\U0001f600 not json"))
v("reversed_pair", "final", lambda c: msg(E(reason='"a\\ude00\\ud83db"')))
v("high_then_x", "final", lambda c: msg(E(reason='"\\ud83dx\\ude00"')))
v("pair_split_by_nul", "final", lambda c: msg(E(reason='"\\ud83d\\u0000\\ude00"')))
v("lone_in_tool_reply_content", "tool", lambda c: msg("thinking \ud800", [tc("get_entity", {"entity_id": c.cands[0]})]))
v("lone_in_plain_reply_content", "plain", lambda c: msg("thinking \ud800"))
v("nul_in_tool_reply_content", "tool", lambda c: msg("thinking \u0000", [tc("get_entity", {"entity_id": c.cands[0]})]))
v("lone_in_call_id", "tool", lambda c: msg(None, [tc("get_entity", {"entity_id": c.cands[0]}, "id\ud800")]))
v("lone_in_call_extra_field", "tool", lambda c: msg(None, [{**tc("get_entity", {"entity_id": c.cands[0]}), "x": "\ud800"}]))
v("deep_extra_call_field_900", "tool", lambda c: msg(None, [{**tc("get_entity", {"entity_id": c.cands[0]}), "x": json.loads(r2.nest(900))}]))
v("answer_is_nested_ok_other_key", "final", lambda c: msg('{"entity_id": null, "match_type": "none", "evidence": [], "reason": "r", "zzz": ' + r2.nest(500) + "}"))  # depth 501: refused
r2.VARIANTS.update({k: (p if p != "plain" else "final", f) for k, (p, f) in VAR3.items()})


def script_plain(variant: str, healed: dict[str, bool]) -> Any:
    phase, reply = VAR3[variant]
    if phase != "plain":
        return r2.script(variant, healed)

    def run(c: Ctx) -> tuple[int, Any]:
        if c.job == 1 and not healed["on"] and c.rounds == 0 and not c.last:
            return reply(c)  # type: ignore[no-any-return]
        return msg(final(c.cands[0])) if c.last else msg("ok")

    return run


def one3(refdb: PgServer, work_db: WorkDb, tmp: Path, variant: str) -> None:
    healed = {"on": False}
    try:
        with Run(refdb, work_db, tmp / variant, script_plain(variant, healed), n=3) as r:
            done = r.go()
            sugg = r.suggestions()
            emit(f"3.{variant}.run1", f"rc={done.returncode} values={[s[0] for s in sugg]} types={[s[2] for s in sugg]} "
                 f"requests={len(r.seen)} out={short(r.out[-230:])}")
            emit(f"3.{variant}.runs", short([(x[1], x[3], short(x[4], 110)) for x in r.runs()], 420))
            for s in sugg:
                ev = dict(s[3])
                tr = ev.pop("transcript", None)
                emit(f"3.{variant}.sugg", short((s[0], s[1], s[2], tr, ev), 330))
            healed["on"] = True
            again = r.go()
            emit(f"3.{variant}.run2", f"rc={again.returncode} sugg={len(r.suggestions())} "
                 f"runs={[x[1] for x in r.runs()]} out={short(r.out[-140:])}")
    except Exception as exc:
        emit(f"3.{variant}.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")


def group(prefixes: tuple[str, ...]) -> Any:
    names = [k for k in VAR3 if k.startswith(prefixes)]

    def t(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
        for name in names:
            one3(refdb, work_db, tmp_path, name)

    t.__name__ = "test_rt3_" + prefixes[0]
    return t


test_rt3_cap = group(("evid_", "args_arr", "brackets", "escaped", "backslash", "answer_is"))
test_rt3_numbers = group(("n_",))
test_rt3_emoji = group(("emoji", "reversed", "high_then", "pair_split", "lone_", "nul_in_tool", "deep_extra"))


# --------------------------------------------------------------------- swallow: what `except Exception` hides
def msgline(out: str) -> str:
    keep = [ln for ln in out.splitlines() if ln.startswith(("error", "std run", "Detail", "Traceback", "  File")) or "Error" in ln[:80]]
    return " | ".join(keep[-4:]) or out[-200:]


def report(tag: str, r: Run, first: Any, second: Any = None) -> None:
    sugg = r.suggestions()
    emit(f"3.{tag}.run1", f"rc={first.returncode} values={[s[0] for s in sugg]} types={[s[2] for s in sugg]} "
         f"requests={len(r.seen)} msg={short(msgline(r.out), 330)}")
    emit(f"3.{tag}.runs", short([(x[1], x[3], short(x[4], 120)) for x in r.runs()], 480))
    for s in sugg:
        ev = dict(s[3])
        ev.pop("transcript", None)
        emit(f"3.{tag}.ev", short((s[0], s[2], ev), 260))
    if second is not None:
        emit(f"3.{tag}.run2", f"rc={second.returncode} sugg={len(r.suggestions())} runs={[x[1] for x in r.runs()]} out={short(r.out[-140:])}")


def swallow_case(refdb: PgServer, work_db: WorkDb, tmp: Path, tag: str, bad: Any, *, every: bool, extra_env: dict[str, str] | None = None) -> None:
    """`bad(c)` is the reply of the endpoint on every chat request (`every`) or on job 1 only,
    until healed; then a healed rerun."""
    healed = {"on": False}

    def script(c: Ctx) -> tuple[int, Any]:
        if not healed["on"] and (every or c.job == 1):
            return bad(c)  # type: ignore[no-any-return]
        return ok_reply(c)  # type: ignore[no-any-return]

    try:
        with Run(refdb, work_db, tmp / tag, script, n=3) as r:
            first = r.go(extra_env=extra_env)
            report(tag + ".first", r, first)  # state after run 1, before the healed rerun
            healed["on"] = True
            second = r.go()
            report(tag, r, first, second)
    except Exception as exc:
        emit(f"3.{tag}.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")


GZ = {"Content-Encoding": "gzip"}
DEEP_BODY = (b'{"choices":[{"message":{"content":"x","extra":' + b"[" * 100_000 + b"]" * 100_000 + b"}}]}")
DEEP_BODY_900 = (b'{"choices":[{"message":{"content":"x","extra":' + b"[" * 900 + b"]" * 900 + b"}}]}")


def test_rt3_swallow_endpoint(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    for every in (True, False):
        k = "all" if every else "job1"
        swallow_case(refdb, work_db, tmp_path, f"gzip_bad_{k}", lambda c: (200, Raw(b"this is not gzip data at all", GZ)), every=every)
        swallow_case(refdb, work_db, tmp_path, f"deepbody100k_{k}", lambda c: (200, Raw(DEEP_BODY)), every=every)
        swallow_case(refdb, work_db, tmp_path, f"deepbody900_{k}", lambda c: (200, Raw(DEEP_BODY_900)), every=every)
        swallow_case(refdb, work_db, tmp_path, f"http400_{k}", lambda c: (400, {"error": "x"}), every=every)
        swallow_case(refdb, work_db, tmp_path, f"http401_{k}", lambda c: (401, {"error": "x"}), every=every)
        swallow_case(refdb, work_db, tmp_path, f"http200_text_{k}", lambda c: (200, Raw(b"hello", {})), every=every)
        swallow_case(refdb, work_db, tmp_path, f"http200_badutf8_{k}", lambda c: (200, Raw(b"\xff\xfe\xfa", {})), every=every)
        swallow_case(refdb, work_db, tmp_path, f"choices_empty_{k}", lambda c: (200, {"choices": []}), every=every)
        swallow_case(refdb, work_db, tmp_path, f"http302_{k}", lambda c: (302, Raw(b"", {"Location": "/x"})), every=every)
        swallow_case(refdb, work_db, tmp_path, f"http503_{k}", lambda c: (503, {"e": 1}), every=every)


# --------------------------------------------------------------------- swallow: database kills mid-run
APP = "rt3kill"


def kill_backends(url: str, dbname: str) -> int:
    with psycopg.connect(url, autocommit=True) as c:
        rows = c.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE application_name = %s AND datname = %s AND pid <> pg_backend_pid()", [APP, dbname]).fetchall()
    return len(rows)


def db_kill(refdb: PgServer, work_db: WorkDb, tmp: Path, tag: str, which: str, phase: str) -> None:
    holder: dict[str, Any] = {}
    healed = {"on": False}
    fired = {"n": 0}

    def script(c: Ctx) -> tuple[int, Any]:
        r = holder["r"]
        if not healed["on"] and c.job == 1 and not fired["n"]:
            if (phase == "tool" and c.rounds == 0 and not c.last) or (phase == "final" and c.last):
                fired["n"] = 1
                dbname = r.work.name if which == "work" else "stdref"
                n = kill_backends(refdb.admin_url("postgres"), dbname)
                emit(f"3.{tag}.killed", f"{n} backends of {which}")
                if phase == "tool":
                    return msg(None, [tc("get_entity", {"entity_id": c.cands[0]})])
        return ok_reply(c)  # type: ignore[no-any-return]

    try:
        with Run(refdb, work_db, tmp / tag, script, n=3) as r:
            holder["r"] = r
            first = r.go(extra_env={"PGAPPNAME": APP})
            report(tag + ".first", r, first)
            healed["on"] = True
            second = r.go()
            report(tag, r, first, second)
    except Exception as exc:
        emit(f"3.{tag}.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")


def test_rt3_swallow_db(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    db_kill(refdb, work_db, tmp_path, "kill_ref_during_tool", "ref", "tool")
    db_kill(refdb, work_db, tmp_path, "kill_ref_before_final", "ref", "final")
    db_kill(refdb, work_db, tmp_path, "kill_work_before_final", "work", "final")
    db_kill(refdb, work_db, tmp_path, "kill_work_during_tool", "work", "tool")


def test_rt3_proxy_env(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    """`ModelClient(settings)` runs after the run row exists and before the `try`."""
    swallow_case(refdb, work_db, tmp_path, "badproxy", ok_reply, every=True,
                 extra_env={"HTTP_PROXY": "foo://x", "HTTPS_PROXY": "foo://x", "ALL_PROXY": "foo://x"})


# --------------------------------------------------------------------- big payloads
def big_case(refdb: PgServer, work_db: WorkDb, tmp: Path, tag: str, make: Any, phase: str = "final") -> None:
    healed = {"on": False}

    def script(c: Ctx) -> tuple[int, Any]:
        if not healed["on"] and c.job == 1 and ((phase == "final" and c.last) or (phase == "tool" and c.rounds == 0 and not c.last)):
            return make(c)  # type: ignore[no-any-return]
        return ok_reply(c)  # type: ignore[no-any-return]

    try:
        with Run(refdb, work_db, tmp / tag, script, n=3) as r:
            before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
            t0 = time.monotonic()
            first = r.go()
            dt = time.monotonic() - t0
            after = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
            size = r.q("SELECT s.value_id, pg_column_size(s.evidence), length(s.evidence::text) FROM work.suggestion s WHERE tier=3 ORDER BY 1")
            emit(f"3.{tag}.time", f"{dt:.1f}s maxrss_children {before // 1024}MB -> {after // 1024}MB stored={size}")
            report(tag, r, first)
    except Exception as exc:
        emit(f"3.{tag}.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")


MB = 1024 * 1024


def test_rt3_big(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    n = int(os.environ.get("RT3_MB", "50"))
    big_case(refdb, work_db, tmp_path, "flat_reason", lambda c: msg(r2.ans(reason='"' + "a" * (n * MB) + '"')))
    big_case(refdb, work_db, tmp_path, "flat_invalid_text", lambda c: msg("x" * (n * MB)))
    big_case(refdb, work_db, tmp_path, "flat_int_array", lambda c: msg(r2.ans(evidence="[" + ",".join(["1"] * (n * MB // 2)) + "]")))
    big_case(refdb, work_db, tmp_path, "flat_float_array", lambda c: msg(r2.ans(evidence="[" + ",".join(["0.5"] * (n * MB // 8)) + "]")))
    big_case(refdb, work_db, tmp_path, "brackets_in_string_big", lambda c: msg(r2.ans(reason='"' + "[{" * (n * MB // 2) + '"')))
    big_case(refdb, work_db, tmp_path, "flat_args", lambda c: msg(None, [tc("get_entity", '{"entity_id": %d, "x": "%s"}' % (c.cands[0], "b" * (n * MB)))]), phase="tool")


# --------------------------------------------------------------------- memory: address-space limit
def test_rt3_mem(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    """The `std run` process under RLIMIT_AS; the endpoint sends a body larger than the limit allows
    for a copy-heavy decode. Expect `failed` + rc 1, not `done` with skipped values."""
    for as_mb, body_mb in ((1500, 150), (1200, 300)):
        tag = f"mem_{as_mb}_{body_mb}"
        healed = {"on": False}

        def script(c: Ctx, body_mb: int = body_mb) -> tuple[int, Any]:
            if not healed["on"] and c.job == 1 and c.last:
                return msg(r2.ans(reason='"' + "a" * (body_mb * MB) + '"'))
            return ok_reply(c)  # type: ignore[no-any-return]

        try:
            with Run(refdb, work_db, tmp_path / tag, script, n=3) as r:
                cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", "run", "--binding", str(r.world.binding_id), "--phase", "tier3"]
                limit = as_mb * MB
                done = subprocess.run(cmd, cwd=r.env.parent, env=child_env(), capture_output=True, text=True, timeout=1200,
                                      preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (limit, limit)))
                r.out = done.stdout + done.stderr
                report(tag, r, done)
        except Exception as exc:
            emit(f"3.{tag}.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")


# --------------------------------------------------------------------- unit: differential test of the depth check
def gen(rnd: random.Random, depth: int) -> Any:
    kind = rnd.random()
    if depth <= 0 or kind < 0.25:
        return rnd.choice([1, 0, -0.5, True, None, "x", '["]{', 'a"b', "\\", "\\\\", "]]]", '\\"[[', "😀"])
    if kind < 0.65:
        return [gen(rnd, depth - 1) for _ in range(rnd.randint(1, 2))]
    return {rnd.choice(["a", '"[', "\\", "{"]): gen(rnd, depth - 1) for _ in range(rnd.randint(1, 2))}


def real_depth(x: Any) -> int:
    if isinstance(x, list):
        return 1 + max([real_depth(i) for i in x] or [0])
    if isinstance(x, dict):
        return 1 + max([real_depth(i) for i in x.values()] or [0])
    return 0


def test_rt3_unit_depth_differential() -> None:
    from standard.match import tier3

    seed = int(os.environ.get("RT3_SEED", str(random.SystemRandom().randrange(10**9))))
    print(f"RT 3.unit.seed {seed}", flush=True)
    rnd = random.Random(seed)
    cap = tier3.MAX_DEPTH
    bad, checked, over = 0, 0, 0
    for _ in range(20000):
        doc = gen(rnd, rnd.choice([3, 10, cap - 1, cap, cap + 1, cap + 5]))
        for text in (json.dumps(doc), json.dumps(doc, ensure_ascii=False), json.dumps(doc, indent=1)):
            d = real_depth(json.loads(text))
            try:
                tier3._depth_ok(text)
                refused = False
            except ValueError:
                refused = True
            checked += 1
            over += d > cap
            if refused != (d > cap):
                bad += 1
                print(f"RT 3.unit.MISMATCH depth={d} refused={refused} text={text[:120]!r}", flush=True)
    emit("3.unit.depth", f"checked={checked} deeper_than_cap={over} mismatches={bad} cap={cap}")
    # `_loads`, `_clean`, `_answer` contracts on small hand cases
    for text in ["[1e999]", "[-1e999]", "[1E400]", "[NaN]", "[Infinity]", "[-Infinity]", "[" + "9" * 4301 + "]", "[0.1e-999]", "[-0]", "[-0.0]"]:
        try:
            out = tier3._loads(text)
            emit("3.unit.loads", f"{text[:24]!r} -> {out!r:.60}")
        except Exception as exc:
            emit("3.unit.loads", f"{text[:24]!r} -> {type(exc).__name__}: {str(exc)[:60]}")
    for s in ["😀", "\ud83d", "\ude00\ud83d", "a\x00b", "�"]:
        emit("3.unit.clean", f"{s!r} -> {tier3._clean(s)!r}")
    for text in ["[" * 64 + "]" * 64, "[" * 65 + "]" * 65, "{" * 65, '"' + "[" * 100 + '"']:
        try:
            tier3._loads(text)
            emit("3.unit.cap", f"depth text starting {text[:3]!r} len {len(text)} accepted")
        except Exception as exc:
            emit("3.unit.cap", f"len {len(text)} -> {type(exc).__name__}: {str(exc)[:60]}")
    # bytes input skips the depth check (json.loads accepts bytes)
    deep = b"[" * 3000 + b"]" * 3000
    try:
        tier3._loads(deep)
        emit("3.unit.bytes", "3000-deep bytes accepted")
    except Exception as exc:
        emit("3.unit.bytes", f"-> {type(exc).__name__}: {str(exc)[:60]}")
