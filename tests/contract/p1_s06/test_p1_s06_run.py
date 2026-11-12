"""P1-S06 contract tests T01-T03, T05 and T06 (20-phase-1.md P1-S06, `std run` with tier 0 and
mapping history, X1.1; design.md D33, D35) and the rules of steps 3, 5, 6 and 7 that the table
does not name (the X tests).

Every test runs `std run --binding ID` as a user does and reads `work.run`, `work.value_mapping`
and `work.decision_event` with its own SQL. The world is generated per test (`p1_s06_world`): 8
values with one trusted entity (`resolved`), 3 with two (`ambiguous`), 6 with none (`unresolved`)
and the blank value (`invalid`), so N = 18 distinct values in 36+ source rows.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from p1_s06_world import (
    ACTION_OF_STATE,
    MAPPING_ACTIONS,
    SHA256_HEX,
    World,
    out,
    state_count,
    world,
)
from support.containers import PgServer, WorkDb

N = 8 + 3 + 6 + 1  # distinct values of the default world: resolved, ambiguous, unresolved, blank
NON_FINAL_N = 3 + 6  # the ambiguous and the unresolved ones


def calls(run: dict[str, Any]) -> Any:
    return run["matcher_calls"].get("tier0")


def decision(m: dict[str, Any]) -> tuple[Any, ...]:
    """What a decision is (step 6): state, entity, method, candidates."""
    return (m["state"], m["entity_id"], m["method"], m["candidates"])


def make_resolvable(w: World, norm: str) -> int:
    """Add a trusted alias for `norm` to a new entity, as the alias handler does (the plan's
    T03); returns the entity ID."""
    entity = w.plant_entity([f"{w.prefix} entity of {norm[-2:]}"])
    w.plant_alias(norm, entity)
    return entity


# --------------------------------------------------------------------------- T01


def test_P1_S06_T01_first_run_evaluates_every_value_second_run_none(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        assert len(w.expected) == N  # the test's own construction

        run1 = w.run_ok()
        assert calls(run1) == N, run1  # N = the number of distinct values
        assert run1["tiers"] == [0], run1
        assert run1["finished_at"] is not None, run1
        assert w.distinct_values() == N  # the stream of P1-S02 saw N distinct values
        current = w.current()
        assert {norm: m["state"] for norm, m in current.items()} == w.expected
        for norm, entity in w.entity_of.items():  # resolved ones point at their one entity
            assert current[norm]["entity_id"] == entity, (norm, current[norm])

        mappings_before = [m["mapping_id"] for m in w.mappings()]
        events_before = w.event_count()
        assert len(mappings_before) == N

        run2 = w.run_ok()  # nothing changed
        assert calls(run2) == 0, run2
        assert run2["ref_fingerprint"] == run1["ref_fingerprint"]
        assert [m["mapping_id"] for m in w.mappings()] == mappings_before
        assert w.event_count() == events_before


# --------------------------------------------------------------------------- T02


def test_P1_S06_T02_seven_new_values_mean_seven_decide_calls(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        w.run_ok()
        old = {m["norm_value"]: m["mapping_id"] for m in w.mappings()}
        assert len(old) == N

        new = [f"{w.prefix} new{i}" for i in range(7)]
        for norm in new[:3]:  # three of them have an entity, four do not
            w.plant_entity([norm])
        w.add_source_values(new)

        run = w.run_ok()
        assert calls(run) == 7, run  # the 7 new values; the old non-final ones are not re-evaluated
        current = w.current()
        assert len(current) == N + 7
        assert all(current[n]["state"] == "resolved" for n in new[:3])
        assert all(current[n]["state"] == "unresolved" for n in new[3:])
        for norm, mapping_id in old.items():  # the old values keep their rows
            assert current[norm]["mapping_id"] == mapping_id, norm
        assert len(w.mappings()) == N + 7


# --------------------------------------------------------------------------- T03


def test_P1_S06_T03_a_new_alias_changes_the_fingerprint_and_only_non_final_values_run_again(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        run1 = w.run_ok()
        target = f"{w.prefix} u0"
        assert w.expected[target] == "unresolved"
        before = w.current()
        assert before[target]["state"] == "unresolved"
        assert w.non_final_now() == NON_FINAL_N  # 3 ambiguous + 6 unresolved; 8 resolved, 1 invalid

        entity = make_resolvable(w, target)
        run2 = w.run_ok()

        assert run2["ref_fingerprint"] != run1["ref_fingerprint"], "the alias event is not in it"
        # Resolved and invalid values are reused; the 9 non-final ones are evaluated again.
        assert calls(run2) == NON_FINAL_N, run2
        after = w.current()
        assert after[target]["state"] == "resolved", after[target]
        assert after[target]["entity_id"] == entity, after[target]
        assert after[target]["method"] == "tier0.alias", after[target]
        # Every other value has the decision it had: no new row for an unchanged decision.
        assert {n: m["mapping_id"] for n, m in after.items() if n != target} == {
            n: m["mapping_id"] for n, m in before.items() if n != target
        }
        assert len(w.mappings()) == N + 1
        closed = [m for m in w.mappings() if m["norm_value"] == target and m["valid_to"]]
        assert [m["mapping_id"] for m in closed] == [before[target]["mapping_id"]], closed


# --------------------------------------------------------------------------- T05


def test_P1_S06_T05_every_mapping_row_has_one_event_of_its_state(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        w.run_ok()
        events_before = w.event_count()
        make_resolvable(w, f"{w.prefix} u0")  # one value changes state in the second run
        w.run_ok()

        mappings = w.mappings()
        assert len(mappings) == N + 1
        events = {
            e["event_id"]: e["action"]
            for e in w.rows(
                "SELECT event_id, action FROM work.decision_event WHERE event_id = ANY(%s)",
                [[m["event_id"] for m in mappings]],
            )
        }
        assert len({m["event_id"] for m in mappings}) == N + 1  # one event per row, none shared
        for m in mappings:  # current and closed rows alike
            assert events.get(m["event_id"]) == ACTION_OF_STATE[m["state"]], m
        assert sum(1 for m in mappings if m["state"] == "resolved") == 8 + 1
        # The number of events the runs wrote equals the number of rows they wrote.
        written = w.scalar(
            "SELECT count(*) AS n FROM work.decision_event WHERE action = ANY(%s) "
            "AND event_id = ANY(%s)",
            [list(MAPPING_ACTIONS), [m["event_id"] for m in mappings]],
        )
        assert written == N + 1
        assert w.event_count() - events_before == 1 + 1  # the alias event of the test + one row


# --------------------------------------------------------------------------- T06


def test_P1_S06_T06_the_mapping_as_of_t1_is_the_first_decision(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    def as_of(w: World, t: Any) -> list[dict[str, Any]]:
        """D33: valid_from <= t AND (valid_to IS NULL OR valid_to > t)."""
        return [
            m
            for m in w.rows(
                "SELECT m.mapping_id, m.value_id, v.norm_value, m.state, m.entity_id, m.method, "
                "m.candidates, m.reason, m.event_id FROM work.value_mapping m "
                "JOIN work.observed_value v USING (value_id) WHERE v.binding_id = %s "
                "AND m.valid_from <= %s AND (m.valid_to IS NULL OR m.valid_to > %s) "
                "ORDER BY m.mapping_id",
                [w.binding_id, t, t],
            )
        ]

    keys = ("mapping_id", "value_id", "norm_value", "state", "entity_id", "method", "candidates")

    def view(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        return [tuple(m[k] for k in keys) for m in rows]

    with world(refdb, src_pg, work_db, tmp_path) as w:
        w.run_ok()
        first = list(w.current().values())
        t1 = w.clock()
        target = f"{w.prefix} u0"

        entity = make_resolvable(w, target)
        w.run_ok()
        t2 = w.clock()

        at_t1 = as_of(w, t1)
        assert view(at_t1) == view(sorted(first, key=lambda m: m["mapping_id"]))
        assert {m["norm_value"]: m["state"] for m in at_t1}[target] == "unresolved"
        assert all(m["entity_id"] is None for m in at_t1 if m["norm_value"] == target)

        at_t2 = as_of(w, t2)
        assert len(at_t2) == N  # one row per value at any time: no gap, no overlap
        by_value = {m["norm_value"]: m for m in at_t2}
        assert (by_value[target]["state"], by_value[target]["entity_id"]) == ("resolved", entity)
        assert view(at_t2) == view(sorted(w.current().values(), key=lambda m: m["mapping_id"]))


# --------------------------------------------------------------------------- X: step 5-7 rules


def test_P1_S06_X01_counts_per_state_go_to_run_counts(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        run = w.run_ok()
        want = {"resolved": 8, "ambiguous": 3, "unresolved": 6, "invalid": 1, "needs_review": 0}
        got = {state: state_count(run["counts"], state) for state in want}
        # A state with no value may be left out of the counts; a state with values may not.
        assert {s: (n or 0) for s, n in got.items()} == want, run["counts"]
        assert all(got[s] is not None for s, n in want.items() if n), run["counts"]


def test_P1_S06_X02_the_fingerprint_follows_the_aliases_and_the_policy_version(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        run1 = w.run_ok()
        fingerprint = run1["ref_fingerprint"]
        assert SHA256_HEX.fullmatch(fingerprint), fingerprint  # step 3: a sha256
        assert {m["ref_fingerprint"] for m in w.mappings()} == {fingerprint}  # rows carry it

        # A new policy version of the binding's type changes it (step 3): the non-final values
        # run again, the resolved and the invalid one are reused (step 5). Same decisions, no row.
        w.new_policy_version()
        run2 = w.run_ok()
        assert run2["ref_fingerprint"] != fingerprint, "the policy version is not in it"
        assert calls(run2) == NON_FINAL_N, run2
        assert len(w.mappings()) == N

        # An alias event changes it again; the value that becomes resolvable gets a row with it.
        target = f"{w.prefix} u1"
        make_resolvable(w, target)
        run3 = w.run_ok()
        assert run3["ref_fingerprint"] not in (fingerprint, run2["ref_fingerprint"])
        assert w.current()[target]["ref_fingerprint"] == run3["ref_fingerprint"]
        assert calls(run3) == NON_FINAL_N, run3


def test_P1_S06_X03_before_phase_2_only_tier_0_can_be_asked_for(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        for tier in ("1", "2", "3"):
            r = w.std_run("--tiers", tier)
            assert r.returncode != 0, out(r)
            assert f"tier {tier} arrives in Phase 2" in out(r), out(r)
        assert w.rows("SELECT run_id FROM work.run WHERE status = 'done'") == []
        assert w.mappings() == []  # nothing was evaluated

        run = w.run_ok("--tiers", "0")  # the explicit form of the default
        assert run["tiers"] == [0] and calls(run) == N, run
