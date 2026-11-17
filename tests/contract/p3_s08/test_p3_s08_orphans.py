"""P3-S08 contract tests T01 and T02 (40-phase-3.md P3-S08, nightly orphan check `std ops
orphan-check`; D20a, D33), and the checks that the plan lists one by one.

The world is `p3_s05_world.merge_world`: a seeded CIP release in a fresh stdref (one entity per
concept) with values and current mappings planted in the test's own stdwork. A planted orphan is
a row with a number that exists nowhere (`p3_s08_world`), written with the test's own SQL as
`std_admin`. The check is run as a real command, and its result is read from the exit code, the
`ops.orphan_check` event and the output (D1). Expected values come from the plan and the planted
input (L2).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import psycopg
import pytest
from contract.p3_s04.p3_s04_world import mapping_rows, rows
from contract.p3_s05.p3_s05_world import MWorld, merge_world
from p3_s08_world import (
    BAD_ENTITY,
    ROW_ID,
    assert_clean,
    assert_reported,
    check_events,
    numbers,
    one_new_event,
    orphan_check,
    plant_candidate_name,
    plant_candidate_rejection,
    plant_entity_event,
    plant_merge_suggestion,
    plant_name_event,
    plant_relation_event,
    plant_relation_suggestion,
    plant_release_impact_item,
    plant_suggestion,
    plant_value_mapping,
    text_numbers,
)
from support.containers import PgServer, WorkDb

CAP = 100  # plan: "counts plus up to 100 IDs each"
N_CAP = 120


def test_P3_S08_T01_a_clean_state_reports_all_counts_0_and_exits_0(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        # The state is not empty: the check has entities, names, events and mappings to look at.
        counts = rows(
            w.ref_url,
            "SELECT (SELECT count(*) FROM ref.entity), (SELECT count(*) FROM ref.entity_name)",
        )[0]
        mappings = rows(w.work_url, "SELECT count(*) FROM work.value_mapping")[0][0]
        assert counts[0] > 0 and counts[1] > 0 and mappings > 0, (
            f"the planted world is empty: {counts}, {mappings} mappings"
        )
        before = check_events(w.work_url)
        rc, text = orphan_check(w.env)
        assert_clean(w.work_url, before, rc, text)

        # A second run is a second record; the state is still clean (nothing was changed).
        rc, text = orphan_check(w.env)
        assert rc == 0, f"the second check exited {rc}:\n{text[-1500:]}"
        assert len(check_events(w.work_url)) == len(before) + 2


def test_P3_S08_T02_a_planted_orphan_is_reported_exactly_and_exits_non_zero(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        ids = plant_value_mapping(w)
        before_rows = mapping_rows(w.work_db)
        before = check_events(w.work_url)
        rc, text = orphan_check(w.env)
        assert_reported(w.work_url, before, rc, text, ids, "a value_mapping row with no entity")
        # D33: the IDs are never deleted or reused; the check only reports.
        assert mapping_rows(w.work_db) == before_rows, "the check changed work.value_mapping"
        planted = rows(
            w.work_url, "SELECT entity_id FROM work.value_mapping WHERE mapping_id = %s", (ROW_ID,)
        )
        assert planted == [(BAD_ENTITY,)], f"the planted row after the check: {planted}"


# Each entry: the plan's list of 40-phase-3.md P3-S08, items 1 and 2, one planted row per case.
STDWORK_TO_STDREF = [
    pytest.param(plant_value_mapping, id="value_mapping.entity_id"),
    pytest.param(plant_candidate_name, id="candidates.name_id"),
    pytest.param(plant_suggestion, id="suggestion.entity_id"),
    pytest.param(plant_candidate_rejection, id="candidate_rejection.entity_id"),
    pytest.param(plant_merge_suggestion, id="merge_suggestion.entity_b"),
    pytest.param(plant_relation_suggestion, id="relation_suggestion.object_id"),
    pytest.param(plant_release_impact_item, id="release_impact_item.entity_id"),
]
STDREF_TO_STDWORK = [
    pytest.param(plant_entity_event, id="entity.created_event_id"),
    pytest.param(plant_name_event, id="entity_name.event_id"),
    pytest.param(plant_relation_event, id="entity_relation.event_id"),
]


@pytest.mark.parametrize("plant", STDWORK_TO_STDREF + STDREF_TO_STDWORK)
def test_P3_S08_T02a_every_listed_reference_is_checked(
    plant: Callable[[MWorld], set[int]], refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        ids = plant(w)
        before = check_events(w.work_url)
        rc, text = orphan_check(w.env)
        assert rc != 0, f"{plant.__name__}: exit 0 with an orphan:\n{text[-1500:]}"
        assert_reported(w.work_url, before, rc, text, ids, plant.__name__)


def test_P3_S08_T02b_counts_every_orphan_and_lists_at_most_100_ids(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    entity_ids = {BAD_ENTITY + i for i in range(N_CAP)}
    row_ids = {ROW_ID + i for i in range(N_CAP)}
    with merge_world(refdb, work_db, tmp_path) as w:
        with psycopg.connect(w.work_url, autocommit=True) as c:
            ev = c.execute("SELECT min(event_id) FROM work.decision_event").fetchone()
            binding = c.execute("SELECT min(binding_id) FROM work.source_binding").fetchone()
            assert ev is not None and binding is not None
            for i in range(N_CAP):
                value = c.execute(
                    "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                    "display_value, occurrences) VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
                    (binding[0], f"p3s08 cap {i}", f"p3s08 cap {i}"),
                ).fetchone()
                assert value is not None
                c.execute(
                    "INSERT INTO work.value_mapping (mapping_id, value_id, state, entity_id, "
                    "match_type, method, ref_fingerprint, event_id) OVERRIDING SYSTEM VALUE "
                    "VALUES (%s, %s, 'resolved', %s, 'exact', 'review', 'p3s08', %s)",
                    (ROW_ID + i, value[0], BAD_ENTITY + i, ev[0]),
                )
        before = check_events(w.work_url)
        rc, text = orphan_check(w.env)
        assert rc != 0, f"the check exited 0 with {N_CAP} orphans:\n{text[-1500:]}"
        _, payload = one_new_event(w.work_url, before)
        nums = numbers(payload)
        assert N_CAP in nums, f"the payload has no count {N_CAP}: {sorted(nums)[:20]}"
        listed = nums | text_numbers(text)
        by_entity, by_row = listed & entity_ids, listed & row_ids
        assert max(len(by_entity), len(by_row)) >= 1 and max(len(by_entity), len(by_row)) <= CAP, (
            f"{len(by_entity)} missing entity IDs and {len(by_row)} row IDs are listed, "
            f"expected at most {CAP} of each and some"
        )
