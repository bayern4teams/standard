"""P3-S01 contract tests T02, T03 and X03: what `std release daily` does with the sources that are
due (40-phase-3.md P3-S01 steps 2, 3 and 5; #53).

Every network request goes to a local `http.server` through the registry seam
`STD_TEST_SOURCE_URL_<CODE>` (the network boundary, L5), or to a closed loopback port. Before each
run every source but the ones under test was checked a minute ago, so only those are due and the
run touches no other URL. ESCO 1.2.1 is registered through `std refdata register-manual` (P0-S06)
from a generated file. Each test has its own work database (03 §2).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from p3_s01_world import (
    ESCO_LOCAL,
    ESCO_NEW,
    MANUAL_LINE,
    NACE_LOCAL,
    NACE_NEW,
    SourceServer,
    dead_url,
    esco_page,
    make_env,
    manual_page,
    register_esco,
    register_manual,
    seed_all_but,
    utc_now,
    work_conn,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

ESCO_PATH = "/esco-download"


def _out(r: Any) -> str:
    return (r.stdout or "") + (r.stderr or "")


def _latest_check(conn: Any, source: str, since: datetime) -> tuple[Any, ...] | None:
    """The newest release_check row of `source` written after `since` (the seed's time)."""
    return conn.execute(
        "SELECT remote_version, changed, event_id FROM work.release_check "
        "WHERE source = %s AND checked_at > %s ORDER BY checked_at DESC LIMIT 1",
        (source, since),
    ).fetchone()


def _world(
    request: pytest.FixtureRequest, tmp_path: Path, due: set[str], nace: bool = False
) -> tuple[Path, Path, WorkDb]:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = make_env(refdb, work_db, tmp_path / "env", data_dir)
    register_esco(env, tmp_path)
    if nace:
        register_manual(env, tmp_path, "nace21", NACE_LOCAL)
    with work_conn(work_db) as conn:
        seed_all_but(conn, due)
    return env, data_dir, work_db


def _release_folders(data_dir: Path) -> set[str]:
    return {p.relative_to(data_dir).as_posix() for p in (data_dir / "releases").rglob("*")}


def test_P3_S01_T02_manual_source_with_new_version_raises_event_and_stdout_line(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    env, data_dir, work_db = _world(request, tmp_path, {"esco"})
    folders = _release_folders(data_dir)
    since = utc_now()
    with SourceServer({ESCO_PATH: esco_page(ESCO_NEW)}) as server:
        r = run_std(
            ["release", "daily"],
            env,
            extra_env={"STD_TEST_SOURCE_URL_ESCO": server.url(ESCO_PATH)},
        )
        requests = list(server.requests)

    assert r.returncode == 0, (
        f"`std release daily` exited {r.returncode} (a manual download is not a failure):\n"
        f"{_out(r)[-2000:]}"
    )
    line = MANUAL_LINE.format("esco", ESCO_NEW)
    assert line in r.stdout.splitlines(), f"stdout has no line {line!r}:\n{r.stdout[-2000:]}"
    assert requests, "the probe did not ask the URL of STD_TEST_SOURCE_URL_ESCO"
    # no download is attempted: only the page is read, with GET or HEAD
    assert {p for _, p in requests} == {ESCO_PATH}, f"requests to other paths: {requests}"
    assert {m for m, _ in requests} <= {"GET", "HEAD"}, f"requests: {requests}"
    assert _release_folders(data_dir) == folders, "the run changed the release folders"

    with work_conn(work_db) as conn:
        events = conn.execute(
            "SELECT event_id, payload FROM work.decision_event "
            "WHERE action = 'release.manual_needed'"
        ).fetchall()
        assert len(events) == 1, f"{len(events)} release.manual_needed events, expected 1"
        text = json.dumps(events[0][1])
        assert "esco" in text and ESCO_NEW in text, f"event payload {text} names no source/version"
        row = _latest_check(conn, "esco", since)
        assert row is not None, "no release_check row of esco after the run"
        assert row == (ESCO_NEW, True, events[0][0]), (
            f"release_check row {row}, expected ({ESCO_NEW!r}, True, event {events[0][0]})"
        )


def test_P3_S01_X03_unchanged_source_records_a_row_and_nothing_else(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    env, data_dir, work_db = _world(request, tmp_path, {"esco"})
    since = utc_now()
    with SourceServer({ESCO_PATH: esco_page(ESCO_LOCAL)}) as server:
        r = run_std(
            ["release", "daily"],
            env,
            extra_env={"STD_TEST_SOURCE_URL_ESCO": server.url(ESCO_PATH)},
        )
        requests = list(server.requests)

    assert r.returncode == 0, f"`std release daily` exited {r.returncode}:\n{_out(r)[-2000:]}"
    assert requests, "the probe did not ask the URL of STD_TEST_SOURCE_URL_ESCO"
    assert "MANUAL DOWNLOAD NEEDED" not in _out(r), f"an unchanged source alerted:\n{_out(r)}"
    with work_conn(work_db) as conn:
        row = _latest_check(conn, "esco", since)
        assert row == (ESCO_LOCAL, False, None), (
            f"release_check row {row}, expected ({ESCO_LOCAL!r}, False, None): "
            "not changed records the row and stops (step 2)"
        )
        n = conn.execute(
            "SELECT count(*) FROM work.decision_event WHERE action = 'release.manual_needed'"
        ).fetchone()
        assert n == (0,), f"{n[0]} release.manual_needed event(s) for an unchanged source"


def test_P3_S01_T03_one_failing_source_does_not_stop_the_others(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    # esco is the first source of the registry and isco08 the third; both fail (connection
    # refused). nace21 comes after both in the registry order and in alphabetical order, and has a
    # changed release: a job that stops at the first failure never checks it.
    due = {"esco", "isco08", "nace21"}
    env, _data_dir, work_db = _world(request, tmp_path, due, nace=True)
    since = utc_now()
    with SourceServer({"/nace": manual_page("NACE", NACE_NEW)}) as server:
        r = run_std(
            ["release", "daily"],
            env,
            extra_env={
                "STD_TEST_SOURCE_URL_ESCO": dead_url(ESCO_PATH),
                "STD_TEST_SOURCE_URL_ISCO08": dead_url("/ISCO-08-EN.csv"),
                "STD_TEST_SOURCE_URL_NACE21": server.url("/nace"),
            },
        )

    text = _out(r)
    assert r.returncode != 0, f"`std release daily` exited 0 with failing sources:\n{text[-2000:]}"
    for source in ("esco", "isco08"):
        failed = [ln for ln in text.splitlines() if source in ln and "fail" in ln.lower()]
        assert failed, f"the summary names no failed source {source}:\n{text[-2000:]}"
    assert not [ln for ln in text.splitlines() if "nace21" in ln and "fail" in ln.lower()], (
        f"nace21 is named as failed:\n{text[-2000:]}"
    )
    line = MANUAL_LINE.format("nace21", NACE_NEW)
    assert line in r.stdout.splitlines(), (
        f"stdout has no line {line!r}: nace21 was not checked after esco and isco08 failed:\n"
        f"{text[-2000:]}"
    )
    with work_conn(work_db) as conn:
        row = _latest_check(conn, "nace21", since)
        event = conn.execute(
            "SELECT event_id FROM work.decision_event WHERE action = 'release.manual_needed'"
        ).fetchall()
    assert len(event) == 1, f"{len(event)} release.manual_needed events, expected 1 (nace21)"
    assert row == (NACE_NEW, True, event[0][0]), (
        f"nace21 release_check row {row}, expected ({NACE_NEW!r}, True, event {event[0][0]})"
    )
