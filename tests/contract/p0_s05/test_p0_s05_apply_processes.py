"""P0-S05 contract tests T03 and T06: `std events apply` in real processes (10-phase-0.md P0-S05,
design.md D20a).

A `std` subprocess cannot know a handler that only the test defines, so each process runs
`p0_s05_handlers.py` as a script: it registers the test handlers through the public
`register_handler` and then runs `standard.cli.main(["events", "apply"])`, the code path of
`std events apply`, in its own process, with the test's `.env` folder as working directory and
`STD_*` variables removed from the environment (as `support.cli.run_std` does).

The events are written beforehand through `standard.events.record` in the test process. The outcome
is checked with the test's own SQL (D1). `refdb`, `work_db` and `env_file` are requested in the
test body (`request.getfixturevalue`), as in P0-S04, so a missing step fails the test, not its
setup (03 §2).
"""

from __future__ import annotations

import random
import subprocess
import threading
from pathlib import Path

import psycopg
import pytest
from p0_s05_handlers import (
    ACTION_CREATE,
    ACTION_SLOW,
    cleanup_ref,
    handler_calls,
    handler_pids,
    prepare_work_db,
)
from support.cli import REPO, child_env
from support.containers import PgServer, WorkDb
from support.evidence import save_sql

RUNNER = Path(__file__).with_name("p0_s05_handlers.py")
CRASH_VAR = "STD_TEST_CRASH_AFTER_REF_COMMIT"  # T03: the plan's name for the crash hook
TIMEOUT_S = 600
# T06 (#185): advisory locks held in the test's own stdwork database. The plan names no lock key,
# so any granted advisory lock there counts; only the two appliers connect to it during the run.
ADVISORY_IN_STDWORK = (
    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted "
    "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
)


class _LockWatch(threading.Thread):
    """Polls pg_locks in stdwork every 10 ms until stopped; counts polls and polls that saw a
    granted advisory lock."""

    def __init__(self, url: str) -> None:
        super().__init__(daemon=True)
        self.url = url
        self.stop = threading.Event()
        self.polls = 0
        self.seen = 0
        self.error: BaseException | None = None

    def run(self) -> None:
        try:
            with psycopg.connect(self.url, autocommit=True) as conn:
                while not self.stop.is_set():
                    row = conn.execute(ADVISORY_IN_STDWORK).fetchone()
                    self.polls += 1
                    self.seen += 1 if row and row[0] else 0
                    self.stop.wait(0.01)
        except BaseException as exc:  # reported by the test after join()
            self.error = exc


def _apply_cmd() -> list[str]:
    return [
        "uv",
        "run",
        "--frozen",
        "--project",
        str(REPO),
        "python",
        str(RUNNER),
        "events",
        "apply",
    ]


def _apply(
    env_file: Path, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        _apply_cmd(),
        cwd=env_file.parent,
        env=child_env(extra_env),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )


def _detail(rc: int | None, out: str, err: str) -> str:
    return f"rc={rc}\nstdout: {out[-2000:]}\nstderr: {err[-2000:]}"


def _record_creates(
    refdb: PgServer, work_db: WorkDb, action: str, n: int, actor_name: str
) -> tuple[list[int], list[int]]:
    """Allocate n entity IDs and record one create event per ID, committed. Returns
    (entity_ids, event_ids)."""
    from standard import events

    actor = events.Actor(name=actor_name, type="system")
    with (
        psycopg.connect(refdb.app_url("stdref")) as ref,
        psycopg.connect(work_db.app_url()) as work,
    ):
        entity_ids = events.allocate_entity_ids(ref, n)
        ref.commit()
        event_ids = [
            events.record(
                work,
                actor,
                action,
                "entity",
                str(entity_id),
                payload={"entity_id": entity_id, "entity_type": "skill"},
            )
            for entity_id in entity_ids
        ]
        work.commit()
    assert len(entity_ids) == n and len(set(entity_ids)) == n
    return entity_ids, event_ids


def _state(
    refdb: PgServer, work_db: WorkDb, entity_ids: list[int], event_ids: list[int]
) -> tuple[dict[int, int], dict[int, int], dict[int, tuple[bool, int, str | None]]]:
    """Per entity ID its ref.entity row count, per event ID its ref.applied_event row count, and
    per event ID its outbox_state (applied, attempts, last_error)."""
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
        entity = dict.fromkeys(entity_ids, 0) | dict(
            ref.execute(
                "SELECT entity_id, count(*) FROM ref.entity WHERE entity_id = ANY(%s) "
                "GROUP BY entity_id",
                [entity_ids],
            ).fetchall()
        )
        applied = dict.fromkeys(event_ids, 0) | dict(
            ref.execute(
                "SELECT event_id, count(*) FROM ref.applied_event WHERE event_id = ANY(%s) "
                "GROUP BY event_id",
                [event_ids],
            ).fetchall()
        )
    with psycopg.connect(work_db.admin_url(), autocommit=True) as work:
        outbox = {
            r[0]: (r[1], r[2], r[3])
            for r in work.execute(
                "SELECT event_id, applied_at IS NOT NULL, attempts, last_error "
                "FROM work.outbox_state WHERE event_id = ANY(%s)",
                [event_ids],
            ).fetchall()
        }
    return entity, applied, outbox


# --------------------------------------------------------------------------- T03


def test_P0_S05_T03_crash_between_commits_is_safe(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    env_file: Path = request.getfixturevalue("env_file")
    prepare_work_db(refdb, work_db)
    entity_ids: list[int] = []
    event_ids: list[int] = []
    try:
        entity_ids, event_ids = _record_creates(refdb, work_db, ACTION_CREATE, 1, "p0-s05-t03")
        (entity_id,), (event_id,) = entity_ids, event_ids

        crashed = _apply(env_file, {CRASH_VAR: "1"})
        entity, applied, outbox = _state(refdb, work_db, entity_ids, event_ids)
        detail = _detail(crashed.returncode, crashed.stdout, crashed.stderr)
        # Exit after the stdref commit, before the stdwork update.
        assert applied[event_id] == 1 and entity[entity_id] == 1, (
            f"the crash run did not commit stdref (applied_event, entity): "
            f"{applied[event_id]}, {entity[entity_id]}\n{detail}"
        )
        assert outbox[event_id][0] is False, (
            f"with {CRASH_VAR}=1 the process must exit before the stdwork update, but "
            f"outbox_state.applied_at is set\n{detail}"
        )

        second = _apply(env_file)
        entity, applied, outbox = _state(refdb, work_db, entity_ids, event_ids)
        save_sql(
            "T03_after_second_run",
            "ref.entity and ref.applied_event rows for the ID; outbox_state.applied_at set",
            [(entity[entity_id], applied[event_id], outbox[event_id][0])],
        )
        assert second.returncode == 0, (
            f"the second `std events apply` failed: rc={second.returncode}\n"
            f"stdout: {second.stdout[-2000:]}\nstderr: {second.stderr[-2000:]}"
        )
        assert entity[entity_id] == 1, f"ref.entity rows for the ID: {entity[entity_id]}, want 1"
        assert applied[event_id] == 1
        assert outbox[event_id][0] is True, "outbox_state.applied_at not set after the second run"
        # Exactly one row is also one handler run: the handler is idempotent, so the call log
        # tells a second run (an event applied again after the crash) from one (RT-S05-O3).
        calls = handler_calls(refdb, event_ids)
        assert calls == {event_id: 1}, f"handler runs for the event after both runs: {calls}"
    finally:
        cleanup_ref(refdb, entity_ids, event_ids)


# --------------------------------------------------------------------------- T06


def test_P0_S05_T06_concurrent_apply_applies_each_event_once(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    env_file: Path = request.getfixturevalue("env_file")
    prepare_work_db(refdb, work_db)
    entity_ids: list[int] = []
    event_ids: list[int] = []
    try:
        # The slow handler sleeps 50 ms per event, so the two processes overlap for seconds.
        n = rng.randint(40, 80)
        entity_ids, event_ids = _record_creates(refdb, work_db, ACTION_SLOW, n, "p0-s05-t06")

        watch = _LockWatch(work_db.admin_url())
        watch.start()
        procs = [
            subprocess.Popen(
                _apply_cmd(),
                cwd=env_file.parent,
                env=child_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(2)
        ]
        try:
            outputs = [p.communicate(timeout=TIMEOUT_S) for p in procs]
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
            watch.stop.set()
            watch.join(timeout=30)
        results = [(p.returncode, out, err) for p, (out, err) in zip(procs, outputs, strict=True)]

        entity, _, outbox = _state(refdb, work_db, entity_ids, event_ids)
        with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
            count_sql = "SELECT count(*) FROM ref.applied_event WHERE event_id = ANY(%s)"
            row = ref.execute(count_sql, [event_ids]).fetchone()
        save_sql("T06_applied_count", count_sql, [(n, row[0] if row else None)])

        for rc, out, err in results:
            assert rc == 0, f"a `std events apply` process failed: {_detail(rc, out, err)}"
        assert row == (n,), f"count(*) in applied_event = {row}, want the number of events {n}"
        assert sorted(entity.values()) == [1] * n, "an entity row is missing or doubled"
        calls = handler_calls(refdb, event_ids)
        twice = {e: k for e, k in calls.items() if k != 1}
        assert not twice, f"events whose handler did not run exactly once: {twice}"
        not_applied = [e for e in event_ids if outbox[e][0] is not True]
        assert not not_applied, f"{len(not_applied)} events still have applied_at NULL"
        # Exactly once: no process tried an event the other one applied (that attempt would fail
        # on ref.applied_event's primary key and count in attempts).
        failed = {e: outbox[e][1:] for e in event_ids if outbox[e][1] != 0 or outbox[e][2]}
        assert not failed, f"events with a failed attempt: {failed}"

        # #185: `std events apply` takes a stdwork advisory lock before its loop, so one applier
        # runs at a time. Every event was recorded before both processes started, so the process
        # that holds the lock first applies all of them and the other finds nothing pending.
        save_sql(
            "T06_advisory_lock_and_appliers",
            ADVISORY_IN_STDWORK + "; distinct applier pids in p0_s05_test.handler_call",
            [(watch.polls, watch.seen, len(handler_pids(refdb, event_ids)))],
        )
        assert watch.error is None, f"the pg_locks poll failed: {watch.error!r}"
        assert watch.polls > 0, "the pg_locks poll never ran"
        assert watch.seen > 0, (
            f"no advisory lock was held in stdwork in any of {watch.polls} polls (every 10 ms) "
            "while two `std events apply` processes ran (#185)"
        )
        pids = handler_pids(refdb, event_ids)
        assert len(pids) == 1, (
            f"handlers ran in {len(pids)} processes; with one applier at a time (#185) the first "
            "lock holder applies every pending event"
        )
    finally:
        cleanup_ref(refdb, entity_ids, event_ids)
