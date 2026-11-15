"""P2-S01 contract tests T01 and T03: the AI tables are append-only where the plan says so, and
the actions of phase 2 exist (30-phase-2.md P2-S01).

Each test runs in its own `stdwork_<rand>` database (fixture `work_db`, migrated by
`std db migrate`), requested in the test body so that a missing table fails the test, not its
setup (03 §2). Rows are written with `std_admin`, a superuser: the append-only trigger must hold
even for it (D35). Expected values come from the plan's SQL text and its T03 list (L2). The
events of the test rows use `suggestion.record`, an action of the P0 seed, so that the test does
not depend on the migration that adds `model.register`.
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from psycopg import errors

# 30-phase-2.md P2-S01 T03.
ACTIONS = {
    "model.register",
    "index.build",
    "phase.start",
    "phase.end",
    "benchmark.run",
    "benchmark.final",
}


def _work(request: pytest.FixtureRequest) -> psycopg.Connection[Any]:
    work_db = request.getfixturevalue("work_db")
    return psycopg.connect(work_db.admin_url(), autocommit=True)


def _event(conn: psycopg.Connection[Any]) -> int:
    row = conn.execute(
        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
        "VALUES ('p2-s01', 'system', 'suggestion.record', 'run', 'p2-s01') RETURNING event_id"
    ).fetchone()
    assert row is not None
    return int(row[0])


def _value(conn: psycopg.Connection[Any]) -> int:
    """One binding with one observed value; returns the value_id."""
    row = conn.execute(
        "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('p2s01', 'postgres', 'P2S01') "
        "RETURNING db_id"
    ).fetchone()
    assert row is not None
    binding = conn.execute(
        "INSERT INTO work.source_binding "
        "(db_id, schema_name, table_name, column_name, data_type, status, event_id) "
        "VALUES (%s, 'public', 't', 'c', 'text', 'suggested', %s) RETURNING binding_id",
        [row[0], _event(conn)],
    ).fetchone()
    assert binding is not None
    value = conn.execute(
        "INSERT INTO work.observed_value "
        "(binding_id, norm_value, context_hash, display_value, occurrences) "
        "VALUES (%s, 'acme', 'h', 'ACME', 1) RETURNING value_id",
        [binding[0]],
    ).fetchone()
    assert value is not None
    return int(value[0])


def test_P2_S01_T01_suggestion_cannot_be_updated_or_deleted(
    request: pytest.FixtureRequest,
) -> None:
    with _work(request) as conn:
        value_id = _value(conn)
        conn.execute(
            "INSERT INTO work.model (model_key, role, family, served_name, licence, event_id) "
            "VALUES ('m1', 'reranker', 'qwen', 'm1', 'Apache-2.0', %s)",
            [_event(conn)],
        )
        row = conn.execute(
            "INSERT INTO work.suggestion "
            "(value_id, tier, model_key, match_type, probability, ref_fingerprint, event_id) "
            "VALUES (%s, 1, 'm1', 'exact', 0.5, 'fp', %s) RETURNING suggestion_id",
            [value_id, _event(conn)],
        ).fetchone()
        assert row is not None
        suggestion_id = row[0]

        # The trigger of the plan refuses both statements, for the superuser as well.
        with pytest.raises(errors.RaiseException, match="append-only table suggestion"):
            conn.execute(
                "UPDATE work.suggestion SET probability = 0.9 WHERE suggestion_id = %s",
                [suggestion_id],
            )
        with pytest.raises(errors.RaiseException, match="append-only table suggestion"):
            conn.execute("DELETE FROM work.suggestion WHERE suggestion_id = %s", [suggestion_id])

        # The refused statements changed nothing.
        kept = conn.execute(
            "SELECT count(*), min(probability) FROM work.suggestion WHERE suggestion_id = %s",
            [suggestion_id],
        ).fetchone()
    assert kept == (1, 0.5)


def test_P2_S01_T03_action_types_of_phase_2_exist(request: pytest.FixtureRequest) -> None:
    with _work(request) as conn:
        codes = {r[0] for r in conn.execute("SELECT code FROM work.action_type").fetchall()}
    assert ACTIONS <= codes, f"work.action_type lacks {sorted(ACTIONS - codes)}"
