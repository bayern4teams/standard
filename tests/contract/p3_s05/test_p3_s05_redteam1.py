"""P3-S05 red team round 1 (evidence/P3-S05/REDTEAM.md, F1 and F2): a merge whose apply fails or
is killed after the work commit.

The failure is a trigger the test creates in its own `stdref` database (it blocks the update that
marks A `merged`), the same stand-in for a kill between the work commit and the apply that the
red team used. Nothing in `src/` is reached through a seam. The properties asserted come from the
plan (40-phase-3.md P3-S05): the cycle rule holds, one event is applied through the outbox, and
the mapping rows reference that event (the work side and the ref side agree).

- F1: while an earlier `entity.merge` is unapplied, a merge B -> A is refused at check time and
  records no event; the outbox is not wedged (after the cause is fixed, `events apply` and a
  later valid merge work).
- F2: a failed apply must not leave mappings on B while A is still active without a redirect.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from contract.p2_s10.p2_s10_world import owner_run
from contract.p3_s04.p3_s04_world import events_apply, rows
from p3_s05_world import (
    AFFECTED_A,
    MWorld,
    entity_row,
    history,
    merge_args,
    merge_events,
    merge_ok,
    merge_world,
    redirect_of,
)
from support.containers import PgServer, WorkDb

BLOCK_FUNCTION = (
    "CREATE FUNCTION ref.p3s05_block_merged() RETURNS trigger LANGUAGE plpgsql AS "
    "$$ BEGIN RAISE EXCEPTION 'p3s05 planted failure'; END $$"
)


def block_trigger(entity_id: int) -> str:
    return (
        "CREATE TRIGGER p3s05_block BEFORE UPDATE ON ref.entity FOR EACH ROW "
        f"WHEN (NEW.status = 'merged' AND NEW.entity_id = {int(entity_id)}) "
        "EXECUTE FUNCTION ref.p3s05_block_merged()"
    )


@contextmanager
def apply_blocked(w: MWorld, entity_id: int) -> Iterator[None]:
    """Applying a merge of `entity_id` fails in `stdref` until the block is removed."""
    with psycopg.connect(w.ref_url, autocommit=True) as conn:
        conn.execute(BLOCK_FUNCTION)  # type: ignore[arg-type]
        conn.execute(block_trigger(entity_id))  # type: ignore[arg-type]
    try:
        yield
    finally:
        lift(w)


def lift(w: MWorld) -> None:
    with psycopg.connect(w.ref_url, autocommit=True) as conn:
        conn.execute("DROP TRIGGER IF EXISTS p3s05_block ON ref.entity")
        conn.execute("DROP FUNCTION IF EXISTS ref.p3s05_block_merged()")


def unapplied(w: MWorld) -> list[tuple[int, int]]:
    """(event_id, attempts) of every outbox row not applied yet."""
    return [
        (int(r[0]), int(r[1]))
        for r in rows(
            w.work_url,
            "SELECT event_id, attempts FROM work.outbox_state WHERE applied_at IS NULL "
            "ORDER BY event_id",
        )
    ]


def merge_that_fails(w: MWorld, a: int, b: int) -> None:
    """`std entity merge a b` under a terminal, with the apply blocked: it must exit non-zero, and
    its event must be left unapplied (so the test really stands in for a failed or killed apply)."""
    code, printed = owner_run(w.env, merge_args(a, b))
    assert code != 0, f"the merge {a} -> {b} with a blocked apply exited 0:\n{printed[-1500:]}"
    assert [e["subject_id"] for e in merge_events(w)] == [str(a)], (
        f"entity.merge events after the failed merge: {merge_events(w)}"
    )
    assert [o[0] for o in unapplied(w)] == [merge_events(w)[0]["event_id"]], (
        f"the merge event is not the one unapplied outbox row: {unapplied(w)}"
    )
    assert entity_row(w, a)[0] == "active" and not redirect_of(w, a), "the apply was not blocked"


def current_entities(w: MWorld) -> dict[str, list[int | None]]:
    """The entity of every current mapping of the values mapped to A before the merge."""
    return {
        label: [h["entity_id"] for h in history(w, label) if h["valid_to"] is None]
        for label in AFFECTED_A
    }


def test_P3_S05_RT1_F1_a_merge_b_into_a_is_refused_while_a_into_b_is_unapplied(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b, y, c = w.e["A"], w.e["B"], w.e["Y"], w.e["C"]
        with apply_blocked(w, a):
            merge_that_fails(w, a, b)
            first = merge_events(w)
            outbox_before = unapplied(w)

            # The reverse merge would close a cycle once the first one is applied: refused now.
            code, printed = owner_run(w.env, merge_args(b, a))
            assert code != 0, f"the merge {b} -> {a} exited 0 over an unapplied {a} -> {b}"
            assert "Traceback" not in printed and "Fix" in printed, (
                f"the refusal does not say clearly how to fix it:\n{printed[-1500:]}"
            )
            assert merge_events(w) == first, (
                f"a new entity.merge event was recorded for {b} -> {a}: {merge_events(w)}"
            )
            assert unapplied(w) == outbox_before, (
                f"the outbox changed by the refused merge: {unapplied(w)} vs {outbox_before}"
            )

        # The cause is fixed: the outbox is not wedged.
        events_apply(w.env)
        assert unapplied(w) == [], f"unapplied outbox rows after the fix: {unapplied(w)}"
        assert [(r[0], r[1]) for r in redirect_of(w, a)] == [(a, b)]
        assert entity_row(w, a)[0] == "merged" and entity_row(w, b)[0] == "active"
        assert not redirect_of(w, b), f"B redirects: {redirect_of(w, b)}"
        stale = current_entities(w)
        assert all(ids == [b] for ids in stale.values()), (
            f"current mappings of the values of A (expected on B {b}): {stale}"
        )
        merge_ok(w, y, c)  # a later valid merge still works
        assert [(r[0], r[1]) for r in redirect_of(w, y)] == [(y, c)]


def test_P3_S05_RT1_F2_a_failed_apply_leaves_no_mappings_on_b_while_a_is_active(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        before = current_entities(w)
        assert all(ids == [a] for ids in before.values()), f"planted mappings: {before}"

        def agree(stage: str) -> None:
            """Work side and ref side agree: mappings are on B exactly when A redirects to B."""
            merged = bool(redirect_of(w, a))
            expected = [b] if merged else [a]
            now = current_entities(w)
            assert all(ids == expected for ids in now.values()), (
                f"{stage}: A is {entity_row(w, a)[0]!r} with redirects {redirect_of(w, a)}, the "
                f"current mappings of its values point to {now}, expected {expected}"
            )

        with apply_blocked(w, a):
            code, printed = owner_run(w.env, merge_args(a, b))
            assert code != 0, f"the merge with a blocked apply exited 0:\n{printed[-1500:]}"
            assert entity_row(w, a)[0] == "active" and not redirect_of(w, a), (
                "the apply was not blocked"
            )
            agree("after the failed apply")

        events_apply(w.env)
        agree("after the cause is fixed and the events are applied")
