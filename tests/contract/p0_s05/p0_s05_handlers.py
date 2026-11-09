"""Test handlers and shared helpers for the P0-S05 contract tests (10-phase-0.md P0-S05).

The handlers are registered through the public `standard.events.register_handler(action, handler)`
(T02). The plan does not give the handler's call signature, only that "a handler is idempotent and
uses only the IDs in the payload" and that `ref.entity.created_event_id` holds the event (P0-S04
SQL). So the test handlers take any arguments and pick out the stdref connection (the object with
`execute`), the event ID and the payload: from an `event_id`/`payload` keyword, from an event
object or mapping with those fields, or from a bare int and a dict holding `entity_id`.

Run as a script, this module is `std events apply` with the test handlers registered: it registers
them and then calls `standard.cli.main(sys.argv[1:])` in its own process (T03, T06). A subprocess
`std` cannot know a handler that only the test defines.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg import sql

ACTION_CREATE = "test.create_entity"  # T02: the plan's name for the test handler
ACTION_SLOW = "test.create_entity_slow"  # T06: same, with a short sleep so two processes overlap
ACTION_FAIL = "test.fail_entity"  # T04: always raises
FAIL_MESSAGE = "p0-s05 test handler failure"

INSERT_ENTITY = (
    "INSERT INTO ref.entity (entity_id, entity_type, status, created_event_id) "
    "VALUES (%s, %s, 'active', %s) ON CONFLICT (entity_id) DO NOTHING"
)
# The handlers are idempotent, as the plan requires, so a second run leaves `ref.entity` as it was.
# To see a second run anyway (RT-S05-O3), each create handler also logs one row per call in a
# test-only table in stdref. The row is written in the handler's stdref transaction, so it counts
# the runs that were committed: an event applied twice has two rows. The row also holds the ID of
# the applier process, so T06 sees which process ran each handler (#185: one applier at a time).
INSERT_CALL = "INSERT INTO p0_s05_test.handler_call (event_id, pid) VALUES (%s, %s)"


def _parts(args: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[Any, int, Mapping[str, Any]]:
    conn: Any = kwargs.get("ref_conn")
    event_id: Any = kwargs.get("event_id")
    payload: Any = kwargs.get("payload")
    for value in (*args, *kwargs.values()):
        if conn is None and hasattr(value, "execute"):
            conn = value
        elif isinstance(value, int) and not isinstance(value, bool):
            event_id = event_id if event_id is not None else value
        elif isinstance(value, Mapping) and "event_id" in value:
            event_id = event_id if event_id is not None else value["event_id"]
            payload = payload if payload is not None else value.get("payload")
        elif isinstance(value, Mapping) and "entity_id" in value:
            payload = payload if payload is not None else value
        elif hasattr(value, "event_id"):
            event_id = event_id if event_id is not None else value.event_id
            payload = payload if payload is not None else getattr(value, "payload", None)
    if conn is None or event_id is None or not isinstance(payload, Mapping):
        raise TypeError(
            "test handler: no stdref connection, event ID or payload in the handler arguments "
            f"{[type(v).__name__ for v in (*args, *kwargs.values())]}"
        )
    return conn, int(event_id), payload


def create_entity(*args: Any, **kwargs: Any) -> None:
    conn, event_id, payload = _parts(args, kwargs)
    conn.execute(INSERT_CALL, [event_id, os.getpid()])
    conn.execute(INSERT_ENTITY, [payload["entity_id"], payload["entity_type"], event_id])


def create_entity_slow(*args: Any, **kwargs: Any) -> None:
    conn, event_id, payload = _parts(args, kwargs)
    conn.execute(INSERT_CALL, [event_id, os.getpid()])
    conn.execute("SELECT pg_sleep(0.05)")
    conn.execute(INSERT_ENTITY, [payload["entity_id"], payload["entity_type"], event_id])


def fail_entity(*args: Any, **kwargs: Any) -> None:
    raise RuntimeError(FAIL_MESSAGE)


HANDLERS = {ACTION_CREATE: create_entity, ACTION_SLOW: create_entity_slow, ACTION_FAIL: fail_entity}
_registered = False


def prepare_work_db(refdb: Any, work_db: Any) -> None:
    """Test setup on the test's own stdwork, as std_admin.

    - The test actions go into `work.action_type` with `applies_to_ref = true` (an event with an
      unknown action fails on the foreign key, P0-S04 SQL). P0-S04 T04 adds its test action the
      same way.
    - Every test gets a fresh `stdwork_<rand>` (03 §3) but shares the session's `stdref`, so two
      tests would both write event 1 and the second would find it in `ref.applied_event` already.
      The event identity is restarted above every event ID applied in this `stdref` so far. In a
      real install there is one stdwork, and its event IDs never repeat.
    - The handler call log (`p0_s05_test.handler_call`, see INSERT_CALL) is created in stdref, in a
      schema of its own, so `public` and `ref` and their grants stay as the fixture left them.
    """
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
        ref.execute("CREATE SCHEMA IF NOT EXISTS p0_s05_test")
        ref.execute(
            "CREATE TABLE IF NOT EXISTS p0_s05_test.handler_call "
            "(event_id bigint NOT NULL, pid int NOT NULL)"
        )
        ref.execute("GRANT USAGE ON SCHEMA p0_s05_test TO std_app")
        ref.execute("GRANT SELECT, INSERT ON p0_s05_test.handler_call TO std_app")
        row = ref.execute("SELECT coalesce(max(event_id), 0) FROM ref.applied_event").fetchone()
    with psycopg.connect(work_db.admin_url(), autocommit=True) as work:
        # Also above the events a migrated stdwork already holds (P1-S01 seed events).
        held = work.execute("SELECT coalesce(max(event_id), 0) FROM work.decision_event").fetchone()
        start = max(row[0] if row else 0, held[0] if held else 0) + 1
        for action in HANDLERS:
            work.execute(
                "INSERT INTO work.action_type (code, applies_to_ref) VALUES (%s, true)", [action]
            )
        work.execute(
            sql.SQL("ALTER TABLE work.decision_event ALTER COLUMN event_id RESTART WITH {}").format(
                sql.Literal(start)
            )
        )


def cleanup_ref(refdb: Any, entity_ids: list[int], event_ids: list[int]) -> None:
    """Remove this test's rows from the shared session `stdref`, as std_admin, so later tests
    find it as the fixture left it (P0-S04 T05/T06 roll back for the same reason)."""
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
        ref.execute("DELETE FROM ref.entity WHERE entity_id = ANY(%s)", [entity_ids])
        ref.execute("DELETE FROM ref.applied_event WHERE event_id = ANY(%s)", [event_ids])
        ref.execute("DELETE FROM p0_s05_test.handler_call WHERE event_id = ANY(%s)", [event_ids])


def handler_calls(refdb: Any, event_ids: list[int]) -> dict[int, int]:
    """Committed create-handler runs per event ID (0 for an event never run)."""
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
        rows = ref.execute(
            "SELECT event_id, count(*) FROM p0_s05_test.handler_call WHERE event_id = ANY(%s) "
            "GROUP BY event_id",
            [event_ids],
        ).fetchall()
    return dict.fromkeys(event_ids, 0) | dict(rows)


def handler_pids(refdb: Any, event_ids: list[int]) -> set[int]:
    """The process IDs that ran a committed create handler for these events."""
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
        rows = ref.execute(
            "SELECT DISTINCT pid FROM p0_s05_test.handler_call WHERE event_id = ANY(%s)",
            [event_ids],
        ).fetchall()
    return {pid for (pid,) in rows}


def register_all() -> None:
    """Register every test handler once per process."""
    global _registered
    if _registered:
        return
    from standard.events import register_handler

    for action, handler in HANDLERS.items():
        register_handler(action, handler)
    _registered = True


if __name__ == "__main__":
    register_all()
    from standard.cli import main

    sys.exit(main(sys.argv[1:]))
