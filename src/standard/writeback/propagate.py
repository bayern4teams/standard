"""Propagation of mapping changes to the source databases (40-phase-3.md P3-S07; design.md D18).

A command that changes current mappings (`review pull`, `entity merge`, `release apply`) ends by
calling `propagate` with the bindings it changed, each with the event that changed it. For a
binding of write mode D or W with a confirmed column action, `ddl.apply` runs: it is idempotent
and updates only the rows that differ (P1-S09, P1-S12), so the corrected values and the history of
an in-place binding follow too (D17). Mode R writes nothing and says so.

A failure (the source is down, the DBA has not run the script) never rolls back the mapping change:
the binding goes to `work.writeback_pending` and `std writeback apply --pending` retries it. The
binding is marked there before the write (a killed command leaves the row) and cleared after a
success, unless another run marked it again since this run read the mapping. Runs on one binding
are serialised by a lock, so each writes the mapping current when it starts (red team round 1).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import psycopg

from standard.config import Settings
from standard.db import lockwait
from standard.writeback import ddl

STDWORK_ONLY = "results in stdwork only"
ELIGIBLE_SQL = (
    "SELECT d.write_mode, b.status = 'confirmed' AND a.status = 'confirmed' "
    "FROM work.source_binding b JOIN work.source_db d USING (db_id) "
    "LEFT JOIN work.column_action a ON a.binding_id = b.binding_id WHERE b.binding_id = %s"
)
PENDING_SQL = (
    "INSERT INTO work.writeback_pending (binding_id, reason) VALUES (%s, %s) "
    "ON CONFLICT (binding_id) DO UPDATE SET reason = EXCLUDED.reason, since = now()"
)
STARTED = (
    "write-back started and not finished: the command is still running or was interrupted. "
    "Fix: run `std writeback apply --pending`"
)
LOCK_CLASS = 0x575042  # advisory lock of propagate per binding; `pg.LOCK_CLASS` is the apply's own
LOCK_SQL = "SELECT pg_advisory_lock(%s, %s::int)"
NOW_SQL = "SELECT clock_timestamp()"
CLEAR_SQL = "DELETE FROM work.writeback_pending WHERE binding_id = %s"
# The row is cleared only if nobody re-marked it after this run read the mapping (since <= start).
CLEAR_DONE_SQL = "DELETE FROM work.writeback_pending WHERE binding_id = %s AND since <= %s"
LIST_SQL = "SELECT binding_id FROM work.writeback_pending ORDER BY binding_id"
OF_EVENT_SQL = (
    "SELECT DISTINCT o.binding_id FROM work.value_mapping m "
    "JOIN work.observed_value o USING (value_id) WHERE m.event_id = %s"
)


def of_event(work: psycopg.Connection[Any], event_id: int) -> dict[int, int]:
    """The bindings whose mappings the event changed, each with that event."""
    return {r[0]: event_id for r in work.execute(OF_EVENT_SQL, [event_id]).fetchall()}


def propagate(settings: Settings, changed: Mapping[int, int | None]) -> tuple[str, int]:
    """Write back every binding of `changed` ({binding_id: triggering event, or None for a retry}).
    Returns the lines for the command's output and the number of bindings that failed."""
    from standard.cli import redact  # lazy: cli imports the commands that call this module

    lines, failed = [], 0
    with psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work:
        for binding_id, trigger in sorted(changed.items()):
            mode, confirmed = work.execute(ELIGIBLE_SQL, [binding_id]).fetchone()  # type: ignore[misc]
            if mode not in ("D", "W") or not confirmed:
                work.execute(CLEAR_SQL, [binding_id])  # nothing to write, so nothing to retry
                lines.append(
                    f"binding {binding_id}: nothing written (write mode {mode or 'not confirmed'}, "
                    f"column action {'confirmed' if confirmed else 'not confirmed'}): "
                    f"{STDWORK_ONLY}"
                )
                continue
            # Marked before the write, so a killed command leaves the row (F3); the lock makes
            # concurrent runs write one after the other, each the mapping it reads (F1). The wait
            # is the shared bounded one (#285-9): it gives up naming the holder, and the STARTED
            # row stays for `std writeback apply --pending` to retry.
            work.execute(PENDING_SQL, [binding_id, STARTED])
            lockwait.acquire(
                work,
                LOCK_SQL,
                [LOCK_CLASS, binding_id],
                name=f"write-back of binding {binding_id}",
                holder=lockwait.pair_holder(LOCK_CLASS, binding_id),
                url=settings.std_work_url.get_secret_value(),
                wait_s=settings.std_lock_wait_s,
            )
            try:
                started = work.execute(NOW_SQL).fetchone()[0]  # type: ignore[index]
                lines.append(ddl.apply(settings, binding_id, trigger=trigger))
            except Exception as exc:  # ponytail: any failure keeps the mapping change; retried
                reason = f"{type(exc).__name__}: {redact(str(exc), settings)}"
                work.execute(PENDING_SQL, [binding_id, reason])
                failed += 1
                lines.append(
                    f"binding {binding_id}: write-back failed and is kept in "
                    "work.writeback_pending. Fix: start the source database, then run "
                    "`std writeback apply --pending`. "
                    f"Detail: {reason}"
                )
            else:
                work.execute(CLEAR_DONE_SQL, [binding_id, started])
            finally:
                work.execute("SELECT pg_advisory_unlock(%s, %s::int)", [LOCK_CLASS, binding_id])
    return "\n".join(lines), failed


def run_pending(settings: Settings) -> tuple[str, int]:
    """`std writeback apply --pending`: retry every binding in `work.writeback_pending`."""
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        pending = {r[0]: None for r in work.execute(LIST_SQL).fetchall()}
    if not pending:
        return "no binding is waiting for write-back", 0
    return propagate(settings, pending)
