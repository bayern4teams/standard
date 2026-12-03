"""P1-S01 follow-up (owner decisions #284 items 2-3): integrity of mappings, variants and cells.

A new stdwork migration (0018) must close the two red-team findings F1/F2 of
`evidence/P1-S01/REDTEAM.md`:
- F1: `work.value_mapping` gains `CHECK (valid_to IS NULL OR valid_to >= valid_from)`, so a closed
  mapping can never end before it starts (time-travel reads would match zero or two rows).
- F2: a `work.raw_variant` row whose `value_id` belongs to another binding is rejected, and a
  `work.raw_cell.part_value_ids` containing a nonexistent `observed_value` id is rejected.

Each test runs in its own `stdwork_<rand>` database (fixture `work_db`), requested in the test
body so a missing object fails the test, not its setup (03 §2). Rows are written with `std_admin`,
a superuser: the owner wants the integrity at the database level, not in the app (D35 pattern).
Expected behaviour comes from the decision text and the plan tables, never from running code (L2).
The tests pin the OBSERVABLE behaviour (the hostile write is refused), not the mechanism: an
integrity violation of any kind (CHECK, FK, or a guard trigger's RAISE) is accepted as the answer,
while the correct write must stay accepted so the guard cannot block everything.
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from psycopg import errors
from support.containers import WorkDb

# Any database-level refusal counts (mechanism not pinned; owner decision #284 (3) names FK for
# raw_variant and an array-existence enforcement for part_value_ids, but the tests stay neutral).
REFUSED = (errors.IntegrityError, errors.RaiseException)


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


def _binding_value(conn: psycopg.Connection[Any], tag: str, norm: str) -> tuple[int, int]:
    """One source db, one binding and one observed value; returns (binding_id, value_id)."""
    event_id = _event(conn, "binding.suggest")
    row = conn.execute(
        "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) "
        "RETURNING db_id",
        [tag, tag.upper()],
    ).fetchone()
    assert row is not None
    db_id = int(row[0])
    row = conn.execute(
        "INSERT INTO work.source_binding "
        "(db_id, schema_name, table_name, column_name, data_type, status, event_id) "
        "VALUES (%s, 'public', 't', 'c', 'text', 'suggested', %s) RETURNING binding_id",
        [db_id, event_id],
    ).fetchone()
    assert row is not None
    binding_id = int(row[0])
    row = conn.execute(
        "INSERT INTO work.observed_value "
        "(binding_id, norm_value, context_hash, display_value, occurrences) "
        "VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
        [binding_id, norm, norm.upper()],
    ).fetchone()
    assert row is not None
    return binding_id, int(row[0])


def test_P1_S01_F1_valid_to_not_before_valid_from(request: pytest.FixtureRequest) -> None:
    """Decision #284 (2): `valid_to IS NULL OR valid_to >= valid_from` on work.value_mapping."""
    with _work(request) as conn:
        value_id = _binding_value(conn, "f1", "acme")[1]
        event_id = _event(conn, "mapping.auto_approve")
        insert = (
            "INSERT INTO work.value_mapping "
            "(value_id, state, method, ref_fingerprint, event_id, valid_from, valid_to) "
            "VALUES (%s, 'needs_review', 'review', 'fp', %s, %s, %s)"
        )
        # Inserting a closed row whose valid_to is before its valid_from is refused.
        with pytest.raises(errors.CheckViolation, match="value_mapping"):
            conn.execute(insert, [value_id, event_id, "2026-01-01T00:00:00+00", "2025-12-31+00"])
        # A current row (valid_to IS NULL) is accepted, as the plan's schema requires.
        row = conn.execute(
            "INSERT INTO work.value_mapping "
            "(value_id, state, method, ref_fingerprint, event_id) "
            "VALUES (%s, 'needs_review', 'review', 'fp', %s) RETURNING mapping_id",
            [value_id, _event(conn, "mapping.auto_approve")],
        ).fetchone()
        assert row is not None
        mapping_id = int(row[0])
        # Closing with a valid_to earlier than valid_from (the RT-STEP-1 reproducer) is refused.
        with pytest.raises(errors.CheckViolation, match="value_mapping"):
            conn.execute(
                "UPDATE work.value_mapping SET valid_to = valid_from - interval '1 day' "
                "WHERE mapping_id = %s",
                [mapping_id],
            )
        # The boundary the decision spells out with ">=": valid_to equal to valid_from is allowed.
        closed = conn.execute(
            "UPDATE work.value_mapping SET valid_to = valid_from WHERE mapping_id = %s",
            [mapping_id],
        )
        assert closed.rowcount == 1
        state = conn.execute(
            "SELECT valid_to = valid_from FROM work.value_mapping WHERE mapping_id = %s",
            [mapping_id],
        ).fetchone()
        assert state == (True,)


def test_P1_S01_F2_raw_variant_binding_must_match_value(request: pytest.FixtureRequest) -> None:
    """Decision #284 (3): a raw_variant must point at a value of its OWN binding."""
    with _work(request) as conn:
        binding_a, value_a = _binding_value(conn, "f2a", "acme")
        _binding_b, value_b = _binding_value(conn, "f2b", "globex")
        insert_variant = (
            "INSERT INTO work.raw_variant (binding_id, raw_value, context_hash, value_id, "
            "occurrences) VALUES (%s, %s, 'h', %s, 1)"
        )
        # RT-STEP-2 reproducer: binding A's raw spelling pointing at binding B's value.
        with pytest.raises(REFUSED):
            conn.execute(insert_variant, [binding_a, "acme", value_b])
        # The correct row is accepted, so the guard cannot be a blanket block.
        conn.execute(insert_variant, [binding_a, "ACME", value_a])
        # Repointing the stored variant at another binding's value is refused, too.
        with pytest.raises(REFUSED):
            conn.execute(
                "UPDATE work.raw_variant SET value_id = %s "
                "WHERE binding_id = %s AND raw_value = 'ACME'",
                [value_b, binding_a],
            )
        kept = conn.execute(
            "SELECT value_id FROM work.raw_variant WHERE binding_id = %s AND raw_value = 'ACME'",
            [binding_a],
        ).fetchone()
        assert kept == (value_a,)


def test_P1_S01_F2_part_value_ids_must_exist(request: pytest.FixtureRequest) -> None:
    """Decision #284 (3): raw_cell.part_value_ids may only hold real observed_value ids."""
    with _work(request) as conn:
        binding_a, value_a = _binding_value(conn, "f2c", "acme")
        insert_cell = (
            "INSERT INTO work.raw_cell "
            "(binding_id, raw_cell, context_hash, part_value_ids, split_status, occurrences) "
            "VALUES (%s, %s, %s, %s::bigint[], %s, 1)"
        )
        # RT-STEP-2 reproducer: a nonexistent id (no observed_value 999999 exists) in the array.
        with pytest.raises(REFUSED):
            conn.execute(insert_cell, [binding_a, "acme; globex", "h", [value_a, 999999], "ok"])
        # The real id is accepted ...
        conn.execute(insert_cell, [binding_a, "ACME; Globex", "h2", [value_a], "ok"])
        # ... and the plan's empty array on an unclear split (0003 table text) must stay accepted.
        conn.execute(insert_cell, [binding_a, "?", "h3", [], "unclear"])
        # Repointing a stored cell at a dangling id is refused as well.
        with pytest.raises(REFUSED):
            conn.execute(
                "UPDATE work.raw_cell SET part_value_ids = %s::bigint[] "
                "WHERE binding_id = %s AND raw_cell = 'ACME; Globex'",
                [[999999], binding_a],
            )
        kept = conn.execute(
            "SELECT part_value_ids FROM work.raw_cell "
            "WHERE binding_id = %s AND raw_cell = 'ACME; Globex'",
            [binding_a],
        ).fetchone()
        assert kept == ([value_a],)
