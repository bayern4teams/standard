"""P3-S04 contract tests T01 and T02 and X03 to X05, marker `review` (40-phase-3.md P3-S04, apply;
D23, #17, X3.1): `std release apply` on a release with safe and touching changes, and the decisions
of the touching items through the Argilla REST API.

The world is the TOUCHING case of `p3_s04_world.py`: CIP v1 active, v2 validated, with a name
removed that two values were matched by, a new concept named like a value, a new concept and a
removed concept that nothing touches, and one value no change reaches. Outcomes are read with the
test's own SQL and REST calls (D1); expected values come from the plan and the planted input (L2).
What the plan does not name (the dataset layout, how a decision is read back) is in the docstring of
`p3_s04_world.py` and evidence/P3-S04/progress.md.
"""

from __future__ import annotations

from pathlib import Path
from random import Random

import pytest
from contract.p3_s03.p3_s03_world import CIP_V1, entity_of, nv
from p3_s04_world import (
    ACCEPT,
    AFFECTED,
    ENTITY_TYPE,
    ITEM_A,
    ITEM_B,
    KEEP,
    OMEGA,
    OMICRON,
    REVIEW_ACTIONS,
    XI,
    T,
    current_names,
    decision_question,
    event_action,
    field_text,
    item_statuses,
    mapping_rows,
    record_of,
    release_status,
    review_events,
    rows,
    touching_world,
)
from support.containers import PgServer, WorkDb


@pytest.mark.review
def test_P3_S04_T01_mappings_are_unchanged_by_apply_and_every_decided_mapping_has_a_review_event(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with touching_world(request, refdb, work_db, tmp_path, rng) as a:
        after_apply = mapping_rows(work_db)
        assert after_apply == a.before, (
            f"right after the apply the value_mapping rows differ from the snapshot: "
            f"{len(a.before)} rows before, {len(after_apply)} after; changed or new rows "
            f"{[r for r in after_apply if r not in a.before][:5]}"
        )
        a.decide({ITEM_A: ACCEPT, ITEM_B: ACCEPT})
        created = a.new_mappings()
        assert created, "the two accepted impact items created no mapping row"
        for mapping_id, value_id, event_id in created:
            action, _, _ = event_action(work_db, event_id)
            assert action in REVIEW_ACTIONS, (
                f"mapping row {mapping_id} (value {value_id}) has event {event_id} with action "
                f"{action!r}, expected one of {REVIEW_ACTIONS}"
            )
        for label in AFFECTED:
            value_id = a.out.ids[label]
            found = review_events(work_db, value_id)
            assert len(found) == 1, (
                f"affected value {label} ({value_id}) has {len(found)} review events {found}, "
                "expected exactly 1"
            )


@pytest.mark.review
def test_P3_S04_T02_deciding_changes_exactly_the_affected_mappings_each_with_its_own_event(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with touching_world(request, refdb, work_db, tmp_path, rng) as a:
        a.decide({ITEM_A: ACCEPT, ITEM_B: ACCEPT})
        created = a.new_mappings()
        affected = {a.out.ids[label] for label in AFFECTED}
        changed = {value_id for _, value_id, _ in created}
        assert changed == affected, (
            f"values with a new mapping row {sorted(changed)}, affected values {sorted(affected)}"
        )
        control = a.out.ids["ctl"]
        kept = [r for r in a.before if r[1] == control]
        now = [r for r in mapping_rows(work_db) if r[1] == control]
        assert now == kept, f"the mapping of the value no change reaches changed: {kept} -> {now}"
        event_ids = [event_id for _, _, event_id in created]
        assert len(set(event_ids)) == len(event_ids), (
            f"new mapping rows share events: {event_ids} (each mapping needs its own event)"
        )
        for _, value_id, event_id in created:
            _, kind, subject = event_action(work_db, event_id)
            assert (kind, subject) == ("value", str(value_id)), (
                f"event {event_id} of the new mapping of value {value_id} is about {kind} {subject}"
            )


@pytest.mark.review
def test_P3_S04_X03_touching_changes_wait_in_a_dataset_and_the_old_names_stay_valid(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with touching_world(request, refdb, work_db, tmp_path, rng) as a:
        o = a.out
        records = a.records()
        assert len(records) == 2, f"{len(records)} records in the dataset, one per touching item"
        decision_question(a.rest)  # one label question with exactly accept_change and keep
        shown_a = field_text(record_of(records, ITEM_A))
        shown_b = field_text(record_of(records, ITEM_B))
        assert T[ITEM_A] in shown_a, f"item {ITEM_A}: affected value {T[ITEM_A]!r} not shown"
        assert XI in shown_b, f"item {ITEM_B}: affected value {XI!r} not shown"
        target_b = entity_of(o.ref_url, o.source, "01.0101")
        assert T["01.0101"] in shown_b or str(target_b) in shown_b, (
            f"item {ITEM_B}: the current mapping (entity {target_b}, {T['01.0101']!r}) not shown "
            f"in {shown_b!r}"
        )
        assert item_statuses(work_db, o.release_id) == {ITEM_A: "open", ITEM_B: "open"}
        assert release_status(o.ref_url, o.source, o.version) == "active"
        assert release_status(o.ref_url, o.source, CIP_V1) == "superseded"
        names_a = current_names(o.ref_url, entity_of(o.ref_url, o.source, ITEM_A))
        assert any(n["name"] == T[ITEM_A] and n["scope"] is None for n in names_a), (
            f"the old name {T[ITEM_A]!r} is not a current global name of {ITEM_A}: {names_a}"
        )
        pending = rows(
            o.ref_url,
            "SELECT entity_id, name FROM ref.entity_name WHERE entity_type = %s "
            "AND norm_name = ANY(%s) AND valid_to IS NULL",
            (ENTITY_TYPE, [nv(OMICRON), nv(XI)]),
        )
        assert pending == [], f"names of undecided touching changes are already current: {pending}"
        safe = entity_of(o.ref_url, o.source, "03.0102")
        assert any(n["name"] == OMEGA for n in current_names(o.ref_url, safe)), (
            f"the safe new concept 03.0102 has no name {OMEGA!r}"
        )


@pytest.mark.review
def test_P3_S04_X04_keep_keeps_the_mapping_and_the_old_name_as_a_scoped_alias(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with touching_world(request, refdb, work_db, tmp_path, rng) as a:
        o = a.out
        a.decide({ITEM_A: KEEP, ITEM_B: KEEP})
        assert mapping_rows(work_db) == a.before, "`keep` changed a mapping row"
        assert item_statuses(work_db, o.release_id) == {ITEM_A: "rejected", ITEM_B: "rejected"}
        names = current_names(o.ref_url, entity_of(o.ref_url, o.source, ITEM_A))
        for label in ("a1", "a2"):
            value_id = o.ids[label]
            binding_id = o.values_of[value_id]
            assert any(
                n["name"] == T[ITEM_A] and n["scope"] == binding_id and n["trusted"] for n in names
            ), f"no trusted alias {T[ITEM_A]!r} scoped to binding {binding_id} in {names}"
            found = review_events(work_db, value_id)
            assert [action for _, action in found] == ["review.approve"], (
                f"value {label}: review events {found}, expected one review.approve"
            )


@pytest.mark.review
def test_P3_S04_X05_accept_change_applies_the_new_names(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with touching_world(request, refdb, work_db, tmp_path, rng) as a:
        o = a.out
        a.decide({ITEM_A: ACCEPT, ITEM_B: ACCEPT})
        assert item_statuses(work_db, o.release_id) == {ITEM_A: "accepted", ITEM_B: "accepted"}
        names_a = current_names(o.ref_url, entity_of(o.ref_url, o.source, ITEM_A))
        assert any(n["name"] == OMICRON for n in names_a), (
            f"the new name {OMICRON!r} of {ITEM_A} is not current: {names_a}"
        )
        assert not any(n["name"] == T[ITEM_A] and n["scope"] is None for n in names_a), (
            f"the removed name {T[ITEM_A]!r} is still a current global name of {ITEM_A}: {names_a}"
        )
        names_b = current_names(o.ref_url, entity_of(o.ref_url, o.source, ITEM_B))
        assert any(n["name"] == XI for n in names_b), (
            f"the new concept {ITEM_B} has no current name {XI!r}: {names_b}"
        )
