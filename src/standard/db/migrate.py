"""Numbered-SQL migration runner (02-stack-and-layout.md §5).

Files are `<db>/<NNNN>_<slug>.sql` under `src/standard/migrations`. Each file runs in one
transaction. `public.schema_migrations` in each database records the SHA-256 of every applied
file; an applied file that changed aborts the run. One advisory lock per database serialises
parallel runs.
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


def migrate(db: str, url: str, root: Path) -> int:
    """Apply the pending migrations of `db` on the database at `url`. Returns how many ran."""
    files = load(db, root)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(_LOCK)  # held until the connection closes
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
            except psycopg.Error as exc:
                raise MigrationError(
                    f"{db} migration {m.version:04d}_{m.slug}.sql failed: {type(exc).__name__} "
                    f"(SQLSTATE {exc.sqlstate}): {exc.diag.message_primary or exc}. "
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
