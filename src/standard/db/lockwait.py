"""The ONE shared bounded advisory-lock wait (owner decision #285 item 9, 2026-11-18).

Every site that used to wait on an advisory lock without a limit runs through `acquire`: it
waits at most `wait_s` (the shared knob `STD_LOCK_WAIT_S`, default 60), and on timeout prints ONE
stderr line naming the lock, the holder's server backend pid and a retry, and exits nonzero.
`std ops backup` is excluded by the decision: it keeps its own `STD_BACKUP_LOCK_WAIT_S` wait and
its exit-6 path (`ops/backup.py::backup` never calls this module).

The holder is found in `pg_locks` on the lock's advisory key joined to `pg_stat_activity` of the
same database; the pid is the only identity the code records for a lock holder.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from typing import Any

import psycopg
from psycopg import sql

# F10 (P3-S09): Postgres does not see a dead client whose backend waits for a lock; without this
# the request of a killed command stays queued and blocks every later one.
CHECK_INTERVAL_SQL = "SELECT set_config('client_connection_check_interval', '1s', false)"
# Sessions granted the advisory lock matching the caller's predicate, in this database.
HOLDERS_SQL = sql.SQL(
    "SELECT l.pid FROM pg_locks l JOIN pg_stat_activity a USING (pid) "
    "WHERE l.locktype = 'advisory' AND l.granted AND a.datname = current_database() "
    "AND l.pid <> pg_backend_pid() AND {} ORDER BY l.pid"
)
# `hashtext` is signed int4 but `pg_locks.objid` carries the same bits read as unsigned oid;
# the mask compares them without relying on a sign-reinterpreting cast.
MASK = 4294967295
# (predicate, params) of a `pg_locks` row for one advisory key.
Holder = tuple[str, Sequence[Any]]


def key_holder(lock_key: str) -> Holder:
    """The holder predicate of a one-argument advisory lock taken with `hashtext(lock_key)`."""
    return "l.classid::bigint = 0 AND l.objid::bigint = (hashtext(%s)::bigint & %s)", (
        lock_key,
        MASK,
    )


def pair_holder(classid: int, objid: int) -> Holder:
    """The holder predicate of a two-argument advisory lock (`pg_advisory_lock(a, b)`)."""
    return "l.classid::bigint = %s AND l.objid::bigint = %s", (classid, objid)


def holder_pids(url: str, holder: Holder) -> list[int]:
    """The pids of the sessions holding the advisory lock, [] when none or stdwork is down."""
    if not url:
        return []
    try:
        with psycopg.connect(url, autocommit=True) as conn:
            rows = conn.execute(HOLDERS_SQL.format(sql.SQL(holder[0])), list(holder[1])).fetchall()
    except psycopg.Error:
        return []
    return [int(r[0]) for r in rows]


def acquire(
    conn: psycopg.Connection[Any],
    lock_sql: str,
    lock_params: Sequence[Any],
    *,
    name: str,
    holder: Holder,
    url: str,
    wait_s: int,
) -> None:
    """Take `lock_sql` on `conn`, waiting at most `wait_s` for it (decision #285-9).

    On timeout: one stderr line naming the lock, the holder's server pid and a retry, then
    `SystemExit(1)` (not an `Exception`, so the command handlers' redacted-failure catches
    cannot fold it). The caller holds the lock exactly as if it had run `lock_sql` itself.
    """
    conn.execute("SELECT set_config('lock_timeout', %s, false)", [f"{wait_s}s"])
    conn.execute(CHECK_INTERVAL_SQL)
    try:
        conn.execute(lock_sql, list(lock_params))
    except psycopg.errors.LockNotAvailable:
        who = ", ".join(str(p) for p in holder_pids(url, holder))
        print(
            f"error: {name} lock: this command waited {wait_s} s for the lock and gives up; "
            f"the lock is held by server pid {who or 'unknown (it may have just ended)'}. "
            "Fix: retry later, after the holding command ends.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None  # the lock error adds nothing the line above does not say
    # the bounded wait is over: the work behind the lock waits for its table locks as before
    conn.execute("SELECT set_config('lock_timeout', '0', false)")
