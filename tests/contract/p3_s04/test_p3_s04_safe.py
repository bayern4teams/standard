"""P3-S04 contract tests T03, X01 and X02 (40-phase-3.md P3-S04, apply; D23, #17): the safe part of
`std release apply`, with no touching item (so no Argilla; a release with nothing to review needs
none, owner item 7 in evidence/P3-S04/progress.md).

Every case plants a v1 and a v2 release of one source in the real file format, loads them, seeds v1,
runs `std release diff` and `std release impact` (the world of P3-S03), then applies. Outcomes are
read with the test's own SQL (D1); expected values come from the plan and the planted input (L2).
"""

from __future__ import annotations

from pathlib import Path
from random import Random

from contract.p3_s03.p3_s03_world import CIP_V1, Case, entity_of, impact_world
from p3_s04_world import (
    OMEGA,
    PARENT,
    PSI,
    SAFE,
    XI,
    activation_events,
    apply_ok,
    current_mapping_of,
    current_names,
    release_status,
    rows,
    source_with_values,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb


def test_P3_S04_X01_safe_changes_new_entities_new_names_and_status_changes_apply_automatically(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with impact_world(refdb, work_db, tmp_path, rng, SAFE) as o:
        assert o.items == {}, f"the safe case made impact items {sorted(o.items)}"
        apply_ok(o.env, o.source, o.version)
        added = entity_of(o.ref_url, o.source, "03.0102")
        ((etype, status),) = rows(
            o.ref_url, "SELECT entity_type, status FROM ref.entity WHERE entity_id = %s", (added,)
        )
        assert (etype, status) == ("field_of_study", "active"), (
            f"the entity of the new concept 03.0102 is {etype}/{status}"
        )
        names = current_names(o.ref_url, added)
        assert any(n["name"] == OMEGA and n["trusted"] for n in names), (
            f"the new concept has no current trusted name {OMEGA!r}: {names}"
        )
        renamed = current_names(o.ref_url, entity_of(o.ref_url, o.source, "02.0102"))
        assert any(n["name"] == PSI and n["trusted"] for n in renamed), (
            f"the new name {PSI!r} of 02.0102 is not a current trusted name: {renamed}"
        )
        removed = entity_of(o.ref_url, o.source, "02.0103")
        ((state,),) = rows(
            o.ref_url, "SELECT status FROM ref.entity WHERE entity_id = %s", (removed,)
        )
        assert state != "active", "the entity of the removed concept 02.0103 is still active"


def test_P3_S04_X02_the_release_becomes_active_through_a_release_activate_event(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with impact_world(refdb, work_db, tmp_path, rng, SAFE) as o:
        assert release_status(o.ref_url, o.source, o.version) == "validated"
        apply_ok(o.env, o.source, o.version)
        assert release_status(o.ref_url, o.source, o.version) == "active"
        assert release_status(o.ref_url, o.source, CIP_V1) == "superseded"
        found = activation_events(o.work_db, o.release_id)
        assert len(found) == 1, f"{len(found)} release.activate events name release {o.release_id}"
        applied = rows(
            o.ref_url, "SELECT 1 FROM ref.applied_event WHERE event_id = %s", (found[0],)
        )
        assert applied, (
            f"event {found[0]} is not in ref.applied_event: not applied through the outbox"
        )


def test_P3_S04_X02b_a_changed_parent_applies_automatically(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with impact_world(refdb, work_db, tmp_path, rng, PARENT) as o:
        assert o.items == {}, f"the parent case made impact items {sorted(o.items)}"
        apply_ok(o.env, o.source, o.version)
        division, section_a = (entity_of(o.ref_url, o.source, c) for c in ("05", "A"))
        parents = rows(
            o.ref_url,
            "SELECT object_id FROM ref.entity_relation WHERE subject_id = %s "
            "AND relation_type = 'parent' AND valid_to IS NULL",
            (division,),
        )
        assert [int(p[0]) for p in parents] == [section_a], (
            f"current parents of division 05 (entity {division}): {parents}, expected section A "
            f"(entity {section_a})"
        )


def test_P3_S04_T03_a_new_cip_code_is_resolvable_by_tier_0_in_the_next_run(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    case = Case("apply_new_code", "cip", {"02.0104": "added"}, {}, add={"02.0104": XI})
    with impact_world(refdb, work_db, tmp_path, rng, case) as o:
        assert o.items == {}, f"the case made impact items {sorted(o.items)}"
        with source_with_values(o, refdb, src_pg, tmp_path, ["02.0104"]) as binding_id:
            first = run_std(["run", "--binding", str(binding_id)], o.env)
            assert first.returncode == 0, f"`std run` before apply exited {first.returncode}"
            before = current_mapping_of(o.work_db, binding_id)["02.0104"]
            assert before["state"] != "resolved", f"the code is resolved before the apply: {before}"
            apply_ok(o.env, o.source, o.version)
            second = run_std(["run", "--binding", str(binding_id)], o.env)
            assert second.returncode == 0, f"`std run` after apply exited {second.returncode}"
            after = current_mapping_of(o.work_db, binding_id)["02.0104"]
            expected = entity_of(o.ref_url, o.source, "02.0104")
            assert after == {"state": "resolved", "entity_id": expected}, (
                f"after the apply the new code 02.0104 maps to {after}, expected resolved to the "
                f"entity {expected} of the new concept"
            )
