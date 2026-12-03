"""Decision events and the outbox (10-phase-0.md P0-S05; design.md D20a, D35).

Every state change of a decision is first written as a row of `work.decision_event` by `record`.
An event whose action has `applies_to_ref` also gets a `work.outbox_state` row. `apply_pending`
then carries those events to `stdref` by running the handler registered for the action. The two
databases cannot share a transaction, so `ref.applied_event` makes each event idempotent: a crash
between the stdref commit and the stdwork update is repaired by the next run.

Handler interface: `register_handler(action, handler)` with `handler(ref_conn, event_id, payload)`.
`ref_conn` is the stdref connection inside the transaction of this event; the handler must not
commit. `payload` is the event's payload. A handler is idempotent and uses only the IDs in the
payload (so `allocate_entity_ids` runs before `record`).

Test seam (the only one allowed in `src/`, 10-phase-0.md P0-S05 T03): if the environment variable
`STD_TEST_CRASH_AFTER_REF_COMMIT` is exactly "1" (the value T03 sets; "0", "false", a space and the
empty string are inert), `apply_pending` exits the process right after the stdref commit of an
event and before the stdwork update. It is inert otherwise.

Work-side step: `register_work_handler(action, handler)` with `handler(work_conn, event_id,
payload)`. It runs after the stdref commit (also for an event already in `ref.applied_event`),
in the same stdwork transaction that marks the event applied, so a failed apply leaves the work
side unchanged and a crash in between is repaired by the next run. It must be idempotent.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import psycopg
from psycopg.types.json import Jsonb

from standard.config import Settings
from standard.db import lockwait

Handler = Callable[[psycopg.Connection[Any], int, dict[str, Any]], None]
_HANDLERS: dict[str, Handler] = {}
WorkHandler = Callable[[psycopg.Connection[Any], int, dict[str, Any]], None]
_WORK_HANDLERS: dict[str, WorkHandler] = {}

CRASH_VAR = "STD_TEST_CRASH_AFTER_REF_COMMIT"

# The queries are module constants: they read as the schema they touch, and a test sees a wrong
# one fail on the database, not in a text comparison.
INSERT_EVENT_SQL = (
    "INSERT INTO work.decision_event "
    "(actor, actor_type, action, subject_kind, subject_id, reason, evidence, payload) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING event_id"
)
INSERT_OUTBOX_SQL = (
    "INSERT INTO work.outbox_state (event_id) "
    "SELECT %s FROM work.action_type WHERE code = %s AND applies_to_ref"
)
NEXTVAL_SQL = "SELECT nextval('ref.entity_id_seq') FROM generate_series(1, %s)"
IS_APPLIED_SQL = "SELECT 1 FROM ref.applied_event WHERE event_id = %s"
INSERT_APPLIED_SQL = "INSERT INTO ref.applied_event (event_id) VALUES (%s)"
FAILED_SQL = (
    "UPDATE work.outbox_state SET attempts = attempts + 1, last_error = %s WHERE event_id = %s"
)
DONE_SQL = "UPDATE work.outbox_state SET applied_at = now() WHERE event_id = %s"

# One applier at a time (#185): a session lock in stdwork, held until the connection closes, so
# "stop at the first failing event" holds across processes. A second applier waits here.
APPLIER_LOCK_SQL = "SELECT pg_advisory_lock(hashtext('std.events.apply'))"

# The next event to apply: the lowest event_id with applied_at NULL that no other process holds.
# SKIP LOCKED is what lets two `std events apply` processes share the queue (T06).
NEXT_SQL = (
    "SELECT o.event_id, e.action, e.payload FROM work.outbox_state o "
    "JOIN work.decision_event e USING (event_id) WHERE o.applied_at IS NULL "
    "ORDER BY o.event_id LIMIT 1 FOR UPDATE OF o SKIP LOCKED"
)


@dataclass(frozen=True)
class Actor:
    name: str
    type: Literal["human", "agent", "rule", "system"]


@dataclass(frozen=True)
class ApplyReport:
    """What one `apply_pending` call did. `failed_event` and `error` are set when a handler failed
    (processing stopped there); `skipped` counts events already in `ref.applied_event`."""

    applied: int = 0
    skipped: int = 0
    failed_event: int | None = None
    error: str | None = None


def register_work_handler(action: str, handler: WorkHandler) -> None:
    """Register the work-side step of an action (once per action, like `register_handler`)."""
    if _WORK_HANDLERS.setdefault(action, handler) is not handler:
        raise ValueError(
            f"a different work handler is already registered for action {action!r}. "
            "Fix: register each action once, in the module of the step that introduces it."
        )


def register_handler(action: str, handler: Handler) -> None:
    """Register the handler of an action. A second, different handler for it is a bug."""
    if _HANDLERS.setdefault(action, handler) is not handler:
        raise ValueError(
            f"a different handler is already registered for action {action!r}. "
            "Fix: register each action once, in the module of the step that introduces it."
        )


def record(
    work_conn: psycopg.Connection[Any],
    actor: Actor,
    action: str,
    subject_kind: str,
    subject_id: str,
    *,
    reason: str | None = None,
    evidence: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> int:
    """Write one decision event, and its outbox row if the action applies to `stdref`. Runs in the
    caller's transaction: the caller commits. Returns the event ID."""
    ((event_id,),) = work_conn.execute(
        INSERT_EVENT_SQL,
        [
            actor.name,
            actor.type,
            action,
            subject_kind,
            subject_id,
            reason,
            Jsonb(evidence or {}),
            Jsonb(payload or {}),
        ],
    ).fetchall()
    work_conn.execute(INSERT_OUTBOX_SQL, [event_id, action])
    return int(event_id)


def allocate_entity_ids(ref_conn: psycopg.Connection[Any], n: int) -> list[int]:
    """Take n IDs from `ref.entity_id_seq`. They go into the event payload before `record`, so the
    event fully describes the change (D20a). A sequence never rolls back: unused IDs are a gap."""
    rows = ref_conn.execute(NEXTVAL_SQL, [n]).fetchall()
    return [r[0] for r in rows]


def crash_requested() -> bool:
    """The test seam of the module docstring: true only when the variable is exactly "1"."""
    return os.environ.get(CRASH_VAR) == "1"


PENDING_ENTITY_SQL = (
    "SELECT o.event_id, e.action, e.subject_id FROM work.outbox_state o "
    "JOIN work.decision_event e USING (event_id) WHERE o.applied_at IS NULL AND ("
    "(e.action = 'entity.split' AND (e.payload->>'entity')::bigint = ANY(%(ids)s)) "
    "OR (e.action = 'entity.merge' AND ((e.payload->>'from')::bigint = ANY(%(ids)s) "
    "OR (e.payload->>'into')::bigint = ANY(%(into)s)))) ORDER BY o.event_id"
)


def pending_entity_events(
    work_conn: psycopg.Connection[Any], ids: list[int], into: list[int]
) -> list[tuple[int, str, str]]:
    """(event_id, action, subject) of the unapplied `entity.split` events of `ids` and the unapplied
    `entity.merge` events from `ids` or into `into`: once applied they change the status of those
    entities, so merge and split refuse before they record an event (one check for both)."""
    return [
        (r[0], r[1], r[2])
        for r in work_conn.execute(PENDING_ENTITY_SQL, {"ids": ids, "into": into}).fetchall()
    ]


def take_applier_lock(work_conn: psycopg.Connection[Any], settings: Settings | None = None) -> None:
    """Wait for, then hold, the one applier lock until `work_conn` closes. Call it before the
    `apply_pending` loop; it does not end the transaction, so the caller's next commit does.
    The wait is the shared bounded one (#285-9): after `STD_LOCK_WAIT_S` it names the holder's
    pid, says to retry, and exits nonzero. Without `settings` (unit tests) the default 60 s
    applies and the holder is not looked up."""
    lockwait.acquire(
        work_conn,
        APPLIER_LOCK_SQL,
        [],
        name="std.events.apply",
        holder=lockwait.key_holder("std.events.apply"),
        url=settings.std_work_url.get_secret_value() if settings else "",
        wait_s=settings.std_lock_wait_s if settings else 60,
    )


def apply_pending(
    ref_conn: psycopg.Connection[Any], work_conn: psycopg.Connection[Any], limit: int = 1000
) -> ApplyReport:
    """Apply up to `limit` pending events, oldest first, one stdref transaction each.

    Both connections must be in transaction mode (not autocommit) and the caller must have
    committed what it wants applied. On a handler error the event gets `attempts + 1` and
    `last_error`, and processing stops there: later events may depend on it. The report names it.

    The stop-at-first-failure order holds across processes only for callers that hold the applier
    lock (`take_applier_lock`) for their whole loop, as `std events apply` does (#185).
    """
    applied = skipped = 0
    for _ in range(limit):
        row = work_conn.execute(NEXT_SQL).fetchone()
        if row is None:
            break
        event_id, action, payload = row
        try:
            handler = _HANDLERS.get(action)
            if handler is None:
                raise LookupError(
                    f"no handler registered for action {action!r} in this process. "
                    "Fix: import the module of the step that introduces the action."
                )
            done = ref_conn.execute(IS_APPLIED_SQL, [event_id]).fetchone()
            if not done:
                handler(ref_conn, event_id, payload)
                ref_conn.execute(INSERT_APPLIED_SQL, [event_id])
            ref_conn.commit()
        except Exception as exc:
            ref_conn.rollback()
            error = f"{type(exc).__name__}: {exc}"
            work_conn.execute(FAILED_SQL, [error, event_id])
            work_conn.commit()
            return ApplyReport(applied, skipped, event_id, error)
        if done:
            skipped += 1
        else:
            applied += 1
        if crash_requested():
            os._exit(1)
        if action in _WORK_HANDLERS:
            _WORK_HANDLERS[action](work_conn, event_id, payload)
        work_conn.execute(DONE_SQL, [event_id])
        work_conn.commit()
    return ApplyReport(applied, skipped)
