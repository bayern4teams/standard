"""Numbered-SQL migration runner (02-stack-and-layout.md §5).

Files are `<db>/<NNNN>_<slug>.sql` under `src/standard/migrations`. Each file runs in one
transaction. `public.schema_migrations` in each database records the SHA-256 of every applied
file; an applied file that changed aborts the run. One advisory lock per database serialises
parallel runs. A migration statement that waits longer than `lock_timeout` for a lock fails and
names the sessions that hold locks (a reader's open transaction blocks ALTER TABLE).
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from standard.db import lockwait

DATABASES = ("stdref", "stdwork")
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
_FILE = re.compile(r"(\d{4})_(.+)\.sql")
_NO_TRANSACTION = "-- no-transaction"

# The lock key and table name are fixed text, not discovered names (02 §6).
_LOCK = "SELECT pg_advisory_lock(hashtext('std.migrate'))"
_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS public.schema_migrations (
  version int PRIMARY KEY,
  slug text NOT NULL,
  sha256 text NOT NULL,
  applied_at timestamptz NOT NULL DEFAULT now(),
  applied_by text NOT NULL
)"""
# Locks held by other sessions on user tables of this database: who to end or wait for.
_HOLDERS = """
SELECT DISTINCT a.pid, a.usename, a.application_name, a.state
FROM pg_locks l JOIN pg_stat_activity a USING (pid) JOIN pg_class c ON c.oid = l.relation
WHERE l.granted AND l.locktype = 'relation' AND a.datname = current_database()
  AND a.pid <> pg_backend_pid()
  AND c.relnamespace NOT IN ('pg_catalog'::regnamespace, 'information_schema'::regnamespace,
                             'pg_toast'::regnamespace)
ORDER BY a.pid"""
_INSERT = (
    "INSERT INTO public.schema_migrations (version, slug, sha256, applied_by) "
    "VALUES (%s, %s, %s, current_user)"
)


class MigrationError(Exception):
    """A migration run that cannot continue; the message names the fix (J11)."""


@dataclass(frozen=True)
class Migration:
    db: str
    version: int
    slug: str
    sha256: str
    text: str


def migrations_dir() -> Path:
    # STD_MIGRATIONS_DIR is a test seam (10-phase-0.md P0-S04-T02), not a setting.
    override = os.environ.get("STD_MIGRATIONS_DIR")
    return Path(override) if override else MIGRATIONS_DIR


def load(db: str, root: Path) -> list[Migration]:
    """The migration files of one database under `root`, in version order."""
    folder = root / db
    if not folder.is_dir():
        raise MigrationError(
            f"migrations folder {folder} not found. Fix: STD_MIGRATIONS_DIR must hold the "
            f"folders {' and '.join(DATABASES)}; unset it to use the built-in migrations"
        )
    found = []
    for path in sorted(folder.glob("*")):
        match = _FILE.fullmatch(path.name)
        if not match:
            if path.suffix.lower() == ".sql":
                raise MigrationError(
                    f"{path} is not named like a migration. Fix: rename it to NNNN_slug.sql "
                    "(4 digits, an underscore, a name, and a lower-case .sql)"
                )
            continue
        raw = path.read_bytes()
        try:
            text = raw.decode()
        except UnicodeDecodeError as exc:
            raise MigrationError(
                f"{path} is not valid UTF-8 ({exc.reason} at byte {exc.start}). "
                "Fix: save the file as UTF-8"
            ) from exc
        found.append(Migration(db, int(match[1]), match[2], hashlib.sha256(raw).hexdigest(), text))
    return found


def database_url(admin_url: str, app_url: str) -> str:
    """The admin credentials on the database that the app URL names."""
    return make_conninfo(admin_url, dbname=conninfo_to_dict(app_url)["dbname"])


def applied(conn: psycopg.Connection[Any]) -> dict[int, str]:
    """version -> sha256 of the applied migrations; empty when the table does not exist yet."""
    if conn.execute("SELECT to_regclass('public.schema_migrations')").fetchone() == (None,):
        return {}
    rows = conn.execute("SELECT version, sha256 FROM public.schema_migrations").fetchall()
    return {v: h for v, h in rows}


def check_unchanged(files: list[Migration], done: dict[int, str]) -> None:
    for m in files:
        if m.version in done and done[m.version] != m.sha256:
            raise MigrationError(
                f"migration {m.version:04d} of {m.db} was edited after it was applied; "
                "add a new migration instead (restore the original file with `git checkout`)"
            )


def _lock_timeout_error(
    conn: psycopg.Connection[Any], m: Migration, timeout: str
) -> MigrationError:
    # ponytail: the blocked statement has ended when this runs, so the blockers cannot be asked
    # for; every session holding a lock on a user table is listed. Upgrade: a watcher connection
    # that records pg_blocking_pids while the statement waits.
    holders = conn.execute(_HOLDERS).fetchall()
    who = "; ".join(
        f"pid {pid} (user {user}, application {app or '-'}, {state})"
        for pid, user, app, state in holders
    )
    return MigrationError(
        f"{m.db} migration {m.version:04d}_{m.slug}.sql waited more than {timeout} for a lock. "
        f"Sessions holding locks: {who or 'none found (they may have just ended)'}. "
        "Fix: ask the owner to commit or roll back, or end the session with "
        "`SELECT pg_terminate_backend(<pid>)`, then run `std db migrate` again"
    )


def migrate(db: str, url: str, root: Path, lock_timeout: str = "10s", lock_wait_s: int = 60) -> int:
    """Apply the pending migrations of `db` on the database at `url`. Returns how many ran.

    Waiting for the advisory lock (another `std db migrate`) is the shared bounded wait
    (#285-9): after `lock_wait_s` it names the holder's pid, says to retry, and exits nonzero.
    Waiting for a table lock inside a migration fails after `lock_timeout`."""
    files = load(db, root)
    with psycopg.connect(url, autocommit=True) as conn:
        # held until the connection closes
        lockwait.acquire(
            conn,
            _LOCK,
            [],
            name=f"std.migrate of {db}",
            holder=lockwait.key_holder("std.migrate"),
            url=url,
            wait_s=lock_wait_s,
        )
        conn.execute("SELECT set_config('lock_timeout', %s, false)", [lock_timeout])
        conn.execute(_CREATE_TABLE)
        done = applied(conn)
        check_unchanged(files, done)
        pending = [m for m in files if m.version not in done]
        for m in pending:
            # Migration files are repository code, not discovered names (02 §6).
            body = sql.SQL(m.text)
            record = (m.version, m.slug, m.sha256)
            try:
                if m.text.split("\n", 1)[0].strip() == _NO_TRANSACTION:
                    # Postgres allows CREATE INDEX CONCURRENTLY only as a single statement outside
                    # a transaction, so the file and its row are not atomic.
                    conn.execute(body)
                    conn.execute(_INSERT, record)
                else:
                    with conn.transaction():
                        conn.execute(body)
                        conn.execute(_INSERT, record)
            except psycopg.errors.LockNotAvailable as exc:
                raise _lock_timeout_error(conn, m, lock_timeout) from exc
            except psycopg.Error as exc:
                raise MigrationError(
                    f"{db} migration {m.version:04d}_{m.slug}.sql failed: {type(exc).__name__} "
                    f"(SQLSTATE {exc.sqlstate}): {exc}. "
                    "Fix: correct the SQL in that file and run again"
                ) from exc
    return len(pending)


def status(db: str, url: str, root: Path) -> list[str]:
    """One line per migration file: `<db> <NNNN> <slug> applied|pending|edited <sha256>`."""
    files = load(db, root)
    with psycopg.connect(url, autocommit=True) as conn:
        done = applied(conn)
    lines = []
    for m in files:
        state = "pending" if m.version not in done else "applied"
        if state == "applied" and done[m.version] != m.sha256:
            state = "edited"
        lines.append(f"{m.db} {m.version:04d} {m.slug} {state} {m.sha256}")
    return lines
