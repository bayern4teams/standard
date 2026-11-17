"""P3-S05 contract tests X01 to X06 (40-phase-3.md P3-S05, merges): the rules of the plan that the
contract table does not list. Each test names the rule it checks.

- X01: the command is owner-only (02 §4): no terminal exits 3, a declined confirmation changes
  nothing, the typed confirmation merges.
- X02: one `entity.merge` event, the actor, applied through the outbox, `B.version += 1`.
- X03: A's `entity_external_map` rows are closed and re-opened on B with `via = 'merge'`.
- X04: A's names stay on A; the public view shows them under B.
- X05: "A and B must have the same entity_type and both be active": any other status is refused.
- X06: "B must not redirect anywhere" and the cycle check `resolve(B) != A`.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import out
from contract.p2_s10.p2_s10_world import OWNER_ONLY, owner_run
from contract.p3_s04.p3_s04_world import events_apply, rows
from p3_s05_world import (
    OWNER,
    REASON,
    entity_row,
    event_text,
    merge_args,
    merge_events,
    merge_ok,
    merge_world,
    redirect_of,
    refuse,
    snapshot,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb


def test_P3_S05_X01_the_command_is_owner_only_and_merges_only_after_the_typed_confirmation(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        before = snapshot(w)
        plain = run_std(merge_args(a, b), w.env)
        assert plain.returncode == 3, f"without a terminal the exit is {plain.returncode}"
        assert OWNER_ONLY in out(plain), out(plain)
        events_apply(w.env)
        assert snapshot(w) == before, "a merge without a terminal changed state"

        code, printed = owner_run(w.env, merge_args(a, b), answer=lambda _typed: "no")
        assert code != 0, f"a declined confirmation exited 0:\n{printed[-1500:]}"
        events_apply(w.env)
        assert snapshot(w) == before, "a declined confirmation changed state"

        merge_ok(w, a, b)
        assert entity_row(w, a)[0] == "merged"


def test_P3_S05_X02_one_entity_merge_event_by_the_owner_applied_through_the_outbox(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        version_b = entity_row(w, b)[1]
        merge_ok(w, a, b)

        events = merge_events(w)
        assert len(events) == 1, f"{len(events)} entity.merge events, expected exactly 1"
        event = events[0]
        assert (event["actor"], event["actor_type"]) == (OWNER, "human"), event
        assert REASON in event_text(event), f"the reason {REASON!r} is not in the event: {event}"
        applied = rows(
            w.ref_url, "SELECT 1 FROM ref.applied_event WHERE event_id = %s", (event["event_id"],)
        )
        assert applied, f"event {event['event_id']} is not in ref.applied_event (not via outbox)"
        redirect = redirect_of(w, a)
        assert [r[2] for r in redirect] == [event["event_id"]], (
            f"the redirect of A has event {redirect}, the merge event is {event['event_id']}"
        )
        assert entity_row(w, b)[1] == version_b + 1, (
            f"B.version is {entity_row(w, b)[1]}, expected {version_b + 1}"
        )


def test_P3_S05_X03_the_external_map_rows_of_a_are_closed_and_reopened_on_b_via_merge(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    current = (
        "SELECT concept_id, match_type, via, event_id, valid_from FROM ref.entity_external_map "
        "WHERE entity_id = %s AND valid_to IS NULL ORDER BY concept_id"
    )
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        a_rows, b_rows = rows(w.ref_url, current, (a,)), rows(w.ref_url, current, (b,))
        assert a_rows and b_rows, "the seed made no entity_external_map row for A or B"
        merge_ok(w, a, b)
        (event,) = merge_events(w)

        assert not rows(w.ref_url, current, (a,)), "A still has a current external-map row"
        closed = rows(
            w.ref_url,
            "SELECT concept_id, match_type, via, event_id, valid_from FROM "
            "ref.entity_external_map WHERE entity_id = %s AND valid_to IS NOT NULL "
            "ORDER BY concept_id",
            (a,),
        )
        assert closed == a_rows, f"A's rows were not closed as they were: {closed} vs {a_rows}"

        now_b = rows(w.ref_url, current, (b,))
        assert [r for r in now_b if r in b_rows] == b_rows, "B's own rows changed"
        moved = [r for r in now_b if r not in b_rows]
        assert sorted(r[0] for r in moved) == sorted(r[0] for r in a_rows), (
            f"concepts re-opened on B: {[r[0] for r in moved]}, expected {[r[0] for r in a_rows]}"
        )
        assert {(r[2], r[3]) for r in moved} == {("merge", event["event_id"])}, (
            f"re-opened rows have (via, event_id) {[(r[2], r[3]) for r in moved]}, expected "
            f"('merge', {event['event_id']})"
        )


def test_P3_S05_X04_the_names_of_a_stay_on_a_and_the_public_view_shows_them_under_b(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    public_names = (
        "SELECT name FROM ref.entity_name WHERE entity_id = %s AND valid_to IS NULL "
        "AND scope_binding_id IS NULL"
    )
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        before = snapshot(w)["names"]
        expected = Counter(
            [r[0] for r in rows(w.ref_url, public_names, (a,))]
            + [r[0] for r in rows(w.ref_url, public_names, (b,))]
        )
        assert rows(w.ref_url, public_names, (a,)), "A has no public name"
        merge_ok(w, a, b)

        assert snapshot(w)["names"] == before, "a merge moved, closed or added a name row"
        shown = Counter(
            r[0]
            for r in rows(
                w.ref_url, "SELECT name FROM public_api.entity_name WHERE entity_id = %s", (b,)
            )
        )
        assert shown == expected, f"public names of B: {shown}, expected {expected}"
        under_a = rows(
            w.ref_url, "SELECT count(*) FROM public_api.entity_name WHERE entity_id = %s", (a,)
        )
        assert under_a == [(0,)], f"public_api.entity_name still shows {under_a} names under A"


@pytest.mark.parametrize("status", ["deprecated", "split"])
def test_P3_S05_X05_both_entities_must_be_active_and_a_merged_entity_cannot_merge_again(
    status: str, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b, y, c = w.e["A"], w.e["B"], w.e["Y"], w.e["C"]
        merge_ok(w, a, b)  # the control: the command works
        refuse(w, a, c, "A is merged already")
        with psycopg.connect(w.ref_url, autocommit=True) as conn:
            conn.execute("UPDATE ref.entity SET status = %s WHERE entity_id = %s", (status, y))
        refuse(w, y, c, f"from an entity with status {status}")
        refuse(w, c, y, f"into an entity with status {status}")
        assert len(merge_events(w)) == 1


def test_P3_S05_X06_b_must_not_redirect_anywhere_and_the_cycle_check(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b, x, y, c = (w.e[k] for k in ("A", "B", "X", "Y", "C"))
        merge_ok(w, a, b)  # the control: the command works
        # Planted states (the test's own SQL) that the plan's checks must catch even though the
        # entities are still `active`: X redirects to Y, so a merge of Y into X would close a
        # cycle (`resolve(B) = A`); C redirects to B, so C is no merge target (`B has a redirect`).
        with psycopg.connect(w.ref_url, autocommit=True) as conn:
            conn.execute(
                "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) "
                "VALUES (%s, %s, 0), (%s, %s, 0)",
                (x, y, c, b),
            )
        refuse(w, y, x, "cycle: resolve(B) = A")
        refuse(w, y, c, "B redirects to another entity")
        assert len(merge_events(w)) == 1
