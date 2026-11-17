"""P3-S05 contract tests T01 to T04 (40-phase-3.md P3-S05, merges; D33, #18): `std entity merge
--from A --into B --reason R` (owner-only), the redirect and the status, the views and tier 0, the
refusals, the mappings with their event and the point-in-time reading, and a chain of merges.

The world is `p3_s05_world.merge_world`: a seeded CIP release (one `field_of_study` entity per
concept) with values and current mappings planted. Outcomes are read with the test's own SQL (D1);
expected values come from the plan and the planted input (L2). The point-in-time part of T03 uses
the plan's own rule (`valid_from <= D < valid_to`, redirects with `at <= D`) in SQL, because the
command `std entity at` belongs to P3-S07.
"""

from __future__ import annotations

from pathlib import Path

from contract.p3_s03.p3_s03_world import nv
from contract.p3_s04.p3_s04_world import current_mapping_of, rows, source_with_values
from p3_s05_world import (
    AFFECTED_A,
    CODES,
    CONTROL,
    T,
    db_now,
    entity_row,
    history,
    mapped_at,
    merge_events,
    merge_ok,
    merge_world,
    plant_entity_of_type,
    redirect_of,
    refuse,
    resolve,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb


def test_P3_S05_T01_merge_makes_a_redirect_marks_merged_and_resolves_in_views_and_tier_0(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        assert entity_row(w, a)[0] == "active" and entity_row(w, b)[0] == "active"
        assert not redirect_of(w, a), "the seeded entity A has a redirect before the merge"
        merge_ok(w, a, b)

        found = redirect_of(w, a)
        assert [(r[0], r[1]) for r in found] == [(a, b)], f"redirects of A: {found}"
        assert entity_row(w, a)[0] == "merged", f"A has status {entity_row(w, a)[0]!r}"
        assert entity_row(w, b)[0] == "active", f"B has status {entity_row(w, b)[0]!r}"

        # The public views (D20b) resolve A to B.
        assert resolve(w, a) == b and resolve(w, b) == b
        view = rows(
            w.ref_url,
            "SELECT current_entity_id, status FROM public_api.entity WHERE entity_id = %s",
            (a,),
        )
        assert view == [(b, "merged")], f"public_api.entity row of A: {view}"
        view = rows(
            w.ref_url,
            "SELECT current_entity_id FROM public_api.redirect WHERE old_entity_id = %s",
            (a,),
        )
        assert view == [(b,)], f"public_api.redirect row of A: {view}"

        # Tier 0 on A's trusted name resolves to B (P1-S05 T08): a source value equal to the name.
        name = T[CODES["A"]]
        trusted = rows(
            w.ref_url,
            "SELECT count(*) FROM ref.entity_name WHERE entity_id = %s AND name = %s "
            "AND trusted AND valid_to IS NULL AND scope_binding_id IS NULL",
            (a, name),
        )
        assert trusted == [(1,)], f"A has {trusted} trusted global names {name!r}, expected 1"
        with source_with_values(w, refdb, src_pg, tmp_path, [name]) as binding_id:  # type: ignore[arg-type]
            ran = run_std(["run", "--binding", str(binding_id)], w.env)
            assert ran.returncode == 0, f"`std run` exited {ran.returncode}"
            got = current_mapping_of(w.work_db, binding_id)[nv(name)]
            assert got == {"state": "resolved", "entity_id": b}, (
                f"tier 0 on A's trusted name {name!r} gave {got}, expected resolved to B ({b})"
            )


def test_P3_S05_T02_cycle_merge_into_a_merged_entity_and_across_types_are_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b, y = w.e["A"], w.e["B"], w.e["Y"]
        merge_ok(w, a, b)  # the control: the command works, and A is now merged into B

        refuse(w, b, a, "cycle: B into A after A into B")
        refuse(w, y, a, "into a merged entity")
        other = plant_entity_of_type(w.ref_url, "skill")  # the world's entities are field_of_study
        refuse(w, y, other, "across types, into the other type")
        refuse(w, other, y, "across types, from the other type")

        # Nothing of the refusals changed the merge itself.
        assert [(r[0], r[1]) for r in redirect_of(w, a)] == [(a, b)]
        assert entity_row(w, a)[0] == "merged" and entity_row(w, y)[0] == "active"
        assert len(merge_events(w)) == 1, f"entity.merge events: {merge_events(w)}"


def test_P3_S05_T03_mappings_move_to_b_with_the_merge_event_and_the_old_rows_are_closed(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        before = {label: history(w, label) for label in w.v}
        for label in AFFECTED_A:
            assert [(h["entity_id"], h["valid_to"]) for h in before[label]] == [(a, None)], (
                f"planted value {label}: {before[label]}"
            )
        t_before = db_now(w.work_url)
        merge_ok(w, a, b)
        t_after = db_now(w.work_url)

        events = merge_events(w)
        assert len(events) == 1, f"{len(events)} entity.merge events, expected exactly 1"
        merge_event = events[0]["event_id"]

        for label in AFFECTED_A:
            rows_of_value = history(w, label)
            assert len(rows_of_value) == 2, f"value {label}: {rows_of_value}"
            old, new = rows_of_value
            # The previous row is closed and otherwise as it was.
            assert old["valid_to"] is not None, f"value {label}: the row of A is not closed: {old}"
            assert {k: v for k, v in old.items() if k != "valid_to"} == {
                k: v for k, v in before[label][0].items() if k != "valid_to"
            }, f"value {label}: the closed row changed: {old} vs {before[label][0]}"
            # The new row: B, resolved, method propagation, the merge's one event.
            assert (new["state"], new["entity_id"], new["method"]) == ("resolved", b, "propagation")
            assert new["event_id"] == merge_event, (
                f"value {label}: the new row has event {new['event_id']}, the merge event is "
                f"{merge_event}"
            )
            assert new["valid_to"] is None
            assert old["valid_to"] <= new["valid_from"], f"value {label}: rows overlap: {old} {new}"
        # Every value mapped to A is now mapped to B: none is left on A.
        left = rows(
            w.work_url,
            "SELECT count(*) FROM work.value_mapping WHERE entity_id = %s AND valid_to IS NULL",
            (a,),
        )
        assert left == [(0,)], f"{left} current mappings still point to A"

        # Mappings of other entities or of no entity are not touched.
        for label in CONTROL:
            assert history(w, label) == before[label], f"value {label} changed"
        assert history(w, "x1") == before["x1"], "the mapping to X changed"

        # Point in time (P3-S07's rule, computed here): before the merge A, after it B.
        for label in AFFECTED_A:
            hist = history(w, label)
            assert mapped_at(hist, t_before) == [a], (
                f"{label} at {t_before}: {mapped_at(hist, t_before)}"
            )
            assert mapped_at(hist, t_after) == [b], (
                f"{label} at {t_after}: {mapped_at(hist, t_after)}"
            )
        at = rows(w.ref_url, "SELECT at FROM ref.entity_redirect WHERE old_entity_id = %s", (a,))
        assert t_before < at[0][0] <= t_after, (
            f"the redirect of A is dated {at}, not inside the merge window {t_before}..{t_after}"
        )


def test_P3_S05_T04_a_chain_x_to_a_then_a_to_b_resolves_x_to_b(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        x, a, b = w.e["X"], w.e["A"], w.e["B"]
        merge_ok(w, x, a)  # X -> A existed
        assert resolve(w, x) == a
        first = redirect_of(w, x)
        assert [(r[0], r[1]) for r in first] == [(x, a)], f"redirects of X: {first}"

        merge_ok(w, a, b)
        assert resolve(w, x) == b, f"resolve(X) = {resolve(w, x)}, expected B ({b})"
        assert resolve(w, a) == b
        # The existing redirect X -> A is left alone (resolve follows chains).
        assert redirect_of(w, x) == first, f"the redirect of X changed: {redirect_of(w, x)}"
        assert [(r[0], r[1]) for r in redirect_of(w, a)] == [(a, b)]
        view = rows(
            w.ref_url,
            "SELECT old_entity_id, current_entity_id FROM public_api.redirect "
            "WHERE old_entity_id = ANY(%s) ORDER BY old_entity_id",
            ([x, a],),
        )
        assert sorted(view) == sorted([(x, b), (a, b)]), f"public_api.redirect: {view}"
        status = [entity_row(w, e)[0] for e in (x, a, b)]
        assert status == ["merged", "merged", "active"], f"statuses of X, A, B: {status}"

        # A value mapped to X followed both merges: X, then A, then B (current).
        hist = history(w, "x1")
        assert [(h["entity_id"], h["valid_to"] is None) for h in hist] == [
            (x, False),
            (a, False),
            (b, True),
        ], f"mapping rows of the value of X: {hist}"
