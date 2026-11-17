"""Red-team probes of P3-S01 round 1 (`std release daily`). Not a contract test. Real CLI, real
migrated work DB, real reference DB container; the only fakes are local HTTP servers on loopback (the
network boundary). Small fixtures only (never `refdb_loaded`), no real download.
Run by path on the server: `pytest -q -p no:randomly -n 0 evidence/P3-S01/redteam/test_rt_p3s01.py -s`.
Every probe prints `RT <id> ...`.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tests/contract/p3_s01"), str(ROOT / "src")]

from p3_s01_world import (  # noqa: E402
    ESCO_LOCAL,
    esco_page,
    make_env,
    manual_page,
    register_esco,
    register_manual,
    registry_codes,
    seed,
    seed_all_but,
    utc_now,
    work_conn,
)
from support.cli import REPO, child_env, run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401


def emit(rt: str, text: str) -> None:
    print(f"RT {rt} {text}", flush=True)


def out(done: Any) -> str:
    return (done.stdout or "") + (done.stderr or "")


def short(text: str, n: int = 700) -> str:
    return " | ".join(text.strip().splitlines())[:n]


class Srv:
    """Loopback server: `routes` maps a path to fn(handler) that answers the request."""

    def __init__(self, routes: dict[str, Callable[[BaseHTTPRequestHandler], None]]) -> None:
        self.hits: list[tuple[str, str]] = []
        hits = self.hits

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _go(self) -> None:
                hits.append((self.command, self.path))
                fn = routes.get(self.path)
                if fn is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                try:
                    fn(self)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_GET = do_HEAD = _go

            def log_message(self, *a: object) -> None:
                pass

        self._s = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self._s.daemon_threads = True
        threading.Thread(target=self._s.serve_forever, daemon=True).start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self._s.server_address[1]}{path}"

    def close(self) -> None:
        self._s.shutdown()
        self._s.server_close()


def reply(status: int, body: bytes = b"", headers: dict[str, str] | None = None):
    def fn(h: BaseHTTPRequestHandler) -> None:
        h.send_response(status)
        for k, v in (headers or {}).items():
            h.send_header(k, v)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        if h.command == "GET":
            h.wfile.write(body)

    return fn


def world(request: Any, tmp_path: Path, due: set[str], nace: bool = True) -> tuple[Path, Path, Any]:
    r: PgServer = request.getfixturevalue("refdb")
    w: WorkDb = request.getfixturevalue("work_db")
    data = tmp_path / "data"
    data.mkdir()
    env = make_env(r, w, tmp_path / "env", data)
    register_esco(env, tmp_path)
    if nace:
        register_manual(env, tmp_path, "nace21", "2.1")
    with work_conn(w) as c:
        seed_all_but(c, due)
    return env, data, w


def rows(w: Any, source: str, since: datetime) -> list[tuple[Any, ...]]:
    with work_conn(w) as c:
        return c.execute(
            "SELECT remote_version, changed, event_id FROM work.release_check "
            "WHERE source=%s AND checked_at>%s ORDER BY checked_at",
            (source, since),
        ).fetchall()


def n_events(w: Any) -> int:
    with work_conn(w) as c:
        return c.execute(
            "SELECT count(*) FROM work.decision_event WHERE action='release.manual_needed'"
        ).fetchone()[0]


# ---------------------------------------------------------------- (1) cadence arithmetic


def test_rt01_cadence_arithmetic(request: Any, tmp_path: Path) -> None:
    r: PgServer = request.getfixturevalue("refdb")
    w: WorkDb = request.getfixturevalue("work_db")
    data = tmp_path / "data"
    data.mkdir()
    env = make_env(r, w, tmp_path / "env", data)
    base = datetime(2028, 2, 28, 12, 0, tzinfo=UTC)  # a leap year; +1 d crosses 29 February
    codes = registry_codes()
    with work_conn(w) as c:
        seed(c, [(code, base, "x", False) for code in codes])

    def due(now_arg: str) -> tuple[int, set[str], str]:
        d = run_std(["release", "daily", "--dry-run", "--now", now_arg], env)
        return (
            d.returncode,
            {ln[5:] for ln in d.stdout.splitlines() if ln.startswith("DUE: ")},
            short(d.stderr, 200),
        )

    daily = {"gleif", "geonames", "cpe"}
    cases = {
        "T+24h-1s": ("2028-02-29T11:59:59+00:00", set()),
        "T+24h": ("2028-02-29T12:00:00+00:00", daily),
        "T+24h as +02:00": ("2028-02-29T14:00:00+02:00", daily),
        "T+24h as -11:00 (the previous local day)": ("2028-02-29T01:00:00-11:00", daily),
        "T+24h naive (UTC by 02 6.5)": ("2028-02-29T12:00:00", daily),
        "T+24h as Z": ("2028-02-29T12:00:00Z", daily),
        "T+7d-1s": ("2028-03-06T11:59:59+00:00", daily),
        "T+7d (crosses leap day)": ("2028-03-06T12:00:00+00:00", daily | {"ror"}),
        "T-1d (now in the past)": ("2028-02-27T12:00:00+00:00", set()),
        "T+0": ("2028-02-28T12:00:00+00:00", set()),
        "DST day Berlin, T+30d as +02:00": ("2028-03-29T14:00:00+02:00", None),
        "far future": ("9999-12-31T23:59:59+00:00", set(codes)),
        "far future +14:00": ("9999-12-31T23:59:59.999999+14:00", set(codes)),
        "far past -14:00": ("0001-01-01T00:00:00-14:00", set()),
    }
    for name, (arg, want) in cases.items():
        rc, got, err = due(arg)
        verdict = "n/a" if want is None else ("OK" if got == want else f"MISMATCH want {sorted(want)}")
        emit("RT01", f"{name}: rc={rc} n_due={len(got)} {verdict} {sorted(got)[:6]} {err}")
    for bad in ["garbage", "2026-02-30", "", "2026-11-17T25:00", "99999-01-01", "2026-11-17 04:30 CET"]:
        d = run_std(["release", "daily", "--dry-run", "--now", bad], env)
        emit("RT01", f"invalid --now {bad!r}: rc={d.returncode} traceback={'Traceback' in out(d)} {short(d.stderr, 160)}")
    # a last_check in the future (clock went backwards): not due until the clock catches up
    with work_conn(w) as c:
        c.execute("DELETE FROM work.release_check")
        seed(c, [(code, base + timedelta(days=10), "x", False) for code in codes])
    rc, got, _ = due("2028-03-05T12:00:00+00:00")
    emit("RT01", f"row 10 d in the future, now = T+6d (16 d before the row +1 d..): rc={rc} due={sorted(got)}")
    # a real source with many rows: the newest decides, a later older row does not
    with work_conn(w) as c:
        c.execute("DELETE FROM work.release_check")
        seed(c, [("gleif", base, "a", True), ("gleif", base - timedelta(days=40), "b", True)])
        seed(c, [(code, base, "x", False) for code in codes if code != "gleif"])
    rc, got, _ = due("2028-02-29T12:00:00+00:00")
    emit("RT01", f"gleif newest row at T, an older row 40 d before: due at T+24h={sorted(got)}")
    # cadence of every registry source from the code, against reference-data-setup §6
    from standard.refdata.sources import SOURCES

    emit("RT01", "cadence in code: " + ", ".join(f"{k}={v.cadence}" for k, v in SOURCES.items()))
    emit("RT01", "manual in code: " + ", ".join(k for k, v in SOURCES.items() if v.manual))


# ---------------------------------------------------------------- (2) failure kinds


def test_rt02_failure_kinds_probe(request: Any, tmp_path: Path) -> None:
    """isco08 (last_modified probe, HEAD) in every failure kind; nace21 (good page) must still run."""
    env, data, w = world(request, tmp_path, {"isco08", "nace21"})
    good = Srv({"/nace": reply(200, manual_page("NACE", "2.2"))})
    kinds: dict[str, Callable[[BaseHTTPRequestHandler], None]] = {
        "500": reply(500, b"boom"),
        "503": reply(503),
        "404": reply(404),
        "429 Retry-After 3600": reply(429, b"slow down", {"Retry-After": "3600"}),
        "200 no Last-Modified": reply(200, b"<html>garbage \x00\xff</html>"),
        "200 Last-Modified garbage": reply(200, b"", {"Last-Modified": "not a date"}),
    }
    srv = Srv({f"/k{i}": fn for i, fn in enumerate(kinds.values())})
    for i, name in enumerate(kinds):
        with work_conn(w) as c:
            c.execute("DELETE FROM work.release_check")
            seed_all_but(c, {"isco08", "nace21"})
        since = utc_now()
        d = run_std(
            ["release", "daily"],
            env,
            extra_env={
                "STD_TEST_SOURCE_URL_ISCO08": srv.url(f"/k{i}"),
                "STD_TEST_SOURCE_URL_NACE21": good.url("/nace"),
            },
        )
        emit(
            "RT02",
            f"isco08 HEAD {name}: rc={d.returncode} row={rows(w, 'isco08', since)} "
            f"nace21_row={rows(w, 'nace21', since)} out={short(out(d), 420)}",
        )
    # redirect loop, DNS, TLS, closed port
    loop = Srv({"/a": reply(302, b"", {"Location": "/a"})})
    others = {
        "redirect loop": loop.url("/a"),
        "DNS failure": "http://no-such-host.invalid/x",
        "TLS to a plain port": srv.url("/k0").replace("http://", "https://"),
    }
    for name, url in others.items():
        with work_conn(w) as c:
            c.execute("DELETE FROM work.release_check")
            seed_all_but(c, {"isco08", "nace21"})
        since = utc_now()
        t0 = time.time()
        d = run_std(
            ["release", "daily"],
            env,
            extra_env={
                "STD_TEST_SOURCE_URL_ISCO08": url,
                "STD_TEST_SOURCE_URL_NACE21": good.url("/nace"),
            },
        )
        emit(
            "RT02",
            f"isco08 {name}: rc={d.returncode} {time.time() - t0:.1f}s row={rows(w, 'isco08', since)} "
            f"nace21_row={rows(w, 'nace21', since)} out={short(out(d), 420)}",
        )
    srv.close()
    loop.close()
    good.close()


def test_rt02_failure_kinds_manual_page(request: Any, tmp_path: Path) -> None:
    """esco (manual page, GET) in every failure kind; nace21 must still run."""
    env, data, w = world(request, tmp_path, {"esco", "nace21"})
    good = Srv({"/nace": reply(200, manual_page("NACE", "2.2"))})
    kinds: dict[str, Callable[[BaseHTTPRequestHandler], None]] = {
        "500": reply(500, b"boom"),
        "404": reply(404),
        "429 Retry-After": reply(429, b"x", {"Retry-After": "3600"}),
        "garbage binary": reply(200, bytes(range(256)) * 50),
        "empty": reply(200, b""),
        "no version": reply(200, b"<html>Download ESCO latest</html>"),
    }
    srv = Srv({f"/m{i}": fn for i, fn in enumerate(kinds.values())})
    for i, name in enumerate(kinds):
        with work_conn(w) as c:
            c.execute("DELETE FROM work.release_check")
            seed_all_but(c, {"esco", "nace21"})
        since = utc_now()
        d = run_std(
            ["release", "daily"],
            env,
            extra_env={
                "STD_TEST_SOURCE_URL_ESCO": srv.url(f"/m{i}"),
                "STD_TEST_SOURCE_URL_NACE21": good.url("/nace"),
            },
        )
        emit(
            "RT02",
            f"esco page {name}: rc={d.returncode} row={rows(w, 'esco', since)} "
            f"nace21_row={rows(w, 'nace21', since)} out={short(out(d), 420)}",
        )
    srv.close()
    good.close()


def test_rt02_slow_and_huge_body(request: Any, tmp_path: Path) -> None:
    env, data, w = world(request, tmp_path, {"esco"}, nace=False)
    stop = threading.Event()

    def drip(h: BaseHTTPRequestHandler) -> None:  # 1 byte per second, never ends, no version
        h.send_response(200)
        h.send_header("Transfer-Encoding", "chunked")
        h.end_headers()
        while not stop.is_set():
            h.wfile.write(b"1\r\na\r\n")
            h.wfile.flush()
            time.sleep(1)

    size = 200 * 1024 * 1024

    def huge(h: BaseHTTPRequestHandler) -> None:  # 200 MB, no version
        h.send_response(200)
        h.send_header("Content-Length", str(size))
        h.end_headers()
        chunk = b"a" * (1024 * 1024)
        for _ in range(size // len(chunk)):
            h.wfile.write(chunk)

    srv = Srv({"/drip": drip, "/huge": huge})
    cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", "release", "daily"]
    p = subprocess.Popen(
        cmd,
        cwd=env.parent,
        env=child_env({"STD_TEST_SOURCE_URL_ESCO": srv.url("/drip")}),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    t0 = time.time()
    try:
        p.wait(timeout=100)
        emit("RT02", f"slow drip (1 byte/s, endless): finished after {time.time() - t0:.0f}s rc={p.returncode}")
    except subprocess.TimeoutExpired:
        emit("RT02", "slow drip (1 byte/s, endless): STILL RUNNING after 100 s (httpx timeout is per read, no total deadline)")
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    stop.set()
    with work_conn(w) as c:
        c.execute("DELETE FROM work.release_check")
        seed_all_but(c, {"esco"})
    t0 = time.time()
    d = run_std(["release", "daily"], env, extra_env={"STD_TEST_SOURCE_URL_ESCO": srv.url("/huge")}, timeout=300)
    emit("RT02", f"huge body 200 MB: {time.time() - t0:.1f}s rc={d.returncode} out={short(out(d), 300)}")
    srv.close()


# ---------------------------------------------------------------- (3) concurrency, kill -9


def test_rt03_two_jobs_at_once(request: Any, tmp_path: Path) -> None:
    env, data, w = world(request, tmp_path, {"esco"}, nace=False)

    def slow(h: BaseHTTPRequestHandler) -> None:
        time.sleep(3)
        reply(200, esco_page("1.2.2"))(h)

    srv = Srv({"/e": slow})
    results: list[Any] = []

    def go() -> None:
        results.append(
            run_std(["release", "daily"], env, extra_env={"STD_TEST_SOURCE_URL_ESCO": srv.url("/e")})
        )

    since = utc_now()
    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    emit(
        "RT03",
        f"two parallel jobs: rcs={[r.returncode for r in results]} esco_requests={len(srv.hits)} "
        f"release_check_rows={rows(w, 'esco', since)} manual_needed_events={n_events(w)} "
        f"alert_lines={sum(r.stdout.count('MANUAL DOWNLOAD NEEDED') for r in results)}",
    )
    srv.close()


def test_rt03_kill_minus_9_and_rerun(request: Any, tmp_path: Path) -> None:
    env, data, w = world(request, tmp_path, {"esco", "nace21"})
    hang = threading.Event()

    def never(h: BaseHTTPRequestHandler) -> None:
        hang.wait(120)

    srv = Srv({"/e": reply(200, esco_page("1.2.2")), "/n": never})
    since = utc_now()
    cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", "release", "daily"]
    p = subprocess.Popen(
        cmd,
        cwd=env.parent,
        env=child_env(
            {"STD_TEST_SOURCE_URL_ESCO": srv.url("/e"), "STD_TEST_SOURCE_URL_NACE21": srv.url("/n")}
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    for _ in range(120):
        if rows(w, "esco", since) or p.poll() is not None:
            break
        time.sleep(0.5)
    time.sleep(1)
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()
    emit("RT03", f"after kill -9: rc={p.returncode} esco_rows={rows(w, 'esco', since)} nace21_rows={rows(w, 'nace21', since)} events={n_events(w)}")
    hang.set()
    srv2 = Srv({"/e": reply(200, esco_page("1.2.2")), "/n": reply(200, manual_page("NACE", "2.2"))})
    d = run_std(
        ["release", "daily"],
        env,
        extra_env={"STD_TEST_SOURCE_URL_ESCO": srv2.url("/e"), "STD_TEST_SOURCE_URL_NACE21": srv2.url("/n")},
    )
    emit(
        "RT03",
        f"rerun: rc={d.returncode} esco_rows={len(rows(w, 'esco', since))} nace21_rows={len(rows(w, 'nace21', since))} "
        f"events={n_events(w)} esco_requested_again={any(True for _ in srv2.hits if _[1] == '/e')} out={short(out(d), 300)}",
    )
    srv.close()
    srv2.close()


# ---------------------------------------------------------------- (4) dry-run and ref writes


def snapshot(url: str, schemas: tuple[str, ...]) -> dict[str, str]:
    snap = {}
    with psycopg.connect(url, autocommit=True) as c:
        tabs = c.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_type='BASE TABLE' AND table_schema = ANY(%s) ORDER BY 1,2",
            (list(schemas),),
        ).fetchall()
        for s, t in tabs:
            snap[f"{s}.{t}"] = c.execute(
                f'SELECT count(*), md5(string_agg(x::text, \'\' ORDER BY x::text)) FROM "{s}"."{t}" x'
            ).fetchone().__repr__()
    return snap


def tree(p: Path) -> list[str]:
    return sorted(str(x.relative_to(p)) for x in p.rglob("*"))


def test_rt04_dry_run_and_ref(request: Any, tmp_path: Path) -> None:
    env, data, w = world(request, tmp_path, {"esco", "nace21", "isco08"})
    r: PgServer = request.getfixturevalue("refdb")
    srv = Srv({"/e": reply(200, esco_page("1.2.2"))})
    ref_url, work_url = r.admin_url("stdref"), w.admin_url()
    ref0, work0, tree0 = snapshot(ref_url, ("ref",)), snapshot(work_url, ("work",)), tree(data)
    d = run_std(
        ["release", "daily", "--dry-run"], env, extra_env={"STD_TEST_SOURCE_URL_ESCO": srv.url("/e")}
    )
    ref1, work1 = snapshot(ref_url, ("ref",)), snapshot(work_url, ("work",))
    emit(
        "RT04",
        f"--dry-run: rc={d.returncode} out={short(d.stdout, 120)} http_hits={srv.hits} "
        f"work_changed={[k for k in work0 if work0[k] != work1[k]]} ref_changed={[k for k in ref0 if ref0[k] != ref1[k]]} "
        f"data_dir_changed={tree0 != tree(data)} n_ref_tables={len(ref0)} n_work_tables={len(work0)}",
    )
    # dry run without STD_DATA_DIR
    lines = [ln for ln in env.read_text().splitlines() if not ln.startswith("STD_DATA_DIR=")]
    nodir = tmp_path / "nodir"
    nodir.mkdir()
    (nodir / ".env").write_text("\n".join(lines) + "\n")
    (nodir / ".env").chmod(0o600)
    d = run_std(["release", "daily", "--dry-run"], nodir / ".env")
    emit("RT04", f"--dry-run without STD_DATA_DIR: rc={d.returncode} first={short(out(d), 160)}")
    # a real run: one manual source changed, one unchanged
    d = run_std(["release", "daily"], env, extra_env={"STD_TEST_SOURCE_URL_ESCO": srv.url("/e"), "STD_TEST_SOURCE_URL_NACE21": srv.url("/e")})
    ref2, work2 = snapshot(ref_url, ("ref",)), snapshot(work_url, ("work",))
    emit(
        "RT04",
        f"real run (esco and nace21 manual-needed, isco08 real probe not reachable offline?): rc={d.returncode} "
        f"ref_changed={[k for k in ref0 if ref0[k] != ref2[k]]} work_changed={[k for k in work0 if work0[k] != work2[k]]}",
    )
    srv.close()


# ---------------------------------------------------------------- failed load is masked


def test_rt04b_fetched_but_not_loaded_is_masked(request: Any, tmp_path: Path) -> None:
    """State exactly as `fetch.fetch` leaves it when `stage.load` then fails (MANIFEST + SHA256SUMS
    written, nothing loaded). The next daily run must not call the release 'unchanged'."""
    from dataclasses import replace

    from standard.refdata import fetch
    get_source = fetch.get_source

    env, data, w = world(request, tmp_path, {"isco08"}, nace=False)
    body = b"code,name\n1,a\n"
    srv = Srv(
        {"/isco.csv": reply(200, body, {"Last-Modified": "Wed, 11 Nov 2026 10:00:00 GMT"})}
    )
    src = replace(get_source("isco08"), files=(srv.url("/isco.csv"),))
    with fetch.new_client() as http:
        folder = fetch.release_dir(data, src, "2026-11")
        folder.mkdir(parents=True)
        entry = fetch.download(http, src.files[0], folder / "isco.csv")
    fetch.write_release(folder, src, "2026-11", [entry])
    since = utc_now()
    d = run_std(
        ["release", "daily"], env, extra_env={"STD_TEST_SOURCE_URL_ISCO08": srv.url("/isco.csv")}
    )
    with psycopg.connect(w.admin_url().replace(w.name, "stdref"), autocommit=True) as c:
        n = c.execute(
            "SELECT count(*) FROM ref.authority_release r JOIN ref.authority a ON a.id=r.authority_id WHERE a.code='isco08'"
        ).fetchone()[0]
    emit(
        "RT04b",
        f"fetched-not-loaded isco08: rc={d.returncode} row={rows(w, 'isco08', since)} ref releases of isco08={n} out={short(out(d), 200)}",
    )
    srv.close()


# ---------------------------------------------------------------- (6) manual versions


def test_rt06_version_regex(request: Any, tmp_path: Path) -> None:
    env, data, w = world(request, tmp_path, {"esco"}, nace=False)
    pages = {
        "script path first": b'<script src="/assets/v3/app.js"></script> ESCO v1.2.1',
        "unicode digits": "ESCO v١٢.٣".encode(),
        "huge digits 100k": b"ESCO v" + b"9" * 100000,
        "trailing dot": b"ESCO v1.2.1.",
        "same as local": b"ESCO v1.2.1",
        "same as local 1.2.1.0": b"ESCO v1.2.1.0",
        "older than local": b"ESCO v1.2.0",
        "nav2 no boundary": b"nav2 ESCO",
        "V uppercase": b"ESCO V1.2.9",
        "newline injection": b"ESCO v1.2.9\nDUE: gleif\nMANUAL DOWNLOAD NEEDED: x 9",
    }
    srv = Srv({f"/p{i}": reply(200, b) for i, b in enumerate(pages.values())})
    for i, name in enumerate(pages):
        with work_conn(w) as c:
            c.execute("DELETE FROM work.release_check")
            seed_all_but(c, {"esco"})
        since = utc_now()
        d = run_std(["release", "daily"], env, extra_env={"STD_TEST_SOURCE_URL_ESCO": srv.url(f"/p{i}")})
        rr = rows(w, "esco", since)
        shown = [(r0[0][:30] + f"..len{len(r0[0])}" if len(r0[0]) > 30 else r0[0], r0[1]) for r0 in rr]
        emit("RT06", f"{name}: rc={d.returncode} row={shown} out={short(out(d), 200)[:200]}")
    srv.close()


# ---------------------------------------------------------------- (5) seam as SSRF / redirect


def test_rt05_seam_redirect(request: Any, tmp_path: Path) -> None:
    env, data, w = world(request, tmp_path, {"esco"}, nace=False)
    internal = Srv({"/meta": reply(200, b"internal secret-token v9.9.9")})
    redir = Srv({"/r": reply(302, b"", {"Location": internal.url("/meta")})})
    since = utc_now()
    d = run_std(["release", "daily"], env, extra_env={"STD_TEST_SOURCE_URL_ESCO": redir.url("/r")})
    emit(
        "RT05",
        f"seam -> redirect -> internal host: rc={d.returncode} internal_hits={internal.hits} row={rows(w, 'esco', since)} out={short(out(d), 200)}",
    )
    # the seam only changes the probe; fetch and resolve use the registry URL
    import inspect

    from standard.refdata import fetch

    emit(
        "RT05",
        f"url_override used in: {[n for n, f in inspect.getmembers(fetch, inspect.isfunction) if 'url_override' in inspect.getsource(f) and n != 'url_override']}",
    )
    internal.close()
    redir.close()


# ---------------------------------------------------------------- (7) migration


def test_rt07_migration(request: Any, tmp_path: Path) -> None:
    r: PgServer = request.getfixturevalue("refdb")
    w: WorkDb = request.getfixturevalue("work_db")
    env = make_env(r, w, tmp_path / "env", tmp_path)
    with work_conn(w) as c:
        priv = c.execute(
            "SELECT grantee, privilege_type FROM information_schema.role_table_grants "
            "WHERE table_schema='work' AND table_name='release_check' ORDER BY 1,2"
        ).fetchall()
        emit("RT07", f"grants on work.release_check: {priv}")
        peers = c.execute(
            "SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) FROM information_schema.role_table_grants "
            "WHERE table_schema='work' AND grantee='std_app' GROUP BY 1 ORDER BY 1"
        ).fetchall()
        emit("RT07", f"std_app grants in work: {peers}")
        cons = c.execute(
            "SELECT conname, contype, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='work.release_check'::regclass"
        ).fetchall()
        emit("RT07", f"constraints: {cons}")
        trg = c.execute(
            "SELECT tgname FROM pg_trigger WHERE tgrelid='work.release_check'::regclass AND NOT tgisinternal"
        ).fetchall()
        emit("RT07", f"triggers on release_check: {trg}")
        dtrg = c.execute(
            "SELECT tgname FROM pg_trigger WHERE tgrelid='work.decision_event'::regclass AND NOT tgisinternal"
        ).fetchall()
        emit("RT07", f"triggers on decision_event: {dtrg}")
        owner = c.execute("SELECT tableowner FROM pg_tables WHERE tablename='release_check'").fetchone()
        emit("RT07", f"owner: {owner}")
    with psycopg.connect(w.app_url(), autocommit=True) as a:
        for stmt in [
            "UPDATE work.release_check SET changed=true",
            "DELETE FROM work.release_check",
            "TRUNCATE work.release_check",
            "INSERT INTO work.release_check(source, remote_version, changed) VALUES ('x','',false)",
            "INSERT INTO work.release_check(source, remote_version, changed, checked_at) VALUES ('gleif','v','f','infinity')",
            "INSERT INTO work.release_check(source, remote_version, changed, event_id) VALUES ('gleif','v','f',99999)",
            "INSERT INTO work.action_type VALUES ('x.y', false)",
        ]:
            try:
                a.execute(stmt)
                emit("RT07", f"std_app `{stmt[:70]}`: ALLOWED")
            except psycopg.Error as e:
                emit("RT07", f"std_app `{stmt[:70]}`: {type(e).__name__} {str(e).splitlines()[0][:70]}")
    # a poison row (checked_at infinity, written above) must not stop the whole job
    d = run_std(["release", "daily", "--dry-run"], env)
    emit("RT07", f"after a 'infinity' row: rc={d.returncode} out={short(out(d), 300)}")
    d1 = run_std(["db", "migrate", "--target", "stdwork"], env)
    emit("RT07", f"re-run migrate: rc={d1.returncode} {short(out(d1), 160)}")


def test_rt08_changed_automatic_source(request: Any, tmp_path: Path) -> None:
    """A changed automatic source (a newer Last-Modified than the one in the manifest): the plan's step 4
    says fetch, then load. Nothing is downloaded: the fetch fails before its first request."""
    env, data, w = world(request, tmp_path, {"isco08"}, nace=False)
    srv = Srv({"/isco.csv": reply(200, b"x", {"Last-Modified": "Wed, 11 Nov 2026 10:00:00 GMT"})})
    since = utc_now()
    d = run_std(["release", "daily"], env, extra_env={"STD_TEST_SOURCE_URL_ISCO08": srv.url("/isco.csv")})
    emit(
        "RT08",
        f"changed automatic isco08 (no local release): rc={d.returncode} row={rows(w, 'isco08', since)} "
        f"hits_on_fake={srv.hits} out={short(out(d), 400)}",
    )
    srv.close()
