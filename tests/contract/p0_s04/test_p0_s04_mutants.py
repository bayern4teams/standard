"""P0-S04 extra tests T90-T92: the migration runner's lock paths (mutation gate RT-ALL-02 rerun
2026-12-07: `db/migrate.py` 0.854 < 0.90 — SURVIVORS.md names the 17 no-test mutants of
`_lock_timeout_error` and the six `_lock_timeout_error(...)` call-site survivors, plus the
`key_holder("std.migrate")` survivor; no accepted test drove the LockNotAvailable branch, so the
whole timeout path never executed). These tests drive real lock waits on the locked fixtures
(03 §4: real containers, no mocks) and pin the coded message the path produces.

Expected texts are the module's own contract read from the plan's promise in the module docstring
(02 §5: "a migration statement that waits longer than `lock_timeout` for a lock fails and names the
sessions that hold locks") and decision #285-9 (the bounded advisory wait names the holder's pid
and exits nonzero); the holder pid/user/state are read live, the format literals are the test's
own. `standard.*` is imported inside the test bodies (03 §2).
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest
from support.cli import run_std
from support.containers import WorkDb, write_env

# T90's own short timeout: the wait the test actually takes, nothing longer (L5).
LOCK_TIMEOUT = "0.4s"
HOLDER_APP_A = "p0_s04_t90_holder_a"
# Holder B deliberately has the EMPTY application_name: its rendering `-` in the message pins the
# `{app or '-'}` arm of the helper's line format.
HOLDER_APP_B = ""
# The advisory key T93's holder sits on: a session on an advisory lock holds no relation lock, so
# the helper's `_HOLDERS` query (relation locks only) finds nobody and the message must say so.
ADVISORY_KEY = 799_001


def _holder(url: str, app: str, table: str) -> tuple[psycopg.Connection[None], int]:
    """A second session that holds ACCESS EXCLUSIVE on its own user table until closed:
    CREATE TABLE committed, then LOCK TABLE in a second transaction it never commits (a
    reader's open transaction blocks ALTER TABLE, 02 §5). The commit is what makes the table
    visible to the migrate session — an uncommitted table is a missing table, not a lock."""
    conn = psycopg.connect(url, application_name=app, autocommit=True)
    conn.execute(f"CREATE TABLE public.{table} (x int)")
    conn.autocommit = False
    conn.execute(f"LOCK TABLE public.{table} IN ACCESS EXCLUSIVE MODE")
    pid = conn.execute("SELECT pg_backend_pid()").fetchone()[0]
    return conn, int(pid)


def _migrations_root(tmp_path: Path, name: str, sql: str) -> Path:
    """A STD_MIGRATIONS_DIR root holding only `stdwork/<name>` (load() reads root/db; the
    applied versions of the fixture's database are untouched by this one extra file)."""
    root = tmp_path / "migrations"
    (root / "stdwork").mkdir(parents=True)
    (root / "stdwork" / name).write_text(sql, encoding="utf-8")
    return root


def _rows(url: str) -> list[tuple[object, ...]]:
    with psycopg.connect(url, autocommit=True) as conn:
        return list(
            conn.execute(
                "SELECT version, slug, sha256 FROM public.schema_migrations ORDER BY version"
            ).fetchall()
        )


# --------------------------------------------------------------------------- T90


def test_P0_S04_T90_lock_timeout_error_names_holder_and_timeout(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    """Two competing holders block one pending migration; the runner must raise the coded
    MigrationError naming the file, the timeout, every holder session and the fix (kills the
    17 `_lock_timeout_error` no-test mutants and the six call-site survivors: the whole helper
    and its raise execute, and the message is compared in full)."""
    from standard.db.migrate import MigrationError, migrate

    work_db: WorkDb = request.getfixturevalue("work_db")
    url = work_db.admin_url()
    before = _rows(url)

    holder_a, pid_a = _holder(url, HOLDER_APP_A, "p0_s04_mut_a")
    holder_b, pid_b = _holder(url, HOLDER_APP_B, "p0_s04_mut_b")
    try:
        # The holder facts as pg_stat_activity sees them right now (the message's inputs).
        with psycopg.connect(url, autocommit=True) as observer:
            seen = observer.execute(
                "SELECT pid, usename, application_name, state FROM pg_stat_activity "
                "WHERE pid = ANY(%s) ORDER BY pid",
                ([pid_a, pid_b],),
            ).fetchall()
        assert {p for p, *_ in seen} == {pid_a, pid_b}, f"holders not visible: {seen}"
        who = "; ".join(
            f"pid {pid} (user {user}, application {app or '-'}, {state})"
            for pid, user, app, state in seen
        )
        root = _migrations_root(
            tmp_path, "0099_lock_probe.sql", "ALTER TABLE public.p0_s04_mut_a ADD COLUMN y int"
        )

        with pytest.raises(MigrationError) as raised:
            migrate("stdwork", url, root, lock_timeout=LOCK_TIMEOUT, lock_wait_s=10)

        assert str(raised.value) == (
            f"stdwork migration 0099_lock_probe.sql waited more than {LOCK_TIMEOUT} for a lock. "
            f"Sessions holding locks: {who}. "
            "Fix: ask the owner to commit or roll back, or end the session with "
            "`SELECT pg_terminate_backend(<pid>)`, then run `std db migrate` again"
        )
        assert isinstance(raised.value.__cause__, psycopg.errors.LockNotAvailable), (
            f"the error was not raised from the lock error: {raised.value.__cause__!r}"
        )
        assert _rows(url) == before, "the timed-out migration was recorded in schema_migrations"
        with psycopg.connect(url, autocommit=True) as conn:
            columns = conn.execute(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'p0_s04_mut_a' AND column_name = 'y'"
            ).fetchone()
        assert columns == (0,), "the blocked ALTER still changed the table"
    finally:
        holder_a.close()
        holder_b.close()


# --------------------------------------------------------------------------- T91


def test_P0_S04_T91_advisory_lock_wait_gives_up_after_the_bound(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    """A competing session holds the `std.migrate` advisory lock; `std db migrate` waits
    `STD_LOCK_WAIT_S` (#285-9), then prints the coded give-up line and exits nonzero.

    The line names the holder `unknown (it may have just ended)`: `lockwait.key_holder` matches
    `pg_locks` rows with `classid = 0`, but `pg_advisory_lock(hashtext('std.migrate'))` stores
    `classid = 4294967295` because the hashtext of this key is negative (-893010330 on PG 17, so
    the sign-extended bigint's high word is 0xFFFFFFFF). The holder lookup can therefore never
    fire for this key — the assertion pins what the accepted code observably does, and the
    finding is a lead/owner item in `evidence/P0-S04/progress.md`; when the predicate is fixed,
    this test must name the real pid (it kills the `key_holder("std.migrate")` argument mutant
    then). It kills the give-up line itself: name, bound, wording, exit code."""
    work_db: WorkDb = request.getfixturevalue("work_db")
    url = work_db.admin_url()
    env = write_env(tmp_path / "env", refdb=work_db.server, work_db=work_db.name)

    holder = psycopg.connect(url, application_name="p0_s04_t91_advisory")
    holder.execute("SELECT pg_advisory_lock(hashtext('std.migrate'))")
    try:
        before = _rows(url)

        r = run_std(
            ["db", "migrate", "--target", "stdwork"],
            env,
            extra_env={"STD_LOCK_WAIT_S": "1"},
        )
        assert r.returncode == 1, f"exit {r.returncode}:\n{(r.stdout or '') + (r.stderr or '')}"
        lines = (r.stderr or "").splitlines()
        assert (
            "error: std.migrate of stdwork lock: this command waited 1 s for the lock and "
            "gives up; the lock is held by server pid unknown (it may have just ended). "
            "Fix: retry later, after the holding command ends." in lines
        ), f"stderr lines:\n{lines}"
        assert _rows(url) == before, "the give-up run changed schema_migrations"
    finally:
        holder.close()


# --------------------------------------------------------------------------- T92


def test_P0_S04_T92_cli_lock_timeout_exits_1_with_the_coded_message(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    """End-to-end exit path: with the production `lock_timeout` (10 s, the module default) a
    blocked migration makes `std db migrate` exit nonzero with the coded error line on stderr,
    naming the file, the timeout and the holder pid."""
    work_db: WorkDb = request.getfixturevalue("work_db")
    url = work_db.admin_url()
    env = write_env(tmp_path / "env", refdb=work_db.server, work_db=work_db.name)

    holder, pid = _holder(url, "p0_s04_t92_holder", "p0_s04_mut_t92")
    try:
        root = _migrations_root(
            tmp_path, "0099_cli_lock.sql", "ALTER TABLE public.p0_s04_mut_t92 ADD COLUMN y int"
        )
        before = _rows(url)
        r = run_std(
            ["db", "migrate", "--target", "stdwork"],
            env,
            extra_env={"STD_MIGRATIONS_DIR": str(root)},
        )
        assert r.returncode != 0, "`std db migrate` on a blocked table exited 0"
        text = (r.stdout or "") + (r.stderr or "")
        assert (
            "error: stdwork migration 0099_cli_lock.sql waited more than 10s for a lock. " in text
        ), text
        assert f"pid {pid} (user " in text, text
        assert "pg_terminate_backend" in text, text
        assert _rows(url) == before, "the timed-out CLI run changed schema_migrations"
    finally:
        holder.close()


# --------------------------------------------------------------------------- T93


def test_P0_S04_T93_lock_timeout_names_none_found_when_no_relation_lock_holder(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    """The blocker sits on an ADVISORY lock, which `_HOLDERS` (relation locks only, 02 §5)
    cannot see; the message must then say `none found (they may have just ended)` instead of an
    empty list — the honest no-holder arm of the helper (kills the message-literal mutants of
    that fallback, which no other scenario of the path reaches)."""
    from standard.db.migrate import MigrationError, migrate

    work_db: WorkDb = request.getfixturevalue("work_db")
    url = work_db.admin_url()
    before = _rows(url)

    holder = psycopg.connect(url, application_name="p0_s04_t93_advisory_holder", autocommit=True)
    holder.execute("SELECT pg_advisory_lock(%s)", [ADVISORY_KEY])
    try:
        root = _migrations_root(
            tmp_path,
            "0098_advisory_probe.sql",
            f"SELECT pg_advisory_lock({ADVISORY_KEY})",
        )
        with pytest.raises(MigrationError) as raised:
            migrate("stdwork", url, root, lock_timeout=LOCK_TIMEOUT, lock_wait_s=10)
        assert str(raised.value) == (
            f"stdwork migration 0098_advisory_probe.sql waited more than {LOCK_TIMEOUT} "
            "for a lock. Sessions holding locks: none found (they may have just ended). "
            "Fix: ask the owner to commit or roll back, or end the session with "
            "`SELECT pg_terminate_backend(<pid>)`, then run `std db migrate` again"
        )
        assert isinstance(raised.value.__cause__, psycopg.errors.LockNotAvailable), (
            f"the error was not raised from the lock error: {raised.value.__cause__!r}"
        )
        assert _rows(url) == before, "the timed-out migration was recorded in schema_migrations"
    finally:
        holder.close()
