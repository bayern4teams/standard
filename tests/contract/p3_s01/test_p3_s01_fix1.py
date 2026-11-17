"""P3-S01 fix round 1, tests X04 to X06 (evidence/P3-S01/REDTEAM.md F1, F2, F3).

The plan (40-phase-3.md P3-S01) says: step 2 an unchanged source records its row and stops, step 4 a
changed automatic source is fetched and then loaded, step 5 a failing source is reported, the other
sources still run and the exit code is non-zero.

- X04 (F1): a changed automatic source is really fetched and loaded by the job.
- X05 (F2): a HEAD answer 404, 429, 500 or 503 is a failed check, never an "unchanged" one.
- X06 (F3): a load that fails after the fetch is retried by the next run, or at least reported.

The source is isco08 (probe `last_modified`, one file, fixed version 08-2021). The network is a
local `http.server` reached through the existing seam `STD_TEST_SOURCE_URL_ISCO08`, which stands for
the first file of the source: the probe asks it, and so must the download (the registry URL is the
publisher's, and the tests never reach it). The release is a generated ISCO-08 file in the format
of the P0-S07 loader (header of the plan, Windows-1252). X04 and X06 load into their own migrated
stdref database (`fresh_stdref`, as P0-S07 does); X05 loads nothing.
"""

from __future__ import annotations

import csv
import hashlib
import io
import socket
import threading
from collections.abc import Iterator
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import fresh_stdref
from p3_s01_world import make_env, seed_all_but, utc_now, work_conn
from support.cli import run_std
from support.containers import PgServer, WorkDb

SEAM = "STD_TEST_SOURCE_URL_ISCO08"
PATH = "/ISCO-08%20EN.csv"  # the name the loader reads: "ISCO-08 EN.csv"
FILE = "ISCO-08 EN.csv"
VERSION = "08-2021"  # the fixed version of the registry entry (reference-data-setup.md §4.1)
MODIFIED = "Wed, 11 Nov 2026 10:00:00 GMT"  # 11 November 2026 is a Wednesday
HEADER = [  # the verified header of the plan (P0-S07, ISCO-08 rule)
    "ISCO_version",
    "major",
    "major_label",
    "sub_major",
    "sub_major_label",
    "minor",
    "minor_label",
    "unit",
    "description",
]
ROWS = [
    ["ISCO-08", "1", "Managers", "11", "Chief Executives", "111", "Legislators", "1111", "Legis"],
    ["ISCO-08", "2", "Professionals", "25", "ICT", "251", "Developers", "2512", "Software Dev"],
]
CONCEPTS = 8  # the test's own count: 1, 11, 111, 1111, 2, 25, 251, 2512


def isco_file() -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(ROWS)
    return out.getvalue().encode("cp1252")


class Remote:
    """A local `http.server` thread, the network boundary (L5). `routes` maps a raw request path to
    (status, headers, body) and may be changed between runs; `hits` keeps (method, path)."""

    def __init__(self, routes: dict[str, tuple[int, dict[str, str], bytes]]) -> None:
        self.routes = routes
        self.hits: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                outer.hits.append((self.command, self.path))
                status, headers, body = outer.routes.get(self.path, (404, {}, b""))
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command == "GET":
                    self.wfile.write(body)

            do_GET = do_HEAD = _answer

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> Remote:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}{path}"

    def count(self, method: str) -> int:
        return sum(1 for m, _ in self.hits if m == method)


def _out(r: Any) -> str:
    return (r.stdout or "") + (r.stderr or "")


def _rows(conn: Any, since: datetime) -> list[tuple[Any, ...]]:
    return conn.execute(
        "SELECT remote_version, changed, event_id FROM work.release_check "
        "WHERE source = 'isco08' AND checked_at > %s ORDER BY checked_at",
        (since,),
    ).fetchall()


def _loaded(ref_admin_url: str) -> list[tuple[Any, ...]]:
    """(version, status) of every isco08 release in the test's stdref, and the concept count."""
    with psycopg.connect(ref_admin_url, autocommit=True) as conn:
        releases = conn.execute(
            "SELECT r.version, r.status::text FROM ref.authority_release r "
            "JOIN ref.authority a ON a.authority_id = r.authority_id WHERE a.code = 'isco08'"
        ).fetchall()
        n = conn.execute(
            "SELECT count(*) FROM ref.external_concept ec "
            "JOIN ref.authority a ON a.authority_id = ec.authority_id WHERE a.code = 'isco08'"
        ).fetchone()
    return [*releases, ("concepts", n[0] if n else None)]


@pytest.fixture
def world(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> Iterator[tuple[Path, Path, WorkDb, str]]:
    """(.env, data dir, work db, admin URL of the test's own stdref). Only isco08 is due."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_admin_url):
        with work_conn(work_db) as conn:
            seed_all_but(conn, {"isco08"})
        yield env, data_dir, work_db, ref_admin_url


def test_P3_S01_X04_changed_automatic_source_is_fetched_and_loaded(
    world: tuple[Path, Path, WorkDb, str],
) -> None:
    env, data_dir, work_db, ref_admin_url = world
    body = isco_file()
    since = utc_now()
    with Remote({PATH: (200, {"Last-Modified": MODIFIED}, body)}) as remote:
        r = run_std(["release", "daily"], env, extra_env={SEAM: remote.url(PATH)})
        gets = remote.count("GET")
    text = _out(r)

    # step 4 and step 5: the source succeeded, so no failure and exit 0
    assert r.returncode == 0, f"`std release daily` exited {r.returncode}:\n{text[-2000:]}"
    assert "fail" not in text.lower(), f"a changed automatic source is reported failed:\n{text}"
    # step 4, fetch: the file was downloaded from the URL of the seam, into the release folder
    assert gets == 1, f"{gets} GET requests for the release file, expected 1 (the fetch)"
    folder = data_dir / "releases" / "isco08" / VERSION
    assert (folder / FILE).read_bytes() == body, f"{folder / FILE} is not the served file"
    sha = hashlib.sha256(body).hexdigest()
    sums = (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert sums == [f"{sha}  {FILE}"], f"SHA256SUMS {sums}, expected one line for {FILE}"
    assert (folder / "MANIFEST.json").is_file(), f"no MANIFEST.json in {folder}"
    # step 4, load: stage + validate; a first release of an authority ends active (P0-S07)
    assert _loaded(ref_admin_url) == [(VERSION, "active"), ("concepts", CONCEPTS)], (
        f"isco08 in stdref after the job: {_loaded(ref_admin_url)}, expected release {VERSION} "
        f"active with {CONCEPTS} concepts"
    )
    # step 2: the check row records the changed release
    with work_conn(work_db) as conn:
        rows = _rows(conn, since)
    assert len(rows) == 1, f"{len(rows)} release_check rows of isco08, expected 1: {rows}"
    version, changed, event_id = rows[0]
    assert changed is True and version not in (None, "", "-") and event_id is None, (
        f"release_check row {rows[0]}, expected a changed release with a version and no event"
    )


@pytest.mark.parametrize("status", [404, 429, 500, 503])
def test_P3_S01_X05_probe_http_error_is_a_failure_not_an_unchanged_check(
    status: int, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = make_env(refdb, work_db, tmp_path / "env", data_dir)
    with work_conn(work_db) as conn:
        seed_all_but(conn, {"isco08"})
    headers = {"Retry-After": "3600"} if status == 429 else {}
    since = utc_now()
    with Remote({PATH: (status, headers, b"")}) as remote:
        extra = {SEAM: remote.url(PATH)}
        first = run_std(["release", "daily"], env, extra_env=extra)
        heads_after_first = remote.count("HEAD")
        dry = run_std(["release", "daily", "--dry-run"], env)
        second = run_std(["release", "daily"], env, extra_env=extra)
        heads_after_second = remote.count("HEAD")
    for name, r in (("first", first), ("second", second)):
        text = _out(r)
        # step 5: a failing source is reported by name and the exit code is non-zero (as in T03)
        assert r.returncode != 0, (
            f"{name} run: HEAD answered {status} and `std release daily` exited 0:\n{text[-2000:]}"
        )
        failed = [ln for ln in text.splitlines() if "isco08" in ln and "fail" in ln.lower()]
        assert failed, f"{name} run: no line names isco08 as failed:\n{text[-2000:]}"
    assert heads_after_first >= 1, "the probe sent no HEAD request to the seam URL"
    with work_conn(work_db) as conn:
        rows = _rows(conn, since)
    # step 2 records a row for a finished check only: no success row for a failed one
    assert not [r for r in rows if r[1] is False], (
        f"HEAD {status} was recorded as an unchanged check: {rows}"
    )
    # the source stays due, and the next run asks the remote again (not delayed by the cadence)
    assert "DUE: isco08" in dry.stdout.splitlines(), (
        f"isco08 is not due after a failed check (a quarterly source would wait 91 days):\n"
        f"{dry.stdout}"
    )
    assert heads_after_second > heads_after_first, (
        f"the second run sent no new HEAD request ({heads_after_first} then {heads_after_second})"
    )


def test_P3_S01_X06_failed_load_is_retried_on_the_next_run(
    world: tuple[Path, Path, WorkDb, str], tmp_path: Path
) -> None:
    env, data_dir, _work_db, ref_admin_url = world
    # run 1 fails at the load: the reference database of this .env refuses the connection, as a
    # database that is down does; the fetch before it succeeds (the release is on disk)
    bad = tmp_path / "env-bad"
    bad.mkdir()
    with Remote({PATH: (200, {"Last-Modified": MODIFIED}, isco_file())}) as remote:
        down = f"postgresql://std_app:x@127.0.0.1:{_closed_port()}/stdref"
        lines = [
            f"STD_REF_URL={down}" if ln.startswith("STD_REF_URL=") else ln
            for ln in env.read_text(encoding="utf-8").splitlines()
        ]
        (bad / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (bad / ".env").chmod(0o600)
        extra = {SEAM: remote.url(PATH)}
        first = run_std(["release", "daily"], bad / ".env", extra_env=extra)
        folder = data_dir / "releases" / "isco08" / VERSION
        fetched = (folder / "MANIFEST.json").is_file() and (folder / "SHA256SUMS").is_file()
        loaded_after_first = _loaded(ref_admin_url)
        # run 2: the same remote release (same Last-Modified), the database is back
        second = run_std(["release", "daily"], env, extra_env=extra)
    text = _out(second)

    assert first.returncode != 0, f"run 1 exited 0 although the load cannot connect:\n{_out(first)}"
    assert fetched, f"run 1 left no fetched release in {folder}: the fetch did not happen"
    assert loaded_after_first == [("concepts", 0)], f"run 1 loaded something: {loaded_after_first}"
    now_loaded = _loaded(ref_admin_url) == [(VERSION, "active"), ("concepts", CONCEPTS)]
    reported = second.returncode != 0 and any(
        "isco08" in ln and "fail" in ln.lower() for ln in text.splitlines()
    )
    assert now_loaded or reported, (
        "run 2 neither loaded the fetched release nor reported it: a fetched release that was "
        f"never loaded is called unchanged. exit {second.returncode}, "
        f"stdref {_loaded(ref_admin_url)}\n{text[-2000:]}"
    )
    assert not (second.returncode == 0 and not now_loaded), (
        f"run 2 exited 0 and isco08 is not loaded:\n{text[-2000:]}"
    )


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
