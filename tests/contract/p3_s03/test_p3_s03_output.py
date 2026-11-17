"""P3-S03 contract tests X01 and X02: what `std release impact` writes (40-phase-3.md P3-S03,
Output; D23, #17).

X01 checks the table the plan names (`work.release_impact_item`, migration `stdwork/0010_...`), X02
the report file and the `release.impact` event on one release with three touching and two safe
diff rows (only what the plan names, no format beyond that). Outcomes are read with the test's own
SQL and files (D1); expected values come from the planted input (L2). The surface the plan does
not name is in `p3_s03_world.py` and evidence/P3-S03/progress.md.
"""

from __future__ import annotations

from pathlib import Path
from random import Random

import psycopg
import pytest
from p3_s03_world import (
    LINE_NUMBERS,
    NEW_TITLE,
    Case,
    Plant,
    impact_world,
)
from support.containers import PgServer, WorkDb

ITEM_COLUMNS = {
    "release_id",
    "external_id",
    "change",
    "entity_id",
    "affected_value_ids",
    "status",
    "event_id",
}  # 40-phase-3.md P3-S03: work.release_impact_item(...)


def test_P3_S03_X01_release_impact_item_has_the_planned_columns_and_statuses(
    work_db: WorkDb,
) -> None:
    """The columns of the plan, `affected_value_ids` an array of bigint, and a status of `open`,
    `accepted` or `rejected` only."""
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        found = {
            r[0]: r[1]
            for r in conn.execute(
                "SELECT column_name, udt_name FROM information_schema.columns "
                "WHERE table_schema = 'work' AND table_name = 'release_impact_item'"
            ).fetchall()
        }
        assert set(found) == ITEM_COLUMNS, (
            f"work.release_impact_item has columns {sorted(found)}, the plan says "
            f"{sorted(ITEM_COLUMNS)}"
        )
        event = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p3-s03', 'system', 'release.impact', 'release', '1') RETURNING event_id"
        ).fetchone()
        assert event is not None
        insert = (
            "INSERT INTO work.release_impact_item (release_id, external_id, change, entity_id, "
            "affected_value_ids, status, event_id) VALUES (1, %s, 'removed', 1, '{1,2}', %s, %s)"
        )
        for status in ("open", "accepted", "rejected"):
            conn.execute(insert, (f"ok-{status}", status, event[0]))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert, ("bad", "decided", event[0]))
        stored = conn.execute(
            "SELECT status FROM work.release_impact_item ORDER BY external_id"
        ).fetchall()

    assert found["affected_value_ids"] == "_int8", f"affected_value_ids is {found}, plan: bigint[]"
    assert [r[0] for r in stored] == ["accepted", "open", "rejected"], f"stored: {stored}"


# --------------------------------------------------------------------------- X02


XI, OMICRON = NEW_TITLE["xi"], NEW_TITLE["omicron"]
RAW_V1, RAW_V2, RAW_V3, RAW_V4, RAW_V5 = (20, 17), (4,), (5,), (9, 1), (3,)
X02 = Case(
    "x02",
    "cip",
    # 3 touching: 02.0103 (removed, mapped), 02.0104 (added, "craft xi" is a mapped value),
    # 02.0101 (new name "craft omicron" is a mapped value); 2 safe: 03.0102 added, 03.01 renamed
    {
        "02.0103": "removed",
        "02.0104": "added",
        "02.0101": "changed",
        "03.0102": "added",
        "03.01": "changed",
    },
    {"02.0103": ["a1", "a2", "a3"], "02.0104": ["b"], "02.0101": ["c"]},
    (
        Plant("a1", "unrelated wood", "02.0103", method="review", raw=RAW_V1),
        Plant("a2", "other wood", "02.0103", method="review", raw=RAW_V2),
        Plant("a3", "third wood", "02.0103", method="review", binding="b2", raw=RAW_V3),
        Plant("b", XI, "01.0101", raw=RAW_V4),
        Plant("c", OMICRON, "01.0101", raw=RAW_V5),
    ),
    add={"02.0104": XI, "03.0102": NEW_TITLE["pi"]},
    rename={"02.0101": OMICRON, "03.01": NEW_TITLE["rho"]},
    remove=("02.0103",),
)


def test_P3_S03_X02_report_names_the_touching_items_and_the_affected_rows(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """The report `release-reports/cip2020-<version>.md` names the 3 touching concepts and holds the
    affected source rows of the removed concept: 46 = 20 + 17 + 4 + 5, the sum of its values'
    `raw_variant.occurrences` (each `observed_value` holds 100, so a sum of those is 300). The run
    left one `release.impact` event."""
    with impact_world(refdb, work_db, tmp_path, rng, X02) as o:
        pass

    assert o.report is not None, "the impact run wrote no release-reports/<source>-<version>.md"
    touching = ["02.0103", "02.0104", "02.0101"]
    assert set(o.items) == set(touching), f"touching items {sorted(o.items)}, planted {touching}"
    for external_id in touching:
        assert external_id in o.report, f"the report does not name {external_id}:\n{o.report}"
    assert 46 in {int(n) for n in LINE_NUMBERS.findall(o.report)}, (
        f"the report does not hold the 46 affected rows of 02.0103 (20 + 17 + 4 + 5):\n{o.report}"
    )
    assert len(o.event_ids) == 1, f"release.impact events of the run: {o.event_ids}"
