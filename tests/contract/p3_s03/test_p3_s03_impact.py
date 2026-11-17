"""P3-S03 contract tests T01, T02 and T03: the classification of the diff rows as safe or touching
(40-phase-3.md P3-S03; D23, #17).

Every case plants a v1 and a v2 release of one source in the real file format, loads them, seeds v1
(one entity per concept), runs `std release diff`, plants values, bindings and the current mappings
tier 0 (or a reviewer) left for them, and runs `std release impact`. A touching diff row has a
`work.release_impact_item`; a safe row has none. Outcomes are read with the test's own SQL (D1).
Expected values come from the plan's table and the planted input (L2). The surface the plan does
not name is in `p3_s03_world.py` and evidence/P3-S03/progress.md.

The crosswalk row of the plan's table (a pair added or removed) has no test: P3-S02 builds no
crosswalk-row diff, so no diff row of that kind exists (question for the lead, progress.md).
"""

from __future__ import annotations

from pathlib import Path
from random import Random

import pytest
from p3_s03_world import (
    CIP_TITLE,
    G_FORMER,
    G_LEGAL,
    G_TRADING,
    NEW_TITLE,
    PREVIOUS,
    Case,
    Correction,
    Plant,
    impact_world,
    nv,
)
from support.containers import PgServer, WorkDb

T = CIP_TITLE
XI, OMICRON = NEW_TITLE["xi"], NEW_TITLE["omicron"]

CASES = [
    # ---- row 1: a concept added; touching if a trusted name equals the norm_value of a current
    # resolved tier-0 mapping of the same entity type
    Case(
        "concept_added",
        "cip",
        {"02.0104": "added"},
        {"02.0104": ["v"]},
        (Plant("v", XI, "01.0101"),),
        add={"02.0104": XI},
    ),
    Case(
        "concept_added_no_equal_value",
        "cip",
        {"02.0104": "added"},
        {},
        (Plant("v", XI + "s", "01.0101"),),
        add={"02.0104": XI},
    ),
    Case(
        "concept_added_value_needs_review_now",
        "cip",
        {"02.0104": "added"},
        {},
        (Plant("v", XI, "01.0101", state="needs_review", method="tier0.none", closed_before=True),),
        add={"02.0104": XI},
    ),
    Case(
        "concept_added_value_resolved_by_review",
        "cip",
        {"02.0104": "added"},
        {},
        (Plant("v", XI, "01.0101", method="review"),),
        add={"02.0104": XI},
    ),
    Case(
        "concept_added_value_of_another_entity_type",
        "cip",
        {"02.0104": "added"},
        {},
        (Plant("v", XI, "01.0101", etype="skill"),),
        add={"02.0104": XI},
    ),
    # ---- row 2: a trusted name added to an existing concept: the same rule
    Case(
        "name_added",
        "cip",
        {"02.0101": "changed"},
        {"02.0101": ["v"]},
        (Plant("v", XI, "01.0101"),),
        rename={"02.0101": XI},
    ),
    Case(
        "name_added_no_equal_value",
        "cip",
        {"02.0101": "changed"},
        {},
        (Plant("v", OMICRON, "01.0101"),),
        rename={"02.0101": XI},
    ),
    # ---- row 3: a trusted name removed (or made untrusted): a current resolved tier0.alias or
    # tier0.code mapping matched that name (its name_id is in `candidates`), or an in-place
    # correction wrote it
    Case(
        "name_removed_matched_by_a_mapping",
        "cip",
        {"01.0102": "changed"},
        {"01.0102": ["v"]},
        (Plant("v", T["01.0102"], "01.0102", matched=T["01.0102"]),),
        rename={"01.0102": OMICRON},
    ),
    Case(
        "name_removed_but_the_mapping_matched_the_code",
        "cip",
        {"01.0102": "changed"},
        {},
        (Plant("v", "01.0102", "01.0102", method="tier0.code", matched="01.0102"),),
        rename={"01.0102": OMICRON},
    ),
    Case(
        "name_removed_written_by_an_in_place_correction",
        "cip",
        {"01.0103": "changed"},
        {"01.0103": None},
        corrections=(Correction(T["01.0103"]),),
        rename={"01.0103": OMICRON},
    ),
    Case(
        "name_removed_other_text_written_in_place",
        "cip",
        {"01.0103": "changed"},
        {},
        corrections=(Correction(T["01.0103"] + " extra"),),
        rename={"01.0103": OMICRON},
    ),
    Case(
        "name_made_untrusted",
        "gleif",
        {"R3": "changed"},
        {"R3": ["v"]},
        (Plant("v", G_FORMER, "R3", matched=G_FORMER),),
        gleif={3: {"other": [(G_FORMER, "en", PREVIOUS)]}},
        etype="organization",
    ),
    Case(
        "untrusted_name_removed",
        "gleif",
        {"R4": "changed"},
        {},
        (Plant("v", G_TRADING, "R4", method="review"),),
        gleif={4: {"other": []}},
        etype="organization",
    ),
    # ---- row 4: a concept removed or deprecated: its entity is the target of a current resolved
    # mapping (any method)
    Case(
        "concept_removed_with_a_mapping",
        "cip",
        {"02.0103": "removed"},
        {"02.0103": ["v"]},
        (Plant("v", "unrelated wood", "02.0103", method="review"),),
        remove=("02.0103",),
    ),
    Case(
        "concept_removed_mapping_of_another_entity",
        "cip",
        {"02.0103": "removed"},
        {},
        (Plant("v", "unrelated wood", "01.0101", method="review"),),
        remove=("02.0103",),
    ),
    Case(
        "concept_deprecated_with_a_mapping",
        "gleif",
        {"R2": "changed"},
        {"R2": ["v"]},
        (Plant("v", G_LEGAL[2], "R2", matched=G_LEGAL[2]),),
        gleif={2: {"registration_status": "MERGED"}},
        etype="organization",
    ),
    Case(
        "concept_deprecated_mapping_of_another_entity",
        "gleif",
        {"R2": "changed"},
        {},
        (Plant("v", G_LEGAL[5], "R5", matched=G_LEGAL[5]),),
        gleif={2: {"registration_status": "RETIRED"}},
        etype="organization",
    ),
    # ---- row 5: a parent or relation changed: never touching for mappings
    Case(
        "parent_changed_with_a_mapping",
        "isic",
        {"05": "changed"},
        {},
        (Plant("v", nv("Coal"), "05", matched="Coal"),),
        etype="industry",
    ),
    # ---- row 6: attributes changed: the entity is the target of a resolved tier0.org_rule or
    # tier0.loc_rule mapping
    Case(
        "attribute_changed_org_rule",
        "gleif",
        {"R1": "changed"},
        {"R1": ["v"]},
        (Plant("v", G_LEGAL[1], "R1", method="tier0.org_rule", matched=G_LEGAL[1]),),
        gleif={1: {"country": "FR"}},
        etype="organization",
    ),
    Case(
        "attribute_changed_loc_rule",
        "gleif",
        {"R1": "changed"},
        {"R1": ["v"]},
        (Plant("v", G_LEGAL[1], "R1", method="tier0.loc_rule", matched=G_LEGAL[1]),),
        gleif={1: {"country": "FR"}},
        etype="organization",
    ),
    Case(
        "attribute_changed_mapping_without_a_rule",
        "gleif",
        {"R1": "changed"},
        {},
        (Plant("v", G_LEGAL[1], "R1", matched=G_LEGAL[1]),),
        gleif={1: {"country": "FR"}},
        etype="organization",
    ),
    Case(
        "attribute_changed_rule_mapping_of_another_entity",
        "gleif",
        {"R1": "changed"},
        {},
        (Plant("v", G_LEGAL[5], "R5", method="tier0.org_rule", matched=G_LEGAL[5]),),
        gleif={1: {"country": "FR"}},
        etype="organization",
    ),
]


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_P3_S03_T01_each_diff_row_is_safe_or_touching_as_the_table_says(
    case: Case, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """One case per row of the plan's classification table, plus its negative cases. The touching
    diff rows have exactly one `release_impact_item` each, with the values of the rule in
    `affected_value_ids`; every other diff row of the case has none. The plan's crosswalk row has
    no case (no crosswalk diff exists)."""
    with impact_world(refdb, work_db, tmp_path, rng, case) as o:
        pass

    assert o.ran.returncode == 0
    assert set(o.items) == set(o.expected), (
        f"touching items {sorted(o.items)}, expected {sorted(o.expected)} for the diff {o.diff}"
    )
    for external_id, labels in o.expected.items():
        item = o.items[external_id]
        if labels is not None:
            assert item["affected"] == labels, (
                f"{external_id}: affected_value_ids {item['affected']}, planted {labels} "
                f"(values {o.ids})"
            )
        assert item["status"] == "open", f"{external_id}: status {item['status']!r}"
        assert item["event_id"] in o.event_ids, (
            f"{external_id}: event_id {item['event_id']} is not a release.impact event "
            f"{o.event_ids}"
        )
    assert len(o.event_ids) == 1, f"release.impact events of the run: {o.event_ids}"


# --------------------------------------------------------------------------- T02

T02 = Case(
    "t02",
    "cip",
    {"02.0101": "changed"},
    {"02.0101": ["v"]},
    (Plant("v", XI, "01.0101"),),
    rename={"02.0101": XI},
)


def test_P3_S03_T02_a_name_added_to_b_equal_to_a_value_resolved_to_a_touches(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """Concept B (02.0101) gets the new trusted name "Craft Xi". The value "craft xi" is resolved by
    tier 0 to entity A (the seeded entity of 01.0101). The diff row of B is touching, with that
    value in `affected_value_ids`; the old title of B that went away was matched by no mapping, so
    it adds nothing."""
    with impact_world(refdb, work_db, tmp_path, rng, T02) as o:
        pass

    assert set(o.items) == {"02.0101"}, f"touching items: {sorted(o.items)}"
    assert o.items["02.0101"]["affected"] == [o.ids["v"]], (
        f"affected_value_ids {o.items['02.0101']['affected']}, the value is {o.ids['v']}"
    )
    assert o.items["02.0101"]["entity_id"] is not None, "an item names no entity"


# --------------------------------------------------------------------------- T03

T03 = Case("t03", "cip", {"02.0103": "removed"}, {}, remove=("02.0103",))


def test_P3_S03_T03_a_removed_concept_with_no_mappings_is_safe(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """Concept 02.0103 is removed and no value is mapped to its entity (no value exists at all):
    safe, so no item. The command ran: it left its `release.impact` event and its report."""
    with impact_world(refdb, work_db, tmp_path, rng, T03) as o:
        pass

    assert o.items == {}, f"items for a removed concept without mappings: {o.items}"
    assert o.diff == {"02.0103": "removed"}, f"the planted diff: {o.diff}"
    assert len(o.event_ids) == 1, f"release.impact events of the run: {o.event_ids}"
    assert o.report is not None, "the impact run wrote no release-reports/<source>-<version>.md"
