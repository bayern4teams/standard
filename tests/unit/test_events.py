"""Unit tests of standard.events (10-phase-0.md P0-S05) against a real Postgres.

Each test gets its own stdwork database and shares the session stdref; an action code and event IDs
of its own keep the tests apart, and the test removes its rows from stdref afterwards (as
std_admin), the way the P0-S05 contract tests do.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest
from psycopg import sql
from support.cli import child_env, run_std
from support.containers import PgServer, WorkDb

from standard import events

ACTOR = events.Actor(name="unit-events", type="system")


def new_action(work_db: WorkDb, applies_to_ref: bool = True) -> str:
    code = f"unit.{uuid.uuid4().hex[:10]}"
    with psycopg.connect(work_db.admin_url(), autocommit=True) as admin:
        admin.execute(
            "INSERT INTO work.action_type (code, applies_to_ref) VALUES (%s, %s)",
            [code, applies_to_ref],
        )
    return code


@contextmanager
def connections(refdb: PgServer, work_db: WorkDb) -> Iterator[tuple[Any, Any]]:
    """App-role connections; the test's events start above every ID applied in stdref so far."""
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
        row = ref.execute("SELECT coalesce(max(event_id), 0) FROM ref.applied_event").fetchone()
    with psycopg.connect(work_db.admin_url(), autocommit=True) as admin:
        # Also above the events a migrated stdwork already holds (P1-S01 seed events).
        held = admin.execute(
            "SELECT coalesce(max(event_id), 0) FROM work.decision_event"
        ).fetchone()
        start = max(row[0] if row else 0, held[0] if held else 0) + 1
        admin.execute(
            sql.SQL("ALTER TABLE work.decision_event ALTER COLUMN event_id RESTART WITH {}").format(
                sql.Literal(start)
            )
        )
    event_ids: list[int] = []
    try:
        with (
            psycopg.connect(refdb.app_url("stdref")) as ref_app,
            psycopg.connect(work_db.app_url()) as work_app,
        ):
            yield ref_app, work_app
    finally:
        with (
            psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref,
            psycopg.connect(work_db.admin_url(), autocommit=True) as work,
        ):
            event_ids = [
                r[0]
                for r in work.execute(
                    "SELECT event_id FROM work.decision_event WHERE event_id >= %s", [start]
                )
            ]
            ref.execute("DELETE FROM ref.applied_event WHERE event_id = ANY(%s)", [event_ids])


def outbox(work_db: WorkDb) -> list[tuple[int, bool, int, str | None]]:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as work:
        return work.execute(
            "SELECT event_id, applied_at IS NOT NULL, attempts, last_error "
            "FROM work.outbox_state ORDER BY event_id"
        ).fetchall()


def test_register_handler_refuses_a_second_handler_for_one_action() -> None:
    def first(ref: Any, event_id: int, payload: dict[str, Any]) -> None:
        return None

    def second(ref: Any, event_id: int, payload: dict[str, Any]) -> None:
        return None

    action = f"unit.{uuid.uuid4().hex[:10]}"
    events.register_handler(action, first)
    events.register_handler(action, first)  # the same handler again is fine
    with pytest.raises(ValueError, match="already registered") as err:
        events.register_handler(action, second)
    assert str(err.value).endswith(
        "Fix: register each action once, in the module of the step that introduces it."
    )


def test_allocate_entity_ids_are_increasing_and_never_reused(
    request: pytest.FixtureRequest,
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with psycopg.connect(refdb.app_url("stdref")) as ref:
        first = events.allocate_entity_ids(ref, 3)
        ref.rollback()  # a sequence does not roll back: the IDs stay used
        second = events.allocate_entity_ids(ref, 2)
    assert len(first) == 3 and len(second) == 2
    assert first == sorted(set(first))
    assert second[0] > first[-1] and second[1] > second[0]


def test_record_stores_defaults_and_arguments(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    action = new_action(work_db, applies_to_ref=False)
    with connections(refdb, work_db) as (_, work):
        bare = events.record(work, ACTOR, action, "run", "1")
        full = events.record(
            work,
            events.Actor(name="a", type="human"),
            action,
            "run",
            "2",
            reason="r",
            evidence={"x": 1},
            payload={"y": 2},
        )
        work.commit()
    with psycopg.connect(work_db.admin_url(), autocommit=True) as check:
        rows = check.execute(
            "SELECT event_id, actor, actor_type, reason, evidence, payload "
            "FROM work.decision_event WHERE action = %s ORDER BY event_id",
            [action],  # P1-S01 seeds policy events into every new stdwork; read only this test's
        ).fetchall()
    assert rows == [
        (bare, "unit-events", "system", None, {}, {}),
        (full, "a", "human", "r", {"x": 1}, {"y": 2}),
    ]
    assert outbox(work_db) == []


def test_apply_pending_reports_counts_and_honours_the_limit(
    request: pytest.FixtureRequest,
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    action = new_action(work_db)
    calls: list[tuple[int, dict[str, Any]]] = []

    def handler(ref: Any, event_id: int, payload: dict[str, Any]) -> None:
        calls.append((event_id, payload))

    events.register_handler(action, handler)
    with connections(refdb, work_db) as (ref, work):
        ids = [
            events.record(work, ACTOR, action, "run", str(n), payload={"n": n}) for n in range(5)
        ]
        work.commit()
        # Events 1 and 3 are already in applied_event (a crash between the two commits): they are
        # skipped, not run, and still get applied_at.
        for skipped_id in (ids[1], ids[3]):
            ref.execute("INSERT INTO ref.applied_event (event_id) VALUES (%s)", [skipped_id])
        ref.commit()

        first = events.apply_pending(ref, work, limit=4)
        assert first == events.ApplyReport(applied=2, skipped=2)
        assert calls == [(ids[0], {"n": 0}), (ids[2], {"n": 2})]
        assert [(e, done) for e, done, _, _ in outbox(work_db)] == [
            (ids[0], True),
            (ids[1], True),
            (ids[2], True),
            (ids[3], True),
            (ids[4], False),
        ]

        assert events.apply_pending(ref, work) == events.ApplyReport(applied=1)
        assert events.apply_pending(ref, work) == events.ApplyReport()
    assert [c[0] for c in calls] == [ids[0], ids[2], ids[4]]


def test_handler_error_is_reported_and_retried_next_run(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    action = new_action(work_db)
    state = {"fail": True}

    def handler(ref: Any, event_id: int, payload: dict[str, Any]) -> None:
        ref.execute("SELECT 1")
        if state["fail"]:
            raise RuntimeError("boom")

    events.register_handler(action, handler)
    with connections(refdb, work_db) as (ref, work):
        event_id = events.record(work, ACTOR, action, "run", "1")
        work.commit()

        report = events.apply_pending(ref, work)
        assert report == events.ApplyReport(failed_event=event_id, error="RuntimeError: boom")
        assert outbox(work_db) == [(event_id, False, 1, "RuntimeError: boom")]

        state["fail"] = False
        assert events.apply_pending(ref, work) == events.ApplyReport(applied=1)
        assert outbox(work_db) == [(event_id, True, 1, "RuntimeError: boom")]


def test_crash_variable_set_to_empty_is_inert(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    action = new_action(work_db)
    events.register_handler(action, lambda ref, event_id, payload: None)
    os.environ[events.CRASH_VAR] = ""
    try:
        with connections(refdb, work_db) as (ref, work):
            events.record(work, ACTOR, action, "run", "1")
            work.commit()
            assert events.apply_pending(ref, work) == events.ApplyReport(applied=1)
    finally:
        del os.environ[events.CRASH_VAR]


def test_std_events_apply_names_the_failed_event_and_the_fix(
    request: pytest.FixtureRequest,
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    env_file = request.getfixturevalue("env_file")
    action = new_action(work_db)  # no handler is registered for it in the CLI process
    with connections(refdb, work_db) as (_, work):
        event_id = events.record(work, ACTOR, action, "run", "1")
        work.commit()

        result = run_std(["events", "apply"], env_file)

    assert result.returncode == 1
    assert f"event {event_id} failed" in result.stderr
    assert f"no handler registered for action '{action}'" in result.stderr
    assert "Fix" in result.stderr
    [(_, applied, attempts, last_error)] = outbox(work_db)
    assert (applied, attempts) == (False, 1)
    assert last_error is not None and last_error.startswith("LookupError: no handler")
    assert last_error.endswith("Fix: import the module of the step that introduces the action.")


def test_std_events_apply_with_nothing_pending_exits_0(request: pytest.FixtureRequest) -> None:
    request.getfixturevalue("work_db")
    result = run_std(["events", "apply"], request.getfixturevalue("env_file"))
    assert result.returncode == 0
    assert result.stdout.strip() == "std events apply: 0 applied, 0 already applied"


CRASH_SCRIPT = """
import sys
import psycopg
from standard import events
events.register_handler(sys.argv[3], lambda ref, event_id, payload: None)
with psycopg.connect(sys.argv[1]) as ref, psycopg.connect(sys.argv[2]) as work:
    events.apply_pending(ref, work)
"""


@pytest.mark.parametrize(
    ("value", "crashes"), [("0", False), ("false", False), (" ", False), ("1", True)]
)
def test_crash_hook_fires_only_on_exactly_1(
    request: pytest.FixtureRequest, value: str, crashes: bool
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    action = new_action(work_db)
    with connections(refdb, work_db) as (_, work):
        event_id = events.record(work, ACTOR, action, "run", "1")
        work.commit()
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                CRASH_SCRIPT,
                refdb.app_url("stdref"),
                work_db.app_url(),
                action,
            ],
            env=child_env({events.CRASH_VAR: value}),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        [(_, applied, _, _)] = outbox(work_db)
        with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
            row = ref.execute("SELECT 1 FROM ref.applied_event WHERE event_id = %s", [event_id])
            in_ref = row.fetchone()
    assert (result.returncode != 0, applied) == (crashes, not crashes), result.stderr
    assert in_ref == (1,)  # stdref is committed before the hook either way


@pytest.mark.parametrize(("value", "want"), [(None, False), ("", False), ("0", False), ("1", True)])
def test_crash_requested_reads_exactly_1(value: str | None, want: bool) -> None:
    old = os.environ.pop(events.CRASH_VAR, None)
    try:
        if value is not None:
            os.environ[events.CRASH_VAR] = value
        assert events.crash_requested() is want
    finally:
        os.environ.pop(events.CRASH_VAR, None)
        if old is not None:
            os.environ[events.CRASH_VAR] = old


# The key is the test's own copy: the plan (#185) names no key, so a rename must be visible here.
LOCK_PROBE = "SELECT pg_try_advisory_lock(hashtext('std.events.apply'))"


def test_take_applier_lock_holds_until_the_connection_closes(
    request: pytest.FixtureRequest,
) -> None:
    work_db: WorkDb = request.getfixturevalue("work_db")
    with psycopg.connect(work_db.app_url()) as holder:
        events.take_applier_lock(holder)
        holder.commit()  # a session lock outlives the transaction
        with psycopg.connect(work_db.app_url(), autocommit=True) as other:
            assert other.execute(LOCK_PROBE).fetchone() == (False,)
    with psycopg.connect(work_db.app_url(), autocommit=True) as after:
        assert after.execute(LOCK_PROBE).fetchone() == (True,)


def test_std_events_apply_waits_for_the_applier_lock(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    env_file = request.getfixturevalue("env_file")
    action = new_action(work_db)  # no handler: a run that reaches the event fails on it (attempts)
    seen: list[list[tuple[int, bool, int, str | None]]] = []

    def release_later(holder: psycopg.Connection[Any]) -> None:
        threading.Event().wait(1.0)
        seen.append(outbox(work_db))  # what the waiting `std events apply` has done by now
        holder.close()  # drops the session lock

    with connections(refdb, work_db) as (_, work):
        events.record(work, ACTOR, action, "run", "1")
        work.commit()
        holder = psycopg.connect(work_db.app_url(), autocommit=True)
        events.take_applier_lock(holder)
        releaser = threading.Thread(target=release_later, args=(holder,))
        releaser.start()
        try:
            result = run_std(["events", "apply"], env_file)
        finally:
            releaser.join()

    assert [(applied, attempts) for _, applied, attempts, _ in seen[0]] == [(False, 0)]
    assert result.returncode == 1  # it ran after the release and reached the event
    assert [(applied, attempts) for _, applied, attempts, _ in outbox(work_db)] == [(False, 1)]
