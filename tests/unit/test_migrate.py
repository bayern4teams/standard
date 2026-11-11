"""Unit tests of standard.db.migrate (02-stack-and-layout.md §5) against a real Postgres.

Each database test gets its own empty database on the session `refdb` container and a temporary
migrations folder, so the runner is tested on files the test controls.
"""

from __future__ import annotations

import hashlib
import shutil
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env
from support.evidence import REPO

from standard.db.migrate import (
    MigrationError,
    check_unchanged,
    database_url,
    load,
    migrate,
    status,
)

MIGRATIONS = REPO / "src" / "standard" / "migrations"
ROWS = "SELECT version, slug, sha256, applied_by FROM public.schema_migrations ORDER BY version"
LOCK = "SELECT pg_advisory_lock(hashtext('std.migrate'))"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def write(root: Path, name: str, text: str, db: str = "d") -> None:
    (root / db).mkdir(parents=True, exist_ok=True)
    (root / db / name).write_text(text, encoding="utf-8")


@pytest.fixture
def empty_db(refdb: PgServer) -> Iterator[str]:
    """The admin URL of a new empty database."""
    name = f"unit_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield refdb.admin_url(name)
    finally:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


def rows(url: str) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as conn:
        return list(conn.execute(ROWS).fetchall())


# --------------------------------------------------------------------------- files


def test_load_reads_numbered_sql_files_in_version_order(tmp_path: Path) -> None:
    write(tmp_path, "0002_second_one.sql", "SELECT 2;")
    write(tmp_path, "0001_first.sql", "SELECT 1;")
    write(tmp_path, "0010_tenth.sql", "SELECT 10;")
    write(tmp_path, "notes.txt", "x")
    write(tmp_path, "0003_x.sql.bak", "x")
    write(tmp_path, "0005_other.sql", "x", db="other")

    found = load("d", tmp_path)

    assert [(m.db, m.version, m.slug, m.sha256, m.text) for m in found] == [
        ("d", 1, "first", sha("SELECT 1;"), "SELECT 1;"),
        ("d", 2, "second_one", sha("SELECT 2;"), "SELECT 2;"),
        ("d", 10, "tenth", sha("SELECT 10;"), "SELECT 10;"),
    ]


def test_load_checksums_the_raw_bytes(tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "0001_crlf.sql").write_bytes(b"SELECT 1;\r\n")

    assert load("d", tmp_path)[0].sha256 == hashlib.sha256(b"SELECT 1;\r\n").hexdigest()


def test_check_unchanged_names_the_edited_migration(tmp_path: Path) -> None:
    write(tmp_path, "0001_a.sql", "SELECT 1;")
    write(tmp_path, "0002_b.sql", "SELECT 2;")
    files = load("d", tmp_path)

    check_unchanged(files, {})
    check_unchanged(files, {1: sha("SELECT 1;"), 2: sha("SELECT 2;")})
    with pytest.raises(MigrationError) as err:
        check_unchanged(files, {1: sha("SELECT 1;"), 2: "0" * 64})
    assert "migration 0002 of d was edited after it was applied; add a new migration" in str(
        err.value
    )


def test_database_url_keeps_the_admin_login_and_takes_the_app_database() -> None:
    url = database_url(
        "postgresql://std_admin:pw1@h:5433/postgres", "postgresql://std_app:pw2@h:5433/stdwork_x"
    )

    assert "dbname=stdwork_x" in url
    assert "user=std_admin" in url
    assert "password=pw1" in url
    assert "pw2" not in url
    assert "std_app" not in url


def test_load_refuses_a_missing_database_folder(tmp_path: Path) -> None:
    with pytest.raises(MigrationError) as err:
        load("stdref", tmp_path / "nowhere")

    message = str(err.value)
    assert str(tmp_path / "nowhere" / "stdref") in message
    assert "not found. Fix: STD_MIGRATIONS_DIR must hold the folders stdref and stdwork" in message


@pytest.mark.parametrize(
    "name",
    ["0002_Upper.SQL", "002_short.sql", "00002_long.sql", "0002-dash.sql", "0002_.sql", "x.sql"],
)
def test_load_refuses_a_sql_file_with_a_misnamed_migration(tmp_path: Path, name: str) -> None:
    write(tmp_path, "0001_ok.sql", "SELECT 1;")
    write(tmp_path, name, "SELECT 2;")

    with pytest.raises(MigrationError) as err:
        load("d", tmp_path)

    assert str(err.value) == (
        f"{tmp_path / 'd' / name} is not named like a migration. Fix: rename it to NNNN_slug.sql "
        "(4 digits, an underscore, a name, and a lower-case .sql)"
    )


def test_load_names_a_file_that_is_not_utf8(tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "0001_bad.sql").write_bytes(b"SELECT '\xff';")

    with pytest.raises(MigrationError) as err:
        load("d", tmp_path)

    assert str(err.value) == (
        f"{tmp_path / 'd' / '0001_bad.sql'} is not valid UTF-8 (invalid start byte at byte 8). "
        "Fix: save the file as UTF-8"
    )


# --------------------------------------------------------------------------- database


def test_migrate_applies_files_in_order_and_records_them(empty_db: str, tmp_path: Path) -> None:
    write(tmp_path, "0002_two.sql", "CREATE TABLE two (a int); INSERT INTO one VALUES (2);")
    write(tmp_path, "0001_one.sql", "CREATE TABLE one (a int); INSERT INTO one VALUES (1);")

    assert migrate("d", empty_db, tmp_path) == 2

    assert rows(empty_db) == [
        (1, "one", sha(load("d", tmp_path)[0].text), "std_admin"),
        (2, "two", sha(load("d", tmp_path)[1].text), "std_admin"),
    ]
    with psycopg.connect(empty_db) as conn:
        assert conn.execute("SELECT a FROM one ORDER BY a").fetchall() == [(1,), (2,)]
    assert migrate("d", empty_db, tmp_path) == 0
    assert len(rows(empty_db)) == 2


def test_migrate_applies_only_the_new_file_of_a_later_run(empty_db: str, tmp_path: Path) -> None:
    write(tmp_path, "0001_one.sql", "CREATE TABLE one (a int);")
    assert migrate("d", empty_db, tmp_path) == 1
    write(tmp_path, "0002_two.sql", "CREATE TABLE two (a int);")

    assert migrate("d", empty_db, tmp_path) == 1

    assert [r[0] for r in rows(empty_db)] == [1, 2]


def test_a_failing_file_rolls_back_whole_and_stops_the_run(empty_db: str, tmp_path: Path) -> None:
    write(tmp_path, "0001_ok.sql", "CREATE TABLE ok (a int);")
    write(tmp_path, "0002_bad.sql", "CREATE TABLE half (a int); SELECT 1/0;")
    write(tmp_path, "0003_later.sql", "CREATE TABLE later (a int);")

    with pytest.raises(MigrationError) as err:
        migrate("d", empty_db, tmp_path)
    assert str(err.value) == (
        "d migration 0002_bad.sql failed: DivisionByZero (SQLSTATE 22012): division by zero. "
        "Fix: correct the SQL in that file and run again"
    )

    assert [r[0] for r in rows(empty_db)] == [1]
    with psycopg.connect(empty_db) as conn:
        tables = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
            "ORDER BY 1"
        ).fetchall()
    assert tables == [("ok",), ("schema_migrations",)]


def test_an_edited_applied_file_aborts_before_any_pending_file_runs(
    empty_db: str, tmp_path: Path
) -> None:
    write(tmp_path, "0001_one.sql", "CREATE TABLE one (a int);")
    migrate("d", empty_db, tmp_path)
    write(tmp_path, "0001_one.sql", "CREATE TABLE one (a int); -- edited")
    write(tmp_path, "0002_two.sql", "CREATE TABLE two (a int);")

    with pytest.raises(MigrationError, match="migration 0001 of d was edited after it was applied"):
        migrate("d", empty_db, tmp_path)

    assert [r[0] for r in rows(empty_db)] == [1]


def test_no_transaction_file_runs_outside_a_transaction(empty_db: str, tmp_path: Path) -> None:
    write(tmp_path, "0001_t.sql", "CREATE TABLE t (a int);")
    write(tmp_path, "0002_idx.sql", "-- no-transaction \r\nCREATE INDEX CONCURRENTLY t_a ON t (a);")

    assert migrate("d", empty_db, tmp_path) == 2

    assert [r[0] for r in rows(empty_db)] == [1, 2]
    with psycopg.connect(empty_db) as conn:
        assert conn.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 't'"
        ).fetchall() == [("t_a",)]


def test_the_marker_counts_only_on_the_first_line(empty_db: str, tmp_path: Path) -> None:
    write(tmp_path, "0001_t.sql", "CREATE TABLE t (a int);")
    write(
        tmp_path,
        "0002_idx.sql",
        "-- a comment\n-- no-transaction\nCREATE INDEX CONCURRENTLY t_a ON t (a);",
    )
    write(
        tmp_path,
        "0003_idx.sql",
        "-- no-transaction\n-- more\nCREATE INDEX CONCURRENTLY t_b ON t (a);",
    )

    with pytest.raises(MigrationError, match="ActiveSqlTransaction"):
        migrate("d", empty_db, tmp_path)
    assert [r[0] for r in rows(empty_db)] == [1]
    (tmp_path / "d" / "0002_idx.sql").unlink()

    assert migrate("d", empty_db, tmp_path) == 1
    assert [r[0] for r in rows(empty_db)] == [1, 3]


def test_only_an_exact_first_line_switches_the_transaction_off(
    empty_db: str, tmp_path: Path
) -> None:
    write(tmp_path, "0001_t.sql", "CREATE TABLE t (a int);")
    write(tmp_path, "0002_idx.sql", "-- no-transactional\nCREATE INDEX CONCURRENTLY t_a ON t (a);")

    with pytest.raises(MigrationError, match="ActiveSqlTransaction"):
        migrate("d", empty_db, tmp_path)

    assert [r[0] for r in rows(empty_db)] == [1]


def test_a_concurrent_run_waits_for_the_advisory_lock(empty_db: str, tmp_path: Path) -> None:
    write(tmp_path, "0001_one.sql", "CREATE TABLE one (a int);")
    done: list[int] = []
    with psycopg.connect(empty_db, autocommit=True) as holder:
        holder.execute(LOCK)
        worker = threading.Thread(target=lambda: done.append(migrate("d", empty_db, tmp_path)))
        worker.start()
        time.sleep(1.5)
        blocked = not done
    worker.join(timeout=30)

    assert blocked, "migrate ran although another session held the lock"
    assert done == [1]


# --------------------------------------------------------------------------- status


def test_status_lists_pending_applied_and_edited_files(empty_db: str, tmp_path: Path) -> None:
    write(tmp_path, "0001_one.sql", "CREATE TABLE one (a int);")
    write(tmp_path, "0002_two.sql", "CREATE TABLE two (a int);")
    first, second = (m.sha256 for m in load("d", tmp_path))

    assert status("d", empty_db, tmp_path) == [
        f"d 0001 one pending {first}",
        f"d 0002 two pending {second}",
    ]

    migrate("d", empty_db, tmp_path)
    write(tmp_path, "0003_three.sql", "CREATE TABLE three (a int);")
    write(tmp_path, "0002_two.sql", "CREATE TABLE two (a int); -- edited")
    third = load("d", tmp_path)[2].sha256
    edited = load("d", tmp_path)[1].sha256

    assert status("d", empty_db, tmp_path) == [
        f"d 0001 one applied {first}",
        f"d 0002 two edited {edited}",
        f"d 0003 three pending {third}",
    ]


# --------------------------------------------------------------------------- CLI messages


def test_cli_reports_a_failing_migration_as_such_not_as_a_connection_problem(
    work_db: WorkDb, tmp_path: Path
) -> None:
    env = write_env(tmp_path / "env", refdb=work_db.server, work_db=work_db.name)
    folder = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS, folder, ignore=shutil.ignore_patterns("__pycache__"))
    # one above the highest real number, so that a real migration can never take its place
    top = max(int(f.name[:4]) for f in (folder / "stdwork").glob("[0-9][0-9][0-9][0-9]_*.sql"))
    bad = f"{top + 1:04d}_bad.sql"
    (folder / "stdwork" / bad).write_text("SELECT 1/0;", encoding="utf-8")

    r = run_std(
        ["db", "migrate", "--target", "stdwork"], env, extra_env={"STD_MIGRATIONS_DIR": str(folder)}
    )

    assert r.returncode == 1
    assert f"stdwork migration {bad} failed: DivisionByZero (SQLSTATE 22012)" in r.stderr
    assert "docker/refdb" not in r.stderr
    assert "STD_ADMIN_URL" not in r.stderr


def test_cli_refuses_a_missing_migrations_folder(work_db: WorkDb, tmp_path: Path) -> None:
    env = write_env(tmp_path / "env", refdb=work_db.server, work_db=work_db.name)

    r = run_std(
        ["db", "migrate", "--target", "stdwork"],
        env,
        extra_env={"STD_MIGRATIONS_DIR": str(tmp_path / "nowhere")},
    )

    assert r.returncode == 1
    assert "not found. Fix: STD_MIGRATIONS_DIR" in r.stderr


# --------------------------------------------------------------------------- stdwork 0006


def test_stdwork_0006_keeps_the_rows_and_its_keys_take_long_values(
    empty_db: str, tmp_path: Path
) -> None:
    """0006 swaps the unique keys over long text columns for keys over their SHA-256: rows written
    before it stay as they were, equal keys are still refused, and a 10 KB value (over the btree
    limit of 2,704 bytes) is accepted."""
    (tmp_path / "stdwork").mkdir()
    for f in sorted((MIGRATIONS / "stdwork").glob("000[1-5]_*.sql")):
        shutil.copy(f, tmp_path / "stdwork")
    assert migrate("stdwork", empty_db, tmp_path) == 5
    tables = ("observed_value", "raw_variant", "raw_cell", "candidate_rejection")
    insert = (
        "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, display_value, "
        "occurrences) VALUES (%s, %s, 'h', 'd', 1) RETURNING value_id",
        "INSERT INTO work.raw_variant VALUES (%s, %s, 'h', %s, 1)",
        "INSERT INTO work.raw_cell VALUES (%s, %s, 'h', '{}', 'ok', 1)",
        "INSERT INTO work.candidate_rejection VALUES (%s, 'skill', NULL, NULL, 1, 1, %s)",
    )

    def dump(conn: psycopg.Connection[tuple[object, ...]]) -> list[list[tuple[object, ...]]]:
        return [
            conn.execute(
                sql.SQL("SELECT * FROM work.{} ORDER BY 1, 2, 3").format(sql.Identifier(t))
            ).fetchall()
            for t in tables
        ]

    def add(conn: psycopg.Connection[tuple[object, ...]], b: int, ev: int, value: str) -> None:
        row = conn.execute(insert[0], [b, value]).fetchone()
        assert row is not None
        conn.execute(insert[1], [b, value, row[0]])
        conn.execute(insert[2], [b, value])
        conn.execute(insert[3], [value, ev])

    with psycopg.connect(empty_db, autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('unit', 'system', 'binding.confirm', 'binding', 'unit') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) "
            "VALUES ('unit', 'postgres', 'SRC_UNIT_') RETURNING db_id"
        ).fetchone()
        assert ev is not None and db is not None
        b = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, status, event_id) VALUES (%s, 'public', 't', 'v', 'text', 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], ev[0]],
        ).fetchone()
        assert b is not None
        add(conn, b[0], ev[0], "short")
        before = dump(conn)
        assert [len(t) for t in before] == [1, 1, 1, 1]

        shutil.copy(next((MIGRATIONS / "stdwork").glob("0006_*.sql")), tmp_path / "stdwork")
        assert migrate("stdwork", empty_db, tmp_path) == 1

        assert dump(conn) == before
        for statement, args in (
            (insert[0], [b[0], "short"]),
            (insert[1], [b[0], "short", 1]),
            (insert[2], [b[0], "short"]),
        ):
            with pytest.raises(psycopg.errors.UniqueViolation):
                conn.execute(statement, args)
        # hex digests do not compress under the limit; the two values differ in the last character
        long = "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(160))
        add(conn, b[0], ev[0], long + "x")
        add(conn, b[0], ev[0], long + "y")
        assert [len(t) for t in dump(conn)] == [3, 3, 3, 3]
