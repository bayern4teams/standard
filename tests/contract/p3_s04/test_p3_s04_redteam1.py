"""P3-S04 red team round 1 tests (evidence/P3-S04/REDTEAM.md, findings F1 to F3).

Only what the plan text of P3-S04 supports is asserted; where the plan is silent the test asserts a
property, never a form (a refusal or a no-op both pass). Outcomes are read with the test's own SQL
(D1); expected values come from the planted input (L2). F3 asserts only the touching case
(`accept_change` = "apply the change"); the automatic case is an owner item in
evidence/P3-S04/progress.md.
"""

from __future__ import annotations

from pathlib import Path
from random import Random

import pytest
from contract.p0_s07.p0_s07_refdata import load, write_cip_release
from contract.p1_s13.p1_s13_world import Rest
from contract.p3_s02.p3_s02_world import CIP, diff_ok
from contract.p3_s03.p3_s03_world import (
    CIP_V1,
    G_LEGAL,
    Case,
    Plant,
    cip_rows,
    entity_of,
    impact_ok,
    impact_world,
    plant_values,
)
from p3_s04_world import (
    ACCEPT,
    KEEP,
    SAFE,
    T,
    add_argilla,
    apply,
    apply_ok,
    current_names,
    events_apply,
    field_text,
    item_statuses,
    record_of,
    release_status,
    rows,
)
from support.containers import PgServer, WorkDb

V3 = "2020-v3z"


def test_P3_S04_RT1_F1_applying_an_older_validated_release_never_replaces_the_newest(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    with impact_world(refdb, work_db, tmp_path, rng, SAFE) as o:
        write_cip_release(tmp_path / "data", V3, cip_rows({"03.0103": "Craft Rho Three"}, {}, []))
        loaded = load(o.env, CIP, V3)
        assert loaded.returncode == 0, f"load {V3} exited {loaded.returncode}"
        diff_ok(o.env, CIP, V3)
        impact_ok(o.env, CIP, V3)
        assert release_status(o.ref_url, CIP, o.version) == "validated"
        assert release_status(o.ref_url, CIP, V3) == "validated"
        apply_ok(o.env, CIP, V3)  # the newest validated release
        assert release_status(o.ref_url, CIP, V3) == "active"
        apply(o.env, CIP, o.version)  # the older one: refused or a no-op, the plan does not say
        statuses = {v: release_status(o.ref_url, CIP, v) for v in (CIP_V1, o.version, V3)}
        assert statuses[V3] == "active", (
            f"after applying v3 and then the older v2 the newest release {V3} is not active: "
            f"{statuses}"
        )
        assert statuses[o.version] != "active", (
            f"the older release {o.version} is active and has superseded the newer {V3}: {statuses}"
        )


@pytest.mark.review
def test_P3_S04_RT1_F2_a_value_mapped_after_impact_ran_never_loses_its_entity_or_name_silently(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    svc = request.getfixturevalue("argilla")
    case = Case(
        "apply_late",
        "cip",
        {"02.0102": "changed", "02.0103": "removed"},
        {},
        rename={"02.0102": "Craft Psi"},
        remove=("02.0103",),
    )
    with impact_world(refdb, work_db, tmp_path, rng, case) as o:
        assert o.items == {}, f"impact made items {sorted(o.items)}, planned none"
        add_argilla(o.env, svc)
        # values mapped after `release impact` ran: one to the removed concept, one by the old name
        # of the renamed concept
        rows(work_db.admin_url(), "UPDATE work.source_db SET name = 'p3s04_first' RETURNING 1")
        late = Case(
            "late",
            "cip",
            {},
            {},
            (
                Plant("late1", T["02.0103"], "02.0103", matched=T["02.0103"]),
                Plant("late2", T["02.0102"], "02.0102", matched=T["02.0102"], binding="b2"),
            ),
        )
        plant_values(work_db, o.ref_url, CIP, late)
        apply(o.env, CIP, o.version)  # may apply, ask for review, or refuse; none is prescribed
        events_apply(o.env)
        removed, renamed = (entity_of(o.ref_url, CIP, c) for c in ("02.0103", "02.0102"))
        ((status,),) = rows(
            o.ref_url, "SELECT status::text FROM ref.entity WHERE entity_id = %s", (removed,)
        )
        items = item_statuses(work_db, o.release_id)
        assert status == "active" or "02.0103" in items, (
            f"entity {removed} of the removed concept 02.0103 is {status}, a current resolved "
            f"mapping points to it and no impact item exists for it (items: {items})"
        )
        old = [n for n in current_names(o.ref_url, renamed) if n["name"] == T["02.0102"]]
        assert old or "02.0102" in items, (
            f"the old name {T['02.0102']!r} of entity {renamed} is closed, a current resolved "
            f"mapping was matched by it and no impact item exists for it (items: {items})"
        )


ORG_DATASET = "std_release_impact_organization"


@pytest.mark.review
def test_P3_S04_RT1_F3_accept_change_applies_the_changed_attribute(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    stale = rest.dataset(ORG_DATASET)
    if stale is not None:  # the dataset name is fixed by the type: remove an earlier test's own
        rest.ok("DELETE", f"/api/v1/datasets/{stale['id']}")
    case = Case(
        "apply_attribute",
        "gleif",
        {"R1": "changed"},
        {"R1": ["v"]},
        (Plant("v", G_LEGAL[1], "R1", method="tier0.org_rule", matched=G_LEGAL[1]),),
        gleif={1: {"country": "FR"}},
        etype="organization",
    )
    with impact_world(refdb, work_db, tmp_path, rng, case) as o:
        (lei,) = o.items
        entity = entity_of(o.ref_url, o.source, lei)
        add_argilla(o.env, svc)
        apply_ok(o.env, o.source, o.version)
        ds_id = rest.must_dataset(ORG_DATASET)["id"]
        (question,) = (
            name
            for name, q in rest.questions(ds_id).items()
            if q["settings"]["type"] == "label_selection"
            and {x["value"] for x in q["settings"]["options"]} == {ACCEPT, KEEP}
        )
        record = record_of(rest.records(ds_id), lei)
        assert field_text(record), f"the record of {lei} shows no text"
        rest.submit(rest.new_user(), record["id"], {question: ACCEPT}, "submitted")
        apply_ok(o.env, o.source, o.version)
        events_apply(o.env)
        assert item_statuses(work_db, o.release_id) == {lei: "accepted"}
        current = rows(
            o.ref_url,
            "SELECT value FROM ref.entity_attribute WHERE entity_id = %s AND key = 'country' "
            "AND valid_to IS NULL",
            (entity,),
        )
        assert [str(r[0]) for r in current] == ["FR"], (
            f"the accepted change of {lei} (country DE to FR) left the current country "
            f"attribute as {current}"
        )
