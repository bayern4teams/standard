"""P0-S15 red-team findings F1-F5 (evidence/P0-S15/REDTEAM.md; lead default P0-S15-RT (a)).

New checks, not part of the plan's T01-T04. Same setup as the contract file: the session `stdref`
(fixture `refdb`), reads as `stdref_reader`, catalog checks as `std_admin`.
"""

from __future__ import annotations

import secrets
from typing import Any

import psycopg
import pytest
from psycopg import errors
from support.containers import PgServer

# F2: functions that create, write or delete large objects (PostgreSQL 17 names).
LO_FUNCTIONS = (
    "lo_create",
    "lo_creat",
    "lo_from_bytea",
    "lo_import",
    "lo_put",
    "lowrite",
    "lo_open",
    "lo_unlink",
    "lo_truncate",
    "lo_truncate64",
)


def _admin(refdb: PgServer, db: str = "stdref") -> psycopg.Connection[Any]:
    return psycopg.connect(refdb.admin_url(db), autocommit=True)


def _reader(refdb: PgServer, db: str = "stdref") -> psycopg.Connection[Any]:
    return psycopg.connect(refdb.reader_url(db), autocommit=True)


def test_P0_S15_F1_filtering_views_are_security_barrier(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with _admin(refdb) as admin:
        rows = admin.execute(
            "SELECT c.relname, coalesce(c.reloptions, '{}') FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public_api' "
            "AND c.relname IN ('entity_name', 'entity_relation', 'external_id')"
        ).fetchall()
    assert sorted(r[0] for r in rows) == ["entity_name", "entity_relation", "external_id"]
    for name, options in rows:
        assert "security_barrier=true" in options, f"public_api.{name} is not security_barrier"


def test_P0_S15_F1_cast_error_does_not_print_hidden_concepts(
    request: pytest.FixtureRequest,
) -> None:
    """A concept with no mapping, and one whose only mapping is retired, are hidden by the view.
    The reader's qualifier must not run on them, so its cast error cannot print their IDs."""
    refdb: PgServer = request.getfixturevalue("refdb")
    tag = f"HIDDEN{secrets.token_hex(4)}"
    with _admin(refdb) as admin:
        (auth,) = admin.execute("SELECT authority_id FROM ref.authority LIMIT 1").fetchone() or (0,)
        (eid,) = admin.execute("SELECT nextval('ref.entity_id_seq')").fetchone() or (0,)
        admin.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, subtype, status, created_event_id) "
            "VALUES (%s, 'skill', 'f1', 'active', 0)",
            [eid],
        )
        concepts = []
        # (external_id, mapped, map retired): the first is visible and casts to int.
        for ext, mapped, retired in (
            ("424242", True, False),
            (f"{tag}-unmapped", False, False),
            (f"{tag}-retired", True, True),
        ):
            (cid,) = admin.execute(
                "INSERT INTO ref.external_concept (authority_id, external_id, concept_type, "
                "status) VALUES (%s, %s, 'skill', 'active') RETURNING concept_id",
                [auth, ext],
            ).fetchone() or (0,)
            concepts.append(cid)
            if mapped:
                admin.execute(
                    "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, "
                    "via, event_id, valid_from, valid_to) VALUES (%s, %s, 'exact', 'seed', 0, "
                    "now() - interval '2 days', CASE WHEN %s THEN now() - interval '1 day' END)",
                    [eid, cid, retired],
                )
    try:
        with _reader(refdb) as reader:
            # No error is expected: the visible row casts fine and the hidden rows never reach
            # the qualifier. A leak raises InvalidTextRepresentation naming the hidden ID.
            try:
                got = reader.execute(
                    "SELECT external_id FROM public_api.external_id WHERE external_id::int = 1"
                ).fetchall()
            except errors.InvalidTextRepresentation as exc:
                pytest.fail(f"cast error ran on a hidden row: {exc}")
            assert got == []
    finally:
        with _admin(refdb) as admin:
            admin.execute("DELETE FROM ref.entity_external_map WHERE entity_id = %s", [eid])
            admin.execute("DELETE FROM ref.external_concept WHERE concept_id = ANY(%s)", [concepts])
            admin.execute("DELETE FROM ref.entity WHERE entity_id = %s", [eid])


def test_P0_S15_F2_reader_cannot_create_large_objects(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with _reader(refdb) as reader:
        for stmt in (
            "SELECT lo_from_bytea(0, '\\x00'::bytea)",
            "SELECT lo_create(0)",
            "SELECT lo_creat(-1)",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                reader.execute(stmt)
    with _admin(refdb) as admin:
        for role in ("stdref_reader", "std_app"):
            granted = admin.execute(
                "SELECT p.oid::regprocedure::text FROM pg_proc p WHERE p.pronamespace = "
                "'pg_catalog'::regnamespace AND p.proname = ANY(%s) AND "
                "has_function_privilege(%s, p.oid, 'EXECUTE')",
                [list(LO_FUNCTIONS), role],
            ).fetchall()
            assert granted == [], f"{role} can run {granted}"
        # The names are real: the check above is not vacuous.
        (found,) = admin.execute(
            "SELECT count(DISTINCT proname) FROM pg_proc WHERE pronamespace = "
            "'pg_catalog'::regnamespace AND proname = ANY(%s)",
            [list(LO_FUNCTIONS)],
        ).fetchone() or (0,)
        assert found == len(LO_FUNCTIONS)
        # std_admin (superuser) still can: the migration role is not locked out.
        assert admin.execute("SELECT lo_unlink(lo_create(0))").fetchone() == (1,)


def test_P0_S15_F3_reader_cannot_take_advisory_locks(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with _reader(refdb) as reader:
        for stmt in (
            "SELECT pg_advisory_lock(hashtext('std.migrate'))",
            "SELECT pg_try_advisory_lock(hashtext('std.migrate'))",
            "SELECT pg_advisory_xact_lock(hashtext('std.migrate'))",
            "SELECT pg_advisory_lock_shared(1)",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                reader.execute(stmt)
    with _admin(refdb) as admin:  # the migration role keeps the lock
        assert admin.execute("SELECT pg_try_advisory_lock(hashtext('std.migrate'))").fetchone() == (
            True,
        )
        admin.execute("SELECT pg_advisory_unlock_all()")


def test_P0_S15_F4_resolve_owner_is_a_narrow_nologin_role(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with _admin(refdb) as admin:
        row = admin.execute(
            "SELECT r.rolname, r.rolsuper, r.rolcanlogin, r.rolcreaterole, r.rolcreatedb, "
            "r.rolbypassrls, r.rolreplication, p.prosecdef, p.proconfig FROM pg_proc p "
            "JOIN pg_roles r ON r.oid = p.proowner "
            "WHERE p.oid = 'public_api.resolve(bigint)'::regprocedure"
        ).fetchone()
        assert row is not None
        owner = row[0]
        assert row[1:7] == (False,) * 6 and row[7] is True
        assert row[8] == ["search_path=pg_catalog"]
        assert owner != "std_admin"
        assert admin.execute(
            "SELECT count(*) FROM pg_auth_members WHERE member = (SELECT oid FROM pg_roles "
            "WHERE rolname = %s)",
            [owner],
        ).fetchone() == (0,)
        # Table rights: SELECT on ref.entity_redirect and nothing else, in any schema.
        tables = admin.execute(
            "SELECT n.nspname || '.' || c.relname, "
            "has_table_privilege(%s, c.oid, 'SELECT'), "
            "has_table_privilege(%s, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
            "AND c.relkind IN ('r', 'v', 'm', 'p', 'f')",
            [owner, owner],
        ).fetchall()
        assert [t[0] for t in tables if t[1]] == ["ref.entity_redirect"]
        assert not any(t[2] for t in tables)
        assert admin.execute(
            "SELECT has_schema_privilege(%s, 'ref', 'USAGE'), "
            "has_schema_privilege(%s, 'ref', 'CREATE'), "
            "has_schema_privilege(%s, 'public_api', 'CREATE'), "
            "has_schema_privilege(%s, 'public', 'CREATE')",
            [owner] * 4,
        ).fetchone() == (True, False, False, False)


def test_P0_S15_F5_reader_cannot_connect_to_postgres_or_template1(
    request: pytest.FixtureRequest,
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    for db in ("postgres", "template1"):
        with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
            _reader(refdb, db)
