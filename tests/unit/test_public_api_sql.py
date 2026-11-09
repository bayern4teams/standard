"""P0-S15 extras (10-phase-0.md P0-S15): the contract file and its migration match, and the
`stdref_reader` role keeps only what the plan grants. The contract tests (T01-T04) read the views;
these check the catalog."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors

REPO = Path(__file__).resolve().parents[2]


def test_migration_is_a_copy_of_the_contract_file() -> None:
    contract = (REPO / "sql" / "public_api" / "v1.sql").read_bytes()
    migration = REPO / "src" / "standard" / "migrations" / "stdref" / "0005_public_api_v1.sql"
    assert migration.read_bytes() == contract, "copy sql/public_api/v1.sql over the migration"


def test_reader_privileges_are_exactly_the_plans(request: pytest.FixtureRequest) -> None:
    refdb: Any = request.getfixturevalue("refdb")
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as admin:
        # Every object in stdref that is not a view of public_api: the reader has no right on it.
        denied = admin.execute(
            "SELECT n.nspname, c.relname, c.relkind FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
            "AND c.relkind IN ('r', 'v', 'm', 'p', 'S', 'f') "
            "AND (n.nspname <> 'public_api' OR c.relkind <> 'v') "
            "AND (has_table_privilege('stdref_reader', c.oid, "
            "'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') "
            "OR (c.relkind = 'S' AND has_sequence_privilege('stdref_reader', c.oid, "
            "'USAGE,SELECT,UPDATE')))"
        ).fetchall()
        assert denied == [], f"stdref_reader can use: {denied}"
        # `public` keeps USAGE for PUBLIC (a Postgres default, needed by std_app for the
        # extensions); nobody may create there, and `ref` is closed to the reader.
        assert admin.execute(
            "SELECT has_schema_privilege('stdref_reader', 'ref', 'USAGE,CREATE'), "
            "has_schema_privilege('stdref_reader', 'public', 'CREATE')"
        ).fetchone() == (False, False)
        assert admin.execute(
            "SELECT has_schema_privilege('stdref_reader', 'public_api', 'CREATE')"
        ).fetchone() == (False,)
        # The one function the role may run is `resolve`; PUBLIC (any role) may not run it.
        funcs = admin.execute(
            "SELECT p.oid::regprocedure::text, p.prosecdef, p.proconfig FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public_api'"
        ).fetchall()
        assert [f[0] for f in funcs] == ["public_api.resolve(bigint)"]
        assert funcs[0][1] is True and funcs[0][2] == ["search_path=pg_catalog"]
        assert admin.execute(
            "SELECT has_function_privilege('stdref_reader', 'public_api.resolve(bigint)', "
            "'EXECUTE'), has_function_privilege('std_app', 'public_api.resolve(bigint)', 'EXECUTE')"
        ).fetchone() == (True, True)  # std_app: P1-S01 stdref/0008 (P0-S15-Q (3)); was False
    with psycopg.connect(refdb.reader_url("stdref"), autocommit=True) as reader:
        for stmt in (
            "CREATE TABLE public_api.x (a int)",
            "CREATE TABLE public.x (a int)",
            "CREATE VIEW public_api.x AS SELECT 1",
            "CREATE SCHEMA x",
            "SELECT nextval('ref.entity_id_seq')",
            "SELECT * FROM ref.applied_event",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                reader.execute(stmt)
        with pytest.raises(errors.InsufficientPrivilege):
            reader.execute("SELECT pg_read_file('/etc/passwd')")
