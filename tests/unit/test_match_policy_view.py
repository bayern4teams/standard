"""`work.match_policy` shows every column of `work.match_policy_version` (P2-S03).

stdwork/0004 made the view with `SELECT *`; PostgreSQL fixes the column list when the view is
created, so the columns that stdwork/0011 added (`trgm_threshold`, the tier-3 band, the models) were
never in the view, and a reader of the current policy could not see them.
"""

from __future__ import annotations

import psycopg
from support.containers import WorkDb

COLUMNS_SQL = (
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_schema = 'work' AND table_name = %s ORDER BY ordinal_position"
)


def test_the_current_policy_view_has_every_column_of_the_policy_table(work_db: WorkDb) -> None:
    with psycopg.connect(work_db.admin_url()) as conn:
        table = conn.execute(COLUMNS_SQL, ["match_policy_version"]).fetchall()
        view = conn.execute(COLUMNS_SQL, ["match_policy"]).fetchall()
    assert "trgm_threshold" in [c for (c,) in table], "the policy table lost trgm_threshold"
    assert view == table, "work.match_policy lacks columns of work.match_policy_version"


def test_std_app_reads_the_tier_one_threshold_from_the_policy_view(work_db: WorkDb) -> None:
    with psycopg.connect(work_db.app_url()) as conn:
        rows = conn.execute(
            "SELECT entity_type, trgm_threshold FROM work.match_policy ORDER BY entity_type"
        ).fetchall()
    assert len(rows) == 13 and all(threshold is None for _, threshold in rows)
    # #291 owner 2026-12-03 Q3: employment_type added the 13th entity type; the stdwork migration
    # must seed its policy row the way 0004 seeds the other twelve (p1_s01 T04 pins the same fact).
    assert "employment_type" in {entity_type for entity_type, _ in rows}
