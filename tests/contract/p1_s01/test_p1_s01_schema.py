"""P1-S01 contract tests T01-T04: bindings, values, mappings, runs and policy (P1-S01).

Each test runs in its own `stdwork_<rand>` database (fixture `work_db`, migrated by
`std db migrate`), requested in the test body so that a missing table fails the test, not its
setup (03 §2). Rows are written with `std_admin`, a superuser: the append-only triggers must
hold even for it (D35).
Expected values come from the plan's SQL text (CHECK, partial unique index, triggers, seed rule),
and the entity types of T04 are read from `ref.entity_type` in `stdref`, which the plan names as
their home (D20a): an oracle independent of the migration under test (L2).
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from psycopg import errors, sql
from support.containers import PgServer, WorkDb
from support.evidence import save_sql

REASON = "initial policy from design.md D5, D29"


def _work(request: pytest.FixtureRequest) -> psycopg.Connection[Any]:
    work_db: WorkDb = request.getfixturevalue("work_db")
    return psycopg.connect(work_db.admin_url(), autocommit=True)


def _event(conn: psycopg.Connection[Any], action: str) -> int:
    row = conn.execute(
        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
        "VALUES ('p1-s01', 'system', %s, 'run', 'p1-s01') RETURNING event_id",
        [action],
    ).fetchone()
    assert row is not None
    return int(row[0])


def _value(conn: psycopg.Connection[Any]) -> int:
    """One binding with one observed value; returns the value_id."""
    event_id = _event(conn, "binding.suggest")
    row = conn.execute(
        "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('p1s01', 'postgres', 'P1S01') "
        "RETURNING db_id"
    ).fetchone()
    assert row is not None
    row = conn.execute(
        "INSERT INTO work.source_binding "
        "(db_id, schema_name, table_name, column_name, data_type, status, event_id) "
        "VALUES (%s, 'public', 't', 'c', 'text', 'suggested', %s) RETURNING binding_id",
        [row[0], event_id],
    ).fetchone()
    assert row is not None
    row = conn.execute(
        "INSERT INTO work.observed_value "
        "(binding_id, norm_value, context_hash, display_value, occurrences) "
        "VALUES (%s, 'acme', 'h', 'ACME', 1) RETURNING value_id",
        [row[0]],
    ).fetchone()
    assert row is not None
    return int(row[0])


def _mapping(
    conn: psycopg.Connection[Any],
    value_id: int,
    state: str = "needs_review",
    entity_id: int | None = None,
) -> int:
    row = conn.execute(
        "INSERT INTO work.value_mapping "
        "(value_id, state, entity_id, method, ref_fingerprint, event_id) "
        "VALUES (%s, %s, %s, 'review', 'fp', %s) RETURNING mapping_id",
        [value_id, state, entity_id, _event(conn, "mapping.auto_approve")],
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_P1_S01_T01_resolved_mapping_needs_an_entity(request: pytest.FixtureRequest) -> None:
    with _work(request) as conn:
        value_id = _value(conn)
        event_id = _event(conn, "mapping.auto_approve")
        insert = (
            "INSERT INTO work.value_mapping "
            "(value_id, state, entity_id, method, ref_fingerprint, event_id) "
            "VALUES (%s, %s, %s, 'review', 'fp', %s)"
        )
        with pytest.raises(errors.CheckViolation, match="value_mapping"):
            conn.execute(insert, [value_id, "resolved", None, event_id])
        # The CHECK is an equality: a row with an entity but another state fails, too.
        with pytest.raises(errors.CheckViolation, match="value_mapping"):
            conn.execute(insert, [value_id, "needs_review", 42, event_id])
        # The same insert works once state and entity agree, so the failures above are the CHECK.
        conn.execute(insert, [value_id, "resolved", 42, event_id])
        count = conn.execute("SELECT count(*) FROM work.value_mapping").fetchone()
    assert count == (1,)


def test_P1_S01_T02_value_mapping_only_closes(request: pytest.FixtureRequest) -> None:
    close = "UPDATE work.value_mapping SET valid_to = now() WHERE mapping_id = %s"
    with _work(request) as conn:
        value_id = _value(conn)
        first = _mapping(conn, value_id)
        # Any column other than valid_to: refused by the trigger, with its message.
        for change in ("reason = 'changed'", "state = 'invalid'", "method = 'x'"):
            with pytest.raises(errors.RaiseException, match="only closing the current row"):
                conn.execute(
                    sql.SQL("UPDATE work.value_mapping SET {} WHERE mapping_id = %s").format(
                        sql.SQL(change)
                    ),
                    [first],
                )
        # Closing and changing in one statement is refused as well.
        with pytest.raises(errors.RaiseException, match="only closing the current row"):
            conn.execute(
                "UPDATE work.value_mapping SET valid_to = now(), reason = 'x' "
                "WHERE mapping_id = %s",
                [first],
            )
        open_rows = conn.execute(
            "SELECT count(*) FROM work.value_mapping WHERE valid_to IS NULL"
        ).fetchone()
        assert open_rows == (1,)  # none of the refused updates changed or closed the row

        # Closing the current row works.
        assert conn.execute(close, [first]).rowcount == 1
        closed = conn.execute(
            "SELECT valid_to IS NOT NULL FROM work.value_mapping WHERE mapping_id = %s", [first]
        )
        assert closed.fetchone() == (True,)

        # An already closed row cannot be touched again, not even valid_to.
        with pytest.raises(errors.RaiseException, match="only closing the current row"):
            conn.execute(close, [first])
        with pytest.raises(errors.RaiseException, match="only closing the current row"):
            conn.execute(
                "UPDATE work.value_mapping SET reason = 'x' WHERE mapping_id = %s", [first]
            )

        # Deleting and truncating fail, for the superuser too (statement triggers, D35).
        with pytest.raises(errors.RaiseException, match="append-only table value_mapping"):
            conn.execute("DELETE FROM work.value_mapping WHERE mapping_id = %s", [first])
        # Owner 2026-11-15 (option a): the audit_item foreign key may make PostgreSQL refuse first.
        with pytest.raises(
            (errors.RaiseException, errors.FeatureNotSupported),
            match="append-only table value_mapping|cannot truncate a table referenced in a foreign",
        ):
            conn.execute("TRUNCATE work.value_mapping")
        assert conn.execute("SELECT count(*) FROM work.value_mapping").fetchone() == (1,)


def test_P1_S01_T03_one_current_mapping_per_value(request: pytest.FixtureRequest) -> None:
    with _work(request) as conn:
        value_id = _value(conn)
        first = _mapping(conn, value_id)
        with pytest.raises(errors.UniqueViolation, match="value_mapping_current"):
            _mapping(conn, value_id)
        # The index is partial: once the first mapping is closed, a new current one is allowed.
        conn.execute(
            "UPDATE work.value_mapping SET valid_to = now() WHERE mapping_id = %s", [first]
        )
        second = _mapping(conn, value_id, "resolved", 7)
        current = conn.execute(
            "SELECT mapping_id FROM work.value_mapping WHERE value_id = %s AND valid_to IS NULL",
            [value_id],
        )
        assert current.fetchall() == [(second,)]


def test_P1_S01_T04_policy_seed(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
        types = {r[0] for r in ref.execute("SELECT code FROM ref.entity_type")}
    assert len(types) == 13  # #291 owner 2026-12-03 Q3: employment_type added the 13th entity type

    query = (
        "SELECT p.entity_type, p.version, p.error_target, p.audit_rate, p.enabled_tiers, "
        "p.tier0_paused, e.action, e.actor, e.actor_type, e.reason "
        "FROM work.match_policy p JOIN work.decision_event e USING (event_id) ORDER BY 1"
    )
    with _work(request) as conn:
        rows = conn.execute(query).fetchall()
    save_sql("T04_match_policy_seed", query, [(r[0], r[1], r[6]) for r in rows])

    assert {r[0] for r in rows} == types
    assert len(rows) == 13  # exactly one row per type: the view shows the highest version only
    # #291 owner 2026-12-03 Q3: employment_type added the 13th entity type
    for (
        entity_type,
        version,
        target,
        rate,
        tiers,
        paused,
        action,
        actor,
        actor_type,
        reason,
    ) in rows:
        where = f"policy row of {entity_type}"
        assert (version, float(target), float(rate), tiers, paused) == (
            1,
            0.01,
            0.05,
            [0],
            False,
        ), where
        assert (action, actor, actor_type, reason) == (
            "policy.change",
            "system",
            "system",
            REASON,
        ), where
