"""P3-S10 follow-up (owner decision #285 item 8): work.write_history_key is a record table too.

Finding F1 of `evidence/P3-S10/REDTEAM.md`: 0017 (`0017_records_no_truncate.sql`) added a
`BEFORE TRUNCATE` statement trigger (`work.forbid_change()`, the same mechanism as
`decision_event_no_truncate` of 0001) to `write_history`, `suggestion` and
`match_policy_version`, but left `write_history_key` out: the ID/status write-back record with
`old_entity`/`new_entity` that undo reads (D35). A superuser can empty the undo record while its
sibling `write_history` is protected. The owner decided (item 8): migration 0018 adds the same
trigger to `write_history_key`.

The test mirrors `test_p3_s10_records.py` (the T03 test of 0017): a record row is planted first
so the refusal has data to protect, and `TRUNCATE` is asked as `std_admin` (the superuser, the
role with the gap). The error is the rule's own text: `work.forbid_change` RAISEs
`append-only table <t>: <op> is not allowed (design.md D35)`, so the expected exception is
`psycopg.errors.RaiseException` with that message (as `test_P2_S01_T01` pins for suggestion).
The rows must be the same afterwards. Expected behaviour comes from the decision text and the
0017 mechanism, never from running code (L2).
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from psycopg import errors
from support.containers import WorkDb


def _work(request: pytest.FixtureRequest) -> psycopg.Connection[Any]:
    work_db: WorkDb = request.getfixturevalue("work_db")
    return psycopg.connect(work_db.admin_url(), autocommit=True)


def _event(conn: psycopg.Connection[Any], action: str) -> int:
    row = conn.execute(
        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
        "VALUES ('p3-s10', 'system', %s, 'run', 'p3-s10') RETURNING event_id",
        [action],
    ).fetchone()
    assert row is not None
    return int(row[0])


def _planted_key_row(conn: psycopg.Connection[Any]) -> None:
    """One write-back batch with one write_history_key record (the shape of 0009)."""
    binding = conn.execute(
        "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('f1', 'postgres', 'F1') "
        "RETURNING db_id"
    ).fetchone()
    assert binding is not None
    row = conn.execute(
        "INSERT INTO work.source_binding "
        "(db_id, schema_name, table_name, column_name, data_type, status, event_id) "
        "VALUES (%s, 'public', 't', 'c', 'text', 'suggested', %s) RETURNING binding_id",
        [binding[0], _event(conn, "binding.suggest")],
    ).fetchone()
    assert row is not None
    batch = conn.execute(
        "INSERT INTO work.write_batch (binding_id, kind, event_id, chunk_rows, status) "
        "VALUES (%s, 'id_status', %s, 1, 'running') RETURNING batch_id",
        [row[0], _event(conn, "writeback.apply")],
    ).fetchone()
    assert batch is not None
    conn.execute(
        "INSERT INTO work.write_history_key (batch_id, raw_value, context, new_entity) "
        "VALUES (%s, 'acme', '{\"pk\": 1}'::jsonb, "
        '\'{"entity_id": 7, "status": "ok"}\'::jsonb)',
        [batch[0]],
    )


def test_P3_S10_F1_write_history_key_truncate_refused(request: pytest.FixtureRequest) -> None:
    """Decision #285 (8): 0018's forbid_change trigger on work.write_history_key, both forms."""
    with _work(request) as conn:
        _planted_key_row(conn)
        before = conn.execute(
            "SELECT count(*), min(raw_value) FROM work.write_history_key"
        ).fetchone()
        assert before == (1, "acme"), f"the planted undo record is missing: {before}"
        # The 0017 mechanism: the superuser's TRUNCATE is refused by the statement trigger, as a
        # plain TRUNCATE (no FK references the table) and in the CASCADE form of T03 (#181).
        for statement in (
            "TRUNCATE work.write_history_key",
            "TRUNCATE work.write_history_key CASCADE",
        ):
            with pytest.raises(
                errors.RaiseException,
                match=r"append-only table write_history_key: TRUNCATE is not allowed",
            ):
                conn.execute(statement)
        # The refused statements changed nothing (T03's "the rows are the same afterwards").
        kept = conn.execute(
            "SELECT count(*), min(raw_value) FROM work.write_history_key"
        ).fetchone()
        assert kept == (1, "acme")
