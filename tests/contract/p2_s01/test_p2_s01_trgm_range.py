"""P2-S01 follow-up (owner decision #285 item 11): `trgm_threshold` must be a similarity value.

`work.match_policy_version.trgm_threshold` (added by `stdwork/0011_ai.sql`, NULL = the pg_trgm
default) is fed into `pg_trgm.similarity_threshold`, which is defined for a similarity between
0 and 1. The new stdwork migration 0018 adds `CHECK (trgm_threshold BETWEEN 0 AND 1)`, so an
INSERT with 1.5 or -0.1 is refused with a CheckViolation (psycopg `errors.CheckViolation`),
while 0.0, 1.0 (BETWEEN is inclusive at both ends) and NULL stay accepted, as the decision text
says — the expected values come from the decision text, never from running code (L2).

Style follows `test_p2_s01_schema.py` of this step: its own `stdwork_<rand>` database (fixture
`work_db`, requested in the test body so a missing object fails the test, not its setup, 03 §2),
rows written as `std_admin`, a `policy.change` event per policy row (as the 0004 seed does). The
new version number is read from the table (it is append-only; the seed row is version 1).
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from psycopg import errors

ENTITY_TYPE = "organization"  # one of the 0004 seed types (version 1 already exists)


def _work(request: pytest.FixtureRequest) -> psycopg.Connection[Any]:
    work_db = request.getfixturevalue("work_db")
    return psycopg.connect(work_db.admin_url(), autocommit=True)


def _event(conn: psycopg.Connection[Any]) -> int:
    row = conn.execute(
        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
        "VALUES ('p2-s01', 'system', 'policy.change', 'policy', %s) RETURNING event_id",
        [ENTITY_TYPE],
    ).fetchone()
    assert row is not None
    return int(row[0])


def _policy_version(conn: psycopg.Connection[Any], threshold: float | None) -> int:
    """Append a policy row with this trgm_threshold; returns its version."""
    row = conn.execute(
        "INSERT INTO work.match_policy_version (entity_type, version, error_target, audit_rate, "
        "enabled_tiers, tier0_paused, trgm_threshold, event_id) "
        "SELECT %s, coalesce(max(version), 0) + 1, 0.01, 0.05, '{0}', false, %s, %s "
        "FROM work.match_policy_version WHERE entity_type = %s RETURNING version",
        [ENTITY_TYPE, threshold, _event(conn), ENTITY_TYPE],
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_P2_S01_trgm_threshold_between_0_and_1(request: pytest.FixtureRequest) -> None:
    """Decision #285 (11): CHECK (trgm_threshold BETWEEN 0 AND 1) on INSERT, NULL = default."""
    with _work(request) as conn:
        # The hostile values: a similarity threshold outside 0..1 (pg_trgm would fail at runtime).
        with pytest.raises(errors.CheckViolation, match="match_policy_version"):
            _policy_version(conn, 1.5)
        with pytest.raises(errors.CheckViolation, match="match_policy_version"):
            _policy_version(conn, -0.1)
        # The boundary the decision spells out with BETWEEN (inclusive) ...
        v_low = _policy_version(conn, 0.0)
        v_high = _policy_version(conn, 1.0)
        # ... and the NULL the 0011 column comment names as the default (pg_trgm 0.3).
        v_null = _policy_version(conn, None)
        stored = conn.execute(
            "SELECT trgm_threshold FROM work.match_policy_version "
            "WHERE entity_type = %s AND version = ANY(%s) ORDER BY version",
            [ENTITY_TYPE, [v_low, v_high, v_null]],
        ).fetchall()
        assert [r[0] for r in stored] == [0.0, 1.0, None]
