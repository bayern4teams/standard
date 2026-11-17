"""Red-team probes of P3-S01 round 2 (`std release daily`, fix commits 1c131ba and c694ad1). Not a
contract test. Real CLI, a real migrated work DB and a fresh stdref DB per test on the test server,
local loopback HTTP servers only (the network boundary), small fixtures, never `refdb_loaded`.
Run by path on the server: `pytest -q -p no:randomly -n 0 evidence/P3-S01/redteam/test_rt2_p3s01.py -s`.
Every probe prints `RT2 <id> ...`.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import psycopg
import pytest

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tests/contract/p3_s01"), str(ROOT / "src")]

from contract.p0_s07.p0_s07_refdata import fresh_stdref  # noqa: E402
from p3_s01_world import registry_codes, seed, utc_now, work_conn  # noqa: E402
from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401
from test_p3_s01_fix1 import HEADER, ROWS, isco_file  # noqa: E402

PATH = "/ISCO-08%20EN.csv"
MOD = "Wed, 11 Nov 2026 10:00:00 GMT"
PSL = (
    b"// ===BEGIN ICANN DOMAINS===\ncom\norg\n// ===END ICANN DOMAINS===\n"
    b"// ===BEGIN PRIVATE DOMAINS===\nblogspot.com\n// ===END PRIVATE DOMAINS===\n"
)


def emit(rt: str, text: str) -> None:
    print(f"RT2 {rt} {text}", flush=True)


def out(done: Any) -> str:
    return (done.stdout or "") + (done.stderr or "")


def short(text: str, n: int = 500) -> str:
    return " | ".join(text.strip().splitlines())[:n]


def failed_lines(done: Any) -> str:
    return short("\n".join(ln for ln in out(done).splitlines() if "FAIL" in ln or "failed" in ln), 600)


def send(h: BaseHTTPRequestHandler, status: int, headers: dict[str, str] | None = None,
         body: bytes = b"", declare: int | None = None, cut: int | None = None) -> None:
    h.send_response(status)
    for k, v in (headers or {}).items():
        h.send_header(k, v)
    h.send_header("Content-Length", str(len(body) if declare is None else declare))
    h.end_headers()
    if h.command == "HEAD":
        return
    h.wfile.write(body if cut is None else body[:cut])
    h.wfile.flush()
    if cut is not None:
        h.close_connection = True


class Srv:
    """Loopback server; `fn(handler, n)` answers, n = 1-based count of the request on its path+method."""

    def __init__(self, fn: Callable[[BaseHTTPRequestHandler, int], None]) -> None:
        self.hits: list[tuple[str, str]] = []
        hits = self.hits

        class H(BaseHTTPRequestHandler):
            def _go(self) -> None:
                hits.append((self.command, self.path))
                n = sum(1 for m, p in hits if (m, p) == (self.command, self.path))
                try:
                    fn(self, n)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_GET = do_HEAD = _go

            def log_message(self, *a: object) -> None:
                pass

        self._s = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self._s.daemon_threads = True
        threading.Thread(target=self._s.serve_forever, daemon=True).start()

    def url(self, path: str = "") -> str:
        return f"http://127.0.0.1:{self._s.server_address[1]}{path}"

    def count(self, method: str, path: str | None = None) -> int:
        return sum(1 for m, p in self.hits if m == method and (path is None or p == path))

    def close(self) -> None:
        self._s.shutdown()
        self._s.server_close()


@pytest.fixture
def w(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> Iterator[SimpleNamespace]:
    data = tmp_path / "data"
    data.mkdir()
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_admin):
        yield SimpleNamespace(env=env, data=data, work=work_db, ref=ref_admin, tmp=tmp_path)


def due(w: SimpleNamespace, codes: set[str]) -> None:
    now = utc_now()
    with work_conn(w.work) as c:
        c.execute("DELETE FROM work.release_check")
        seed(c, [(code, now - timedelta(days=400 if code in codes else 0, minutes=1), "-", False)
                 for code in registry_codes()])


def go(w: SimpleNamespace, extra: dict[str, str], args: list[str] | None = None) -> Any:
    return run_std(["release", "daily", *(args or [])], w.env, extra_env=extra, timeout=600)


def rows(w: SimpleNamespace, source: str, since: Any) -> list[Any]:
    with work_conn(w.work) as c:
        return c.execute(
            "SELECT remote_version, changed, event_id FROM work.release_check "
            "WHERE source=%s AND checked_at>%s ORDER BY checked_at", (source, since)).fetchall()


def rels(w: SimpleNamespace, authority: str) -> list[Any]:
    with psycopg.connect(w.ref, autocommit=True) as c:
        return c.execute(
            "SELECT r.version, r.status::text FROM ref.authority_release r JOIN ref.authority a "
            "ON a.authority_id=r.authority_id WHERE a.code=%s ORDER BY r.release_id", (authority,)
        ).fetchall()


def events(w: SimpleNamespace, action: str) -> int:
    with work_conn(w.work) as c:
        return c.execute("SELECT count(*) FROM work.decision_event WHERE action=%s", (action,)
                         ).fetchone()[0]


def folder_state(w: SimpleNamespace, source: str) -> list[str]:
    base = w.data / "releases" / source
    return sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file()) if base.exists() else []


GOOD = isco_file()


def isco_server(head: Callable[[BaseHTTPRequestHandler, int], None],
                get: Callable[[BaseHTTPRequestHandler, int], None]) -> Srv:
    def fn(h: BaseHTTPRequestHandler, n: int) -> None:
        (head if h.command == "HEAD" else get)(h, n)

    return Srv(fn)


def ok_head(h: BaseHTTPRequestHandler, n: int) -> None:
    send(h, 200, {"Last-Modified": MOD}, GOOD)


def ok_get(h: BaseHTTPRequestHandler, n: int) -> None:
    send(h, 200, {"Last-Modified": MOD}, GOOD)


# ------------------------------------------------------------------ A: HTTP statuses on the probe

PROBE_CASES: dict[str, Callable[[BaseHTTPRequestHandler, int], None]] = {
    "HEAD 301 to /g (200 with Last-Modified), GET 200": lambda h, n: (
        send(h, 301, {"Location": "/g"}) if h.path == PATH else send(h, 200, {"Last-Modified": MOD}, GOOD)),
    "HEAD 302 loop": lambda h, n: send(h, 302, {"Location": PATH}),
    "HEAD 304": lambda h, n: send(h, 304),
    "HEAD 401": lambda h, n: send(h, 401),
    "HEAD 403": lambda h, n: send(h, 403),
    "HEAD 410": lambda h, n: send(h, 410),
    "HEAD 405 and GET 200 with Last-Modified": lambda h, n: (
        send(h, 405, {"Allow": "GET"}) if h.command == "HEAD" else send(h, 200, {"Last-Modified": MOD}, GOOD)),
    "HEAD 200 without Last-Modified (GET works)": lambda h, n: send(h, 200, {}, GOOD),
}


@pytest.mark.parametrize("name", list(PROBE_CASES))
def test_rt2_probe_status(name: str, w: SimpleNamespace) -> None:
    due(w, {"isco08"})
    srv = Srv(PROBE_CASES[name])
    since = utc_now()
    t0 = time.time()
    try:
        r1 = go(w, {"STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH)})
        h1 = list(srv.hits)
        dry = go(w, {}, ["--dry-run"])
    finally:
        srv.close()
    emit("RT21", f"{name}: rc={r1.returncode} {time.time()-t0:.1f}s rows={rows(w,'isco08',since)} "
         f"rels={rels(w,'isco08')} files={folder_state(w,'isco08')} hits={h1} "
         f"still_due={'DUE: isco08' in dry.stdout} fail=[{failed_lines(r1)}] summary=[{short(r1.stdout,200)}]")


# ------------------------------------------------------------------ B: HTTP statuses on the download

def dl_case(name: str) -> Callable[[BaseHTTPRequestHandler, int], None]:
    def fn(h: BaseHTTPRequestHandler, n: int) -> None:
        if h.command == "HEAD":
            return ok_head(h, n)
        if name == "GET 301 to /g (200)":
            return send(h, 301, {"Location": "/g"}) if h.path == PATH else ok_get(h, n)
        if name.startswith("GET 4") or name == "GET 304" or name.startswith("GET 5"):
            return send(h, int(name.split()[1]), {"Last-Modified": MOD})
        if name == "GET cut after 100 bytes, always":
            return send(h, 200, {"Last-Modified": MOD, "ETag": '"e1"'}, GOOD, cut=100)
        if name == "GET cut first time, then Range honoured":
            rng = h.headers.get("Range")
            if n == 1:
                return send(h, 200, {"Last-Modified": MOD, "ETag": '"e1"'}, GOOD, cut=100)
            start = int(rng.split("=")[1].rstrip("-")) if rng else 0
            part = GOOD[start:]
            return send(h, 206 if rng else 200, {"Last-Modified": MOD, "ETag": '"e1"',
                        **({"Content-Range": f"bytes {start}-{len(GOOD)-1}/{len(GOOD)}"} if rng else {})}, part)
        raise AssertionError(name)

    return fn


DL = ["GET 301 to /g (200)", "GET 403", "GET 404", "GET 410", "GET 304", "GET 503",
      "GET cut after 100 bytes, always", "GET cut first time, then Range honoured"]


@pytest.mark.parametrize("name", DL)
def test_rt2_download_status(name: str, w: SimpleNamespace) -> None:
    due(w, {"isco08"})
    srv = Srv(dl_case(name))
    since = utc_now()
    t0 = time.time()
    try:
        r1 = go(w, {"STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH)})
        g1 = srv.count("GET")
        t1 = time.time() - t0
        due(w, {"isco08"}) if rows(w, "isco08", since) else None
        r2 = go(w, {"STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH)})
        g2 = srv.count("GET")
    finally:
        srv.close()
    emit("RT22", f"{name}: run1 rc={r1.returncode} {t1:.0f}s GETs={g1} | run2 rc={r2.returncode} GETs_total={g2} "
         f"rows={rows(w,'isco08',since)} rels={rels(w,'isco08')} files={folder_state(w,'isco08')} "
         f"fail1=[{failed_lines(r1)[:300]}]")


# ------------------------------------------------------------------ C: client reuse across sources

def test_rt2_shared_client_not_poisoned(w: SimpleNamespace) -> None:
    """esco (manual, page cut mid-body), isco08 (GET 403) and psl (good) in one run, one shared client."""
    due(w, {"esco", "isco08", "psl"})

    def fn(h: BaseHTTPRequestHandler, n: int) -> None:
        if h.path == "/esco":
            return send(h, 200, {}, b"ESCO v1.2.9 " + b"x" * 5000, cut=300)
        if h.path == PATH:
            return ok_head(h, n) if h.command == "HEAD" else send(h, 403)
        if h.path == "/public_suffix_list.dat":
            return send(h, 200, {"ETag": '"p1"'}, PSL)
        send(h, 404)

    srv = Srv(fn)
    since = utc_now()
    try:
        r = go(w, {"STD_TEST_SOURCE_URL_ESCO": srv.url("/esco"), "STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH),
                   "STD_TEST_SOURCE_URL_PSL": srv.url("/public_suffix_list.dat")})
        r2 = go(w, {"STD_TEST_SOURCE_URL_ESCO": srv.url("/esco"), "STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH),
                    "STD_TEST_SOURCE_URL_PSL": srv.url("/public_suffix_list.dat")})
    finally:
        srv.close()
    emit("RT23", f"run1 rc={r.returncode} psl_rows={rows(w,'psl',since)} psl_rels={rels(w,'psl')} "
         f"esco_rows={rows(w,'esco',since)} isco_rows={rows(w,'isco08',since)} fail=[{failed_lines(r)}]")
    emit("RT23", f"run2 rc={r2.returncode} (psl not due again) fail=[{failed_lines(r2)}] hits={srv.hits}")


# ------------------------------------------------------------------ D: GLEIF through the job

def test_rt2_gleif_through_job(w: SimpleNamespace) -> None:
    due(w, {"gleif"})

    def fn(h: BaseHTTPRequestHandler, n: int) -> None:
        base = f"http://127.0.0.1:{h.server.server_address[1]}"
        if h.path == "/api":
            body = (
                '{"data":{"publish_date":"2026-11-16 00:00:00","lei2":{"full_file":{"csv":{"url":"'
                + base + '/lei2.csv"}}},"rr":{"full_file":{"csv":{"url":"' + base + '/rr.csv"}}}}}'
            ).encode()
            return send(h, 200, {"Content-Type": "application/json"}, body)
        if h.path in ("/lei2.csv", "/rr.csv"):
            return send(h, 200, {"Last-Modified": MOD}, b"LEI,x\n")
        send(h, 404)

    srv = Srv(fn)
    since = utc_now()
    extra = {"STD_TEST_SOURCE_URL_GLEIF": srv.url("/api")}
    try:
        r = go(w, extra)
        cli = run_std(["refdata", "fetch", "--source", "gleif"], w.env, extra_env=extra)
    finally:
        srv.close()
    emit("RT24", f"daily gleif: rc={r.returncode} rows={rows(w,'gleif',since)} files={folder_state(w,'gleif')} "
         f"fail=[{failed_lines(r)}]")
    emit("RT24", f"`std refdata fetch --source gleif` (same seam): rc={cli.returncode} out=[{short(out(cli),300)}] "
         f"files={folder_state(w,'gleif')}")


# ------------------------------------------------------------------ E: fetched but not active

def psl_server() -> Srv:
    return Srv(lambda h, n: send(h, 200, {"ETag": '"p1"'}, PSL) if h.path == "/public_suffix_list.dat" else send(h, 404))


def test_rt2_validated_and_superseded_and_rejected(w: SimpleNamespace) -> None:
    """Two older releases (the 2nd stays `validated`), then the daily job on an unchanged source."""
    srv = psl_server()
    extra = {"STD_TEST_SOURCE_URL_PSL": srv.url("/public_suffix_list.dat")}
    try:
        for v in ("2026-11-10", "2026-11-12"):
            f = run_std(["refdata", "fetch", "--source", "psl", "--version", v], w.env, extra_env=extra)
            ld = run_std(["refdata", "load", "--source", "psl", "--version", v], w.env, extra_env=extra)
            emit("RT25", f"setup psl {v}: fetch rc={f.returncode} load rc={ld.returncode} [{short(out(ld),200)}]")
        emit("RT25", f"before: rels={rels(w,'psl')} files={folder_state(w,'psl')}")
        g0, e0 = srv.count("GET"), events(w, "release.stage")
        # (a) the latest release is `validated` and the remote is unchanged (same ETag)
        due(w, {"psl"})
        since = utc_now()
        r = go(w, extra)
        emit("RT25", f"(a) validated, unchanged remote: rc={r.returncode} new GETs={srv.count('GET')-g0} "
             f"row={rows(w,'psl',since)} rels={rels(w,'psl')} files={folder_state(w,'psl')} "
             f"release.stage events +{events(w,'release.stage')-e0} fail=[{failed_lines(r)}]")
        # (b) same day again
        g1, e1 = srv.count("GET"), events(w, "release.stage")
        due(w, {"psl"})
        r = go(w, extra)
        emit("RT25", f"(b) same day again: rc={r.returncode} new GETs={srv.count('GET')-g1} "
             f"rels={rels(w,'psl')} release.stage events +{events(w,'release.stage')-e1}")
        # (c) every release of psl `superseded`: loaded, nothing to do
        with psycopg.connect(w.ref, autocommit=True) as c:
            try:
                c.execute("UPDATE ref.authority_release SET status='superseded' WHERE status='validated'")
                c.execute("UPDATE ref.authority_release SET status='superseded' WHERE status='active'")
            except psycopg.Error as exc:
                emit("RT25", f"(c) could not set superseded by SQL: {type(exc).__name__}: {short(str(exc),200)}")
        g2, e2 = srv.count("GET"), events(w, "release.stage")
        due(w, {"psl"})
        r = go(w, extra)
        emit("RT25", f"(c) all superseded: rc={r.returncode} new GETs={srv.count('GET')-g2} rels={rels(w,'psl')} "
             f"release.stage events +{events(w,'release.stage')-e2}")
        # (d) the newest local release `rejected`
        with psycopg.connect(w.ref, autocommit=True) as c:
            try:
                c.execute("UPDATE ref.authority_release SET status='rejected' WHERE release_id = "
                          "(SELECT max(release_id) FROM ref.authority_release)")
            except psycopg.Error as exc:
                emit("RT25", f"(d) could not set rejected by SQL: {type(exc).__name__}: {short(str(exc),200)}")
        g3, e3 = srv.count("GET"), events(w, "release.stage")
        due(w, {"psl"})
        r = go(w, extra)
        emit("RT25", f"(d) newest rejected: rc={r.returncode} new GETs={srv.count('GET')-g3} rels={rels(w,'psl')} "
             f"release.stage events +{events(w,'release.stage')-e3} fail=[{failed_lines(r)}]")
    finally:
        srv.close()


# ------------------------------------------------------------------ F: a release that never loads

def test_rt2_release_that_never_loads(w: SimpleNamespace) -> None:
    """isco08 serves a file the loader rejects; psl is good. Run the job three times."""
    junk = b"not,an,isco,file\n1,2,3,4\n"
    due(w, {"isco08", "psl"})

    def fn(h: BaseHTTPRequestHandler, n: int) -> None:
        if h.path == PATH:
            return send(h, 200, {"Last-Modified": MOD}, junk)
        if h.path == "/public_suffix_list.dat":
            return send(h, 200, {"ETag": '"p1"'}, PSL)
        send(h, 404)

    srv = Srv(fn)
    extra = {"STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH), "STD_TEST_SOURCE_URL_PSL": srv.url("/public_suffix_list.dat")}
    try:
        for i in (1, 2, 3):
            g = srv.count("GET", PATH)
            e = (events(w, "release.stage"), events(w, "release.reject"))
            since = utc_now()
            if i > 1:
                due(w, {"isco08"})
            r = go(w, extra)
            emit("RT26", f"run {i}: rc={r.returncode} isco08 GETs +{srv.count('GET', PATH)-g} "
                 f"stage/reject events +{events(w,'release.stage')-e[0]}/+{events(w,'release.reject')-e[1]} "
                 f"rows isco08={rows(w,'isco08',since)} psl={rows(w,'psl',since)} rels={rels(w,'isco08')} "
                 f"out=[{short(out(r),500)}]")
    finally:
        srv.close()


# ------------------------------------------------------------------ G: concurrent jobs

def test_rt2_concurrent_jobs(w: SimpleNamespace) -> None:
    due(w, {"isco08"})

    def fn(h: BaseHTTPRequestHandler, n: int) -> None:
        if h.command == "HEAD":
            return ok_head(h, n)
        time.sleep(3)
        ok_get(h, n)

    srv = Srv(fn)
    extra = {"STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH)}
    res: list[Any] = [None, None]
    since = utc_now()

    def job(i: int) -> None:
        res[i] = go(w, extra)

    try:
        ts = [threading.Thread(target=job, args=(i,)) for i in (0, 1)]
        [t.start() for t in ts]
        [t.join() for t in ts]
    finally:
        srv.close()
    emit("RT27", f"two jobs: rcs={[r.returncode for r in res]} GETs={srv.count('GET')} rows={rows(w,'isco08',since)} "
         f"rels={rels(w,'isco08')} files={folder_state(w,'isco08')} stage_events={events(w,'release.stage')}")
    for i, r in enumerate(res):
        emit("RT27", f"job {i}: [{short(out(r),400)}]")


# ------------------------------------------------------------------ H: the seam in `resolve`

def test_rt2_seam_redirect_and_trust(w: SimpleNamespace) -> None:
    """The seam is read in production without a gate: it redirects the download, and a downloaded
    file is trusted by its own SHA256SUMS (there is no expected hash)."""
    due(w, {"isco08"})
    internal = Srv(lambda h, n: send(h, 200, {"Last-Modified": MOD}, GOOD))
    evil = isco_file().replace(b"Managers", b"Pwnd")

    def fn(h: BaseHTTPRequestHandler, n: int) -> None:
        if h.command == "HEAD":
            return ok_head(h, n)
        send(h, 302, {"Location": internal.url("/internal-secret")})

    srv = Srv(fn)
    since = utc_now()
    try:
        r = go(w, {"STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH)})
    finally:
        srv.close()
    internal.close()
    emit("RT28", f"seam 302 to another host: rc={r.returncode} internal_hits={internal.hits} rows={rows(w,'isco08',since)} "
         f"rels={rels(w,'isco08')} files={folder_state(w,'isco08')}")
    del evil


# ------------------------------------------------------------------ I: client opened twice / closed twice

def test_rt2_client_reuse_in_process(tmp_path: Path) -> None:
    import httpx

    from standard.refdata import fetch

    srv = isco_server(ok_head, ok_get)
    os.environ["STD_TEST_SOURCE_URL_ISCO08"] = srv.url(PATH)
    try:
        with fetch.new_client() as c:
            a = fetch.fetch("isco08", tmp_path, None, c)
            b = fetch.fetch("isco08", tmp_path, None, c)  # already present
            rows_, fails = fetch.check(tmp_path, "isco08", c)
            rows2, fails2 = fetch.check(tmp_path, "isco08", c)
            alive = not c.is_closed
        emit("RT29", f"one client, fetch twice and check twice: [{a}] [{b}] rows={len(rows_)},{len(rows2)} "
             f"fails={fails},{fails2} still_open_inside_with={alive} closed_after_with={c.is_closed}")
        try:
            fetch.check(tmp_path, "isco08", c)
            emit("RT29", "closed client passed to check: no error")
        except Exception as exc:  # noqa: BLE001
            emit("RT29", f"closed client passed to check: {type(exc).__name__}: {exc} (a caller bug, not a path of the job)")
        # no client given: the helper opens and closes its own, twice in a row
        emit("RT29", f"no client: {fetch.check(tmp_path, 'isco08')[1]} / {fetch.check(tmp_path, 'isco08')[1]}")
        del httpx
    finally:
        os.environ.pop("STD_TEST_SOURCE_URL_ISCO08", None)
        srv.close()


# ------------------------------------------------------------------ J: listing page without a match

def test_rt2_listing_without_match(w: SimpleNamespace) -> None:
    due(w, {"geonames"})
    srv = Srv(lambda h, n: send(h, 200, {"Content-Type": "text/html"}, b"<html>Index of /dump <a href='x'>x</a></html>")
              if h.path == "/dump/" else send(h, 404))
    since = utc_now()
    try:
        r = go(w, {"STD_TEST_SOURCE_URL_GEONAMES": srv.url("/dump/allCountries.zip")})
    finally:
        srv.close()
    emit("RT30", f"geonames listing without a matching line: rc={r.returncode} rows={rows(w,'geonames',since)} "
         f"files={folder_state(w,'geonames')} out=[{short(out(r),300)}]")


# ------------------------------------------------------------------ K: fixed-version source, remote changed

def test_rt2_fixed_version_changed_remote(w: SimpleNamespace) -> None:
    """isco08 has the registry version 08-2021. The publisher changes the file (new Last-Modified)."""
    due(w, {"isco08"})
    state = {"mod": MOD}

    def fn(h: BaseHTTPRequestHandler, n: int) -> None:
        send(h, 200, {"Last-Modified": state["mod"]}, GOOD)

    srv = Srv(fn)
    extra = {"STD_TEST_SOURCE_URL_ISCO08": srv.url(PATH)}
    try:
        r1 = go(w, extra)
        state["mod"] = "Thu, 12 Nov 2026 10:00:00 GMT"
        for i in (2, 3):
            due(w, {"isco08"})
            g, e = srv.count("GET"), events(w, "release.stage")
            r = go(w, extra)
            emit("RT31", f"run {i} after the remote changed: rc={r.returncode} new GETs={srv.count('GET')-g} "
                 f"stage events +{events(w,'release.stage')-e} rels={rels(w,'isco08')} out=[{short(out(r),420)}]")
        emit("RT31", f"run 1 rc={r1.returncode}")
    finally:
        srv.close()
