"""Helpers of the P3-S01 contract tests (40-phase-3.md P3-S01, the daily check job).

The plan names `std release daily`, the table `work.release_check(source, checked_at,
remote_version, changed bool, event_id)`, the event `release.manual_needed`, the stdout line and the
seam `STD_TEST_SOURCE_URL_ESCO`. It names no options, no output format of a dry run and no event
payload. The surface the tests use is the smallest one; every choice is listed in
evidence/P3-S01/progress.md:

- `std release daily --dry-run [--now ISO]` prints one line `DUE: <source>` per due source, checks
  nothing, writes nothing, and exits 0. `--now` is the time "now" of the due rule (default: the
  clock). Without `--dry-run` the job runs as the plan says.
- `STD_TEST_SOURCE_URL_<CODE>` (the source code upper-case, for example `..._ISCO08`) replaces the
  URL the probe asks: the download page of a manual source, else the first file of the source.
- A manual source (ESCO) is read from its page: the page text holds the version as `v<digits and
  dots>` (here `ESCO v1.2.2`); the local version is that of the newest registered release.
- The event `release.manual_needed` carries the source and the version somewhere in its payload.
- A source that fails is named on a stdout or stderr line that also says `FAIL` (any case).
- A source that has never been checked is due.

Nothing here imports `standard.*` (03 §2). The registry codes are read from the text of
`src/standard/refdata/sources.py`; the cadences come from the plan's table (reference-data-setup
§6), never from the code under test (L2).
"""

from __future__ import annotations

import re
import socket
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psycopg
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env

REPO = Path(__file__).resolve().parents[3]
SOURCES_PY = REPO / "src" / "standard" / "refdata" / "sources.py"

# 40-phase-3.md P3-S01 step 1: the cadence of each source (the table lists classification families;
# the registry codes of each family are those of src/standard/refdata/sources.py).
CADENCE_SOURCES = {
    "daily": ("gleif", "geonames", "cpe"),
    "weekly": ("ror",),
    "monthly": ("onet", "esco", "wikidata", "linguist", "psl"),
    "quarterly": (
        "isic4",
        "isic5",
        "nace2",
        "nace21",
        "naics2022",
        "cip2020",
        "isco08",
        "gleif_elf",
        "iso639_3",
    ),
}
# Daily and weekly have a length in days. The plan gives none for "monthly" and "quarterly", so the
# ages used for them keep out of the ambiguous band: a month is 28 to 31 days, a quarter 89 to 92.
DAY = timedelta(days=1)
SEC = timedelta(seconds=1)
# cadence -> [(age of the newest check, is the source due)]
CASES = {
    "daily": [(timedelta(0), False), (DAY - SEC, False), (DAY, True), (DAY + SEC, True)]
    + [(3 * DAY, True)],
    "weekly": [(DAY, False), (7 * DAY - SEC, False), (7 * DAY, True), (7 * DAY + SEC, True)]
    + [(20 * DAY, True)],
    "monthly": [(timedelta(0), False), (DAY, False), (27 * DAY, False), (32 * DAY, True)]
    + [(75 * DAY, True)],
    "quarterly": [(DAY, False), (88 * DAY, False), (93 * DAY, True), (200 * DAY, True)],
}

NOW = datetime(2026, 11, 17, 4, 30, tzinfo=UTC)  # the "now" of the due-logic tests

ESCO_LOCAL = "1.2.1"  # the version the owner registered (reference-data-setup §4.1)
ESCO_NEW = "1.2.2"
MANUAL_LINE = "MANUAL DOWNLOAD NEEDED: {} {} — see 90-owner-actions.md §2"  # plan step 3
NACE_LOCAL, NACE_NEW = "2.1", "2.2"  # NACE is the second manual source (plan step 3)


def registry_codes() -> list[str]:
    return re.findall(r'^\s+code="([a-z0-9_]+)"', SOURCES_PY.read_text(encoding="utf-8"), re.M)


def cadence_of(code: str) -> str | None:
    return next((c for c, codes in CADENCE_SOURCES.items() if code in codes), None)


def make_env(refdb: PgServer, work_db: WorkDb, folder: Path, data_dir: Path) -> Path:
    """folder/.env (mode 600) at refdb and the test's work_db, with STD_DATA_DIR = data_dir."""
    env = write_env(folder, refdb=refdb, work_db=work_db.name)
    lines = env.read_text(encoding="utf-8").splitlines()
    lines = [f"STD_DATA_DIR={data_dir}" if ln.startswith("STD_DATA_DIR=") else ln for ln in lines]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env.chmod(0o600)
    return env


def work_conn(work_db: WorkDb) -> psycopg.Connection[Any]:
    return psycopg.connect(work_db.admin_url(), autocommit=True)


def seed(conn: psycopg.Connection[Any], rows: list[tuple[str, datetime, str, bool]]) -> None:
    """Insert history rows (source, checked_at, remote_version, changed); event_id stays NULL."""
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO work.release_check (source, checked_at, remote_version, changed) "
            "VALUES (%s, %s, %s, %s)",
            rows,
        )


def utc_now() -> datetime:
    return datetime.now(UTC)


class SourceServer:
    """A local `http.server` thread, the network boundary (L5). `pages` maps a path to a body; any
    other path answers 404. Every request is kept as (method, path)."""

    def __init__(self, pages: dict[str, bytes]) -> None:
        self.requests: list[tuple[str, str]] = []
        requests = self.requests

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                requests.append((self.command, self.path))
                body = pages.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body or b"")))
                self.end_headers()
                if body is not None and self.command == "GET":
                    self.wfile.write(body)

            do_GET = do_HEAD = _answer

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> SourceServer:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}{path}"


def dead_url(path: str) -> str:
    """A URL on a loopback port that nothing listens on (the connection is refused)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}{path}"


def manual_page(label: str, version: str) -> bytes:
    return (
        f"<html><body><h1>Download {label}</h1>"
        f"<p>Latest release: {label} v{version} (CSV, all languages)</p></body></html>"
    ).encode()


def esco_page(version: str) -> bytes:
    return manual_page("ESCO", version)


def register_manual(env: Path, tmp_path: Path, source: str, version: str) -> None:
    """The owner's manual registration through the existing command (P0-S06), generated file."""
    src = tmp_path / f"{source}-download"
    src.mkdir()
    (src / "data.csv").write_text("conceptUri,preferredLabel\nurn:test:1,alpha\n", "utf-8")
    r = run_std(
        ["refdata", "register-manual", "--source", source, "--version", version]
        + ["--path", str(src), "--copy"],
        env,
    )
    assert r.returncode == 0, (
        f"register-manual {source} {version} exited {r.returncode}:\n{r.stderr}"
    )


def register_esco(env: Path, tmp_path: Path) -> None:
    register_manual(env, tmp_path, "esco", ESCO_LOCAL)


def seed_all_but(conn: psycopg.Connection[Any], due: set[str]) -> None:
    """Every registry source was checked a minute ago (not due), except `due`: 400 days ago."""
    now = utc_now()
    rows = []
    for code in registry_codes():
        ago = timedelta(days=400) if code in due else timedelta(minutes=1)
        rows.append((code, now - ago, "-", False))
    seed(conn, rows)
