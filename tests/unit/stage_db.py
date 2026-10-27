"""A fresh migrated stdref per test for the unit tests of `std refdata load` (P0-S07).

The same database setup as the contract tests of the step (`tests/contract/p0_s07`): a new
database `stdref_t<hex>` with the rules and extensions of docker/refdb/init, migrated by
`std db migrate --target stdref`, and a `.env` that points STD_REF_URL at it and STD_DATA_DIR at
the test's folder. A first load makes a release active, so tests that share a database would change
each other's outcome.
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import psycopg
from psycopg import sql
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env


def out(r: CompletedProcess[str]) -> str:
    return (r.stdout or "") + (r.stderr or "")


@contextlib.contextmanager
def fresh_stdref(
    refdb: PgServer, work_db: WorkDb, folder: Path, data_dir: Path
) -> Iterator[tuple[Path, str]]:
    """Yields (.env path, admin URL of the new database). Dropped afterwards."""
    name = f"stdref_t{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
    try:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
            conn.execute(
                sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident)
            )
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO stdref_reader").format(ident))
        with psycopg.connect(refdb.admin_url(name), autocommit=True) as conn:
            for ext in ("vector", "pg_trgm", "unaccent", "btree_gist"):
                conn.execute(
                    sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(sql.Identifier(ext))
                )
        env = write_env(folder, refdb=refdb, work_db=work_db.name)
        lines = []
        for ln in env.read_text(encoding="utf-8").splitlines():
            if ln.startswith("STD_DATA_DIR="):
                ln = f"STD_DATA_DIR={data_dir}"
            elif ln.startswith("STD_REF_URL="):
                ln = f"STD_REF_URL={refdb.app_url(name)}"
            lines.append(ln)
        env.write_text("\n".join(lines) + "\n", encoding="utf-8")
        env.chmod(0o600)
        r = run_std(["db", "migrate", "--target", "stdref"], env)
        assert r.returncode == 0, f"`std db migrate --target stdref` on {name}:\n{out(r)[-2000:]}"
        yield env, refdb.admin_url(name)
    finally:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


def load(env: Path, source: str, version: str) -> CompletedProcess[str]:
    return run_std(["refdata", "load", "--source", source, "--version", version], env)


def query(url: str, text: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(url, autocommit=True) as conn:
        return [tuple(r) for r in conn.execute(text, params).fetchall()]
