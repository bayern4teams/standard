"""P3-S10 contract test T03 (40-phase-3.md P3-S10, the phase-3 exit; D35, #92): records forever. On
`decision_event`, `write_history`, `value_mapping`, `suggestion` and `match_policy_version`, as
`std_app` and as `std_admin`, every `UPDATE`, `DELETE` and `TRUNCATE` fails, and the rows are the
same afterwards.

Every table holds rows first (`p3_s10_world.plant_records`), so that a row-level rule has a row to
refuse. The error text must be the rule's: `permission denied` (the grant of `std_app`), or the
rule of the table (`append-only`, `only closing`). A typo, a missing column or an empty table
therefore does not pass. `TRUNCATE` is asked as `TRUNCATE ... CASCADE` of the superuser: a plain one
stops on the foreign keys before the rule is reached (P0-S04 T04, #181).
"""

from __future__ import annotations

import re

import psycopg
import pytest
from p3_s10_world import TABLES, UPDATES, fingerprint, plant_records
from psycopg import sql
from support.containers import WorkDb

REFUSED = "permission denied|append-only|only closing"


@pytest.mark.parametrize("role", ["std_app", "std_admin"])
@pytest.mark.parametrize("table", TABLES)
def test_P3_S10_T03_records_forever_update_delete_and_truncate_fail_as_std_app_and_std_admin(
    role: str, table: str, work_db: WorkDb
) -> None:
    plant_records(work_db)
    before = fingerprint(work_db, table)
    assert before[0] >= 1, f"work.{table} has no row to protect"
    url = work_db.app_url() if role == "std_app" else work_db.admin_url()
    name = sql.Identifier(table)
    truncate = sql.SQL("TRUNCATE work.{}{}").format(
        name, sql.SQL(" CASCADE" if role == "std_admin" else "")
    )
    statements = [
        *(sql.SQL(u) for u in UPDATES[table]),
        sql.SQL("DELETE FROM work.{}").format(name),
        truncate,
    ]
    for statement in statements:
        text = statement.as_string()
        with psycopg.connect(url, autocommit=True) as conn:
            try:
                conn.execute(statement)
            except psycopg.Error as exc:
                assert re.search(REFUSED, str(exc)), f"as {role}: {text!r} failed with: {exc}"
            else:
                pytest.fail(f"as {role}: {text!r} did not fail")
    assert fingerprint(work_db, table) == before, f"work.{table} changed as {role}"
