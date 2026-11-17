"""P3-S06 contract tests X01 to X03 (40-phase-3.md P3-S06, splits): the rules of the plan that the
contract table does not list. Each test names the rule it checks.

- X01: the command is owner-only (02 §4): no terminal exits 3, a declined confirmation changes
  nothing, the typed confirmation splits.
- X02: one `entity.split` event by the owner, applied through the outbox; the new entities are
  created by it and `entity_split(A -> each new)` carries its ID.
- X03: `--into-new N` creates N new entities with the names and concepts chosen from A's, and every
  mapping of A has exactly those N candidates.
"""

from __future__ import annotations

from pathlib import Path

from contract.p0_s07.p0_s07_refdata import out
from contract.p2_s10.p2_s10_world import OWNER_ONLY
from contract.p3_s04.p3_s04_world import events_apply, rows
from contract.p3_s05.p3_s05_world import AFFECTED_A, entity_row
from p3_s06_world import (
    ENTITY_TYPE,
    OWNER,
    REASON,
    THREE,
    TWO,
    candidate_ids,
    concepts_of,
    current,
    new_entities,
    script_of,
    snapshot,
    split_args,
    split_dialogue,
    split_events,
    split_ok,
    split_world,
    with_names,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb


def test_P3_S06_X01_the_command_is_owner_only_and_splits_only_after_the_typed_confirmation(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with split_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        before = snapshot(w)
        plain = run_std(split_args(a, 2), w.env)
        assert plain.returncode == 3, f"without a terminal the exit is {plain.returncode}"
        assert OWNER_ONLY in out(plain), out(plain)
        events_apply(w.env)
        assert snapshot(w) == before, "a split without a terminal changed state"

        code, printed = split_dialogue(
            w.env, split_args(a, 2), script_of(TWO), confirm=lambda _typed: "no"
        )
        assert code != 0, f"a declined confirmation exited 0:\n{printed[-1500:]}"
        events_apply(w.env)
        assert snapshot(w) == before, "a declined confirmation changed state"

        split_ok(w, a, TWO)
        assert entity_row(w, a)[0] == "split"


def test_P3_S06_X02_one_entity_split_event_by_the_owner_applied_through_the_outbox(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with split_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        top = rows(w.ref_url, "SELECT max(entity_id) FROM ref.entity")[0][0]
        split_ok(w, a, TWO)

        events = split_events(w)
        assert len(events) == 1, f"{len(events)} entity.split events, expected exactly 1"
        event = events[0]
        assert (event["actor"], event["actor_type"]) == (OWNER, "human"), event
        assert REASON in repr([event["reason"], event["evidence"], event["payload"]]), (
            f"the reason {REASON!r} is not in the event: {event}"
        )
        applied = rows(
            w.ref_url, "SELECT 1 FROM ref.applied_event WHERE event_id = %s", (event["event_id"],)
        )
        assert applied, f"event {event['event_id']} is not in ref.applied_event (not via outbox)"

        new = new_entities(w, a)
        assert len(new) == 2, f"entity_split rows of A: {new}"
        links = rows(
            w.ref_url,
            "SELECT event_id FROM ref.entity_split WHERE old_entity_id = %s",
            (a,),
        )
        assert {r[0] for r in links} == {event["event_id"]}, f"entity_split events: {links}"
        created = rows(
            w.ref_url,
            "SELECT entity_id, entity_type, created_event_id FROM ref.entity "
            "WHERE entity_id = ANY(%s) ORDER BY entity_id",
            (new,),
        )
        assert created == [(e, ENTITY_TYPE, event["event_id"]) for e in new], (
            f"the new entities: {created}, expected type {ENTITY_TYPE} and event "
            f"{event['event_id']}"
        )
        assert min(new) > top, f"the new entities {new} reuse an ID: the highest before was {top}"
        assert entity_row(w, a)[0] == "split"


def test_P3_S06_X03_into_new_creates_n_entities_with_the_chosen_names_and_concepts(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with split_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        split_ok(w, a, THREE)

        new = new_entities(w, a)
        assert len(new) == 3, f"--into-new 3 made {len(new)} entity_split rows: {new}"
        for names, concepts in THREE:
            entity = with_names(w, new, names)  # the names chosen for it, no others
            assert concepts_of(w, entity) == set(concepts), (
                f"entity {entity}: concepts {concepts_of(w, entity)}, chosen {concepts}"
            )
        assert a not in new
        for label in AFFECTED_A:
            (row,) = current(w, label)
            assert row["state"] == "needs_review", f"value {label}: {row}"
            assert sorted(candidate_ids(row)) == sorted(new), (
                f"value {label}: candidates {row['candidates']}, expected exactly {new}"
            )
