"""P3-S06 red team round 1 (evidence/P3-S06/REDTEAM.md, F1 to F5): input that must be refused before
an event is recorded, an apply that fails after it, and the review of the values of a split entity.

Failure injection is a trigger the test creates in its own `stdref` database (as the P3-S05 red team
tests do): it makes one apply fail, the stand-in for a failed or killed apply, so an event stays
unapplied. Nothing in `src/` is reached through a seam. The properties come from the plan
(40-phase-3.md P3-S06) and from the rules a refusal must keep (no event recorded, the outbox not
wedged: after the cause is lifted `std events apply` and a later valid action work).

- F1: a concept typed twice in one prompt is refused at input time.
- F2: `entity merge` of or into A is refused while an unapplied `entity.split` names A.
- F3: `entity split A` is refused while an unapplied `entity.merge B -> A` is pending.
- F4: `std run` after a split does not decide the values of A again (plan conformance).
- F5: a value with tier-1 suggestions still gets a review record offering the new entities.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from contract.p1_s13.p1_s13_world import Rest
from contract.p2_s10.p2_s10_world import owner_run
from contract.p3_s04.p3_s04_world import add_argilla, events_apply, rows, source_with_values
from contract.p3_s05.p3_s05_world import (
    CODES,
    MWorld,
    T,
    entity_row,
    merge_args,
    merge_events,
    merge_ok,
    redirect_of,
)
from p3_s06_world import (
    DATASET,
    SEEDED_CONCEPT,
    TWO,
    Pick,
    candidate_ids,
    current,
    names_of,
    new_entities,
    script_of,
    split_args,
    split_dialogue,
    split_events,
    split_ok,
    split_world,
    with_names,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb
from test_p3_s06_split import candidate_label, candidate_lines, drop_dataset

BLOCK = (
    "CREATE FUNCTION ref.p3s06_block() RETURNS trigger LANGUAGE plpgsql AS "
    "$$ BEGIN RAISE EXCEPTION 'p3s06 planted failure'; END $$"
)


@contextmanager
def apply_blocked(w: MWorld, table: str) -> Iterator[None]:
    """Every insert into `ref.<table>` fails in `stdref` until the block is removed, so the apply
    of the event that writes it fails."""
    with psycopg.connect(w.ref_url, autocommit=True) as conn:
        conn.execute(BLOCK)  # type: ignore[arg-type]
        conn.execute(  # type: ignore[arg-type]
            f"CREATE TRIGGER p3s06_block BEFORE INSERT ON ref.{table} FOR EACH ROW "
            "EXECUTE FUNCTION ref.p3s06_block()"
        )
    try:
        yield
    finally:
        with psycopg.connect(w.ref_url, autocommit=True) as conn:
            conn.execute(f"DROP TRIGGER IF EXISTS p3s06_block ON ref.{table}")  # type: ignore[arg-type]
            conn.execute("DROP FUNCTION IF EXISTS ref.p3s06_block()")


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


def says_how_to_fix(printed: str) -> bool:
    return "Traceback" not in printed and "Fix" in printed


# --------------------------------------------------------------------------- F1


def test_P3_S06_RT1_F1_a_concept_typed_twice_in_one_prompt_is_refused_at_input_time(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with split_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        twice: list[Pick] = [([TWO[0][0][0]], [SEEDED_CONCEPT, SEEDED_CONCEPT]), TWO[1]]
        code, printed = split_dialogue(w.env, split_args(a, 2), script_of(twice))
        assert code != 0, f"a concept typed twice in one prompt exited 0:\n{printed[-1500:]}"
        assert split_events(w) == [], (
            f"an entity.split event was recorded for a concept typed twice: {split_events(w)}"
        )
        assert unapplied(w) == [], f"the outbox holds unapplied events: {unapplied(w)}"
        assert entity_row(w, a)[0] == "active" and not new_entities(w, a)
        assert says_how_to_fix(printed), (
            f"the refusal does not say how to fix it:\n{printed[-1500:]}"
        )

        # The outbox is not wedged: a later valid split works.
        split_ok(w, a, TWO)
        assert entity_row(w, a)[0] == "split" and len(new_entities(w, a)) == 2
        assert unapplied(w) == [], f"unapplied outbox rows after the valid split: {unapplied(w)}"


# --------------------------------------------------------------------------- F2


def test_P3_S06_RT1_F2_a_merge_of_or_into_a_is_refused_while_a_split_of_a_is_unapplied(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with split_world(refdb, work_db, tmp_path) as w:
        a, b, x, y, c = w.e["A"], w.e["B"], w.e["X"], w.e["Y"], w.e["C"]
        with apply_blocked(w, "entity_split"):
            code, printed = split_dialogue(w.env, split_args(a, 2), script_of(TWO))
            assert code != 0, f"the split with a blocked apply exited 0:\n{printed[-1500:]}"
            (event,) = split_events(w)
            assert [e for e, _ in unapplied(w)] == [event["event_id"]], unapplied(w)
            assert entity_row(w, a)[0] == "active", "the apply was not blocked"
            outbox_before = unapplied(w)

            # A will be split once the event is applied: a merge of A, or into A, would not hold.
            for frm, into in ((a, b), (x, a)):
                code, printed = owner_run(w.env, merge_args(frm, into))
                assert merge_events(w) == [], (
                    f"an entity.merge event was recorded for {frm} -> {into} over an unapplied "
                    f"split of {a}: {merge_events(w)}"
                )
                assert unapplied(w) == outbox_before, (
                    f"the outbox changed by the merge {frm} -> {into}: {unapplied(w)} vs "
                    f"{outbox_before}"
                )
                assert code != 0, f"the merge {frm} -> {into} exited 0:\n{printed[-1500:]}"
                assert says_how_to_fix(printed), (
                    f"the refusal does not say how to fix it:\n{printed[-1500:]}"
                )

        # The cause is fixed: the outbox is not wedged.
        events_apply(w.env)
        assert unapplied(w) == [], f"unapplied outbox rows after the fix: {unapplied(w)}"
        assert entity_row(w, a)[0] == "split" and len(new_entities(w, a)) == 2
        assert not redirect_of(w, a) and not redirect_of(w, x), "a merge was applied"
        merge_ok(w, y, c)  # a later valid merge still works
        assert [(r[0], r[1]) for r in redirect_of(w, y)] == [(y, c)]


# --------------------------------------------------------------------------- F3


def test_P3_S06_RT1_F3_a_split_of_a_is_refused_while_a_merge_into_a_is_unapplied(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with split_world(refdb, work_db, tmp_path) as w:
        a, b, y, c = w.e["A"], w.e["B"], w.e["Y"], w.e["C"]
        with apply_blocked(w, "entity_redirect"):
            code, printed = owner_run(w.env, merge_args(b, a))
            assert code != 0, (
                f"the merge {b} -> {a} with a blocked apply exited 0:\n{printed[-1500:]}"
            )
            (merge,) = merge_events(w)
            assert [e for e, _ in unapplied(w)] == [merge["event_id"]], unapplied(w)
            assert entity_row(w, b)[0] == "active", "the apply was not blocked"
            outbox_before = unapplied(w)

            # A survives an unapplied merge: splitting A now would leave B -> A with A split.
            code, printed = split_dialogue(w.env, split_args(a, 2), script_of(TWO))
            assert split_events(w) == [], (
                f"an entity.split event was recorded for {a} over an unapplied merge {b} -> {a}: "
                f"{split_events(w)}"
            )
            assert unapplied(w) == outbox_before, (
                f"the outbox changed by the split of {a}: {unapplied(w)} vs {outbox_before}"
            )
            assert code != 0, f"the split of {a} exited 0:\n{printed[-1500:]}"
            assert says_how_to_fix(printed), (
                f"the refusal does not say how to fix it:\n{printed[-1500:]}"
            )

        # The cause is fixed: the outbox is not wedged and the merge ends on an active survivor.
        events_apply(w.env)
        assert unapplied(w) == [], f"unapplied outbox rows after the fix: {unapplied(w)}"
        assert [(r[0], r[1]) for r in redirect_of(w, b)] == [(b, a)]
        assert entity_row(w, b)[0] == "merged" and entity_row(w, a)[0] == "active", (
            f"B is {entity_row(w, b)[0]!r}, A is {entity_row(w, a)[0]!r}: a redirect {b} -> {a} "
            "must lead to an active entity"
        )
        assert not new_entities(w, a)
        merge_ok(w, y, c)  # a later valid action still works
        assert [(r[0], r[1]) for r in redirect_of(w, y)] == [(y, c)]


# --------------------------------------------------------------------------- F4


def mapping_history(w: MWorld, value_id: int) -> list[tuple[object, ...]]:
    return rows(
        w.work_url,
        "SELECT mapping_id, state, entity_id, method, reason, event_id, valid_to "
        "FROM work.value_mapping WHERE value_id = %s ORDER BY mapping_id",
        (value_id,),
    )


def test_P3_S06_RT1_F4_std_run_after_a_split_does_not_assign_the_values_of_a_to_a_new_entity(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, tmp_path: Path
) -> None:
    """Plan (40-phase-3.md P3-S06): "No value is reassigned automatically. Every current mapping to
    A becomes `needs_review` (method `propagation`, reason `entity_split`, with the split event) ...
    Never a guess". T01 adds: "0 mappings point to A1 or A2 before review". A value that `std run`
    maps to A by tier 0 and whose text is a name moved to a new entity is therefore still
    `needs_review`, assigned to no entity, and its mapping row is not decided again."""
    with split_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        title = T[CODES["A"]]  # a name A has from the seed
        assert title in names_of(w, a), f"A has no name {title!r}: {names_of(w, a)}"
        with source_with_values(w, refdb, src_pg, tmp_path, [title]) as binding_id:  # type: ignore[arg-type]
            first = run_std(["run", "--binding", str(binding_id)], w.env)
            assert first.returncode == 0, f"`std run` before the split exited {first.returncode}"
            (value,) = rows(
                w.work_url,
                "SELECT value_id FROM work.observed_value WHERE binding_id = %s",
                (binding_id,),
            )
            value_id = int(value[0])
            before = mapping_history(w, value_id)
            assert [(r[1], r[2]) for r in before if r[6] is None] == [("resolved", a)], before

            moved: list[Pick] = [
                ([title], [SEEDED_CONCEPT]),
                TWO[1],
            ]  # the value's text goes to a new entity
            split_ok(w, a, moved)
            (event,) = split_events(w)
            after_split = mapping_history(w, value_id)
            (current,) = [r for r in after_split if r[6] is None]
            assert (current[1], current[3], current[4], current[5]) == (
                "needs_review", "propagation", "entity_split", event["event_id"],
            ), f"the mapping after the split: {current}"  # fmt: skip

            again = run_std(["run", "--binding", str(binding_id)], w.env)
            assert again.returncode == 0, f"`std run` after the split exited {again.returncode}"
            new = new_entities(w, a)
            pointing = rows(
                w.work_url,
                "SELECT count(*) FROM work.value_mapping WHERE entity_id = ANY(%s)",
                (new,),
            )
            assert pointing == [(0,)], (
                f"{pointing} mappings point to the new entities {new} after `std run`: "
                f"{mapping_history(w, value_id)}"
            )
            assert mapping_history(w, value_id) == after_split, (
                f"`std run` decided the value again after the split: {mapping_history(w, value_id)}"
            )


# --------------------------------------------------------------------------- F5


@pytest.mark.review
def test_P3_S06_RT1_F5_a_value_with_tier_one_suggestions_is_pushed_with_the_new_entities(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    rest = Rest(request.getfixturevalue("argilla"))
    rest.wait_ready()
    drop_dataset(rest)
    try:
        with split_world(refdb, work_db, tmp_path) as w:
            add_argilla(w.env, request.getfixturevalue("argilla"))
            a = w.e["A"]
            with psycopg.connect(
                w.work_url, autocommit=True
            ) as conn:  # the test's own tier-1 output
                (fp,) = conn.execute(
                    "SELECT ref_fingerprint FROM work.value_mapping "
                    "WHERE value_id = %s AND valid_to IS NULL",
                    (w.v["a1"],),
                ).fetchone() or (None,)
                assert fp is not None, "a1 has no current mapping"
                made = [
                    conn.execute(
                        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
                        "subject_id) VALUES ('p3s06-rt', 'system', %s, %s, %s) RETURNING event_id",
                        (action, kind, subject),
                    ).fetchone()
                    for action, kind, subject in (
                        ("model.register", "model", "p3s06-rt-rerank"),
                        ("suggestion.record", "value", str(w.v["a1"])),
                    )
                ]
                assert all(m is not None for m in made)
                conn.execute(
                    "INSERT INTO work.model (model_key, role, family, served_name, licence, "
                    "event_id) VALUES ('p3s06-rt-rerank', 'reranker', 'p3s06-rt', 'p3s06-rt', "
                    "'MIT', %s)",
                    (made[0][0],),  # type: ignore[index]
                )
                conn.execute(
                    "INSERT INTO work.suggestion (value_id, tier, model_key, entity_id, "
                    "probability, rank, ref_fingerprint, event_id) VALUES (%s, 1, "
                    "'p3s06-rt-rerank', %s, 0.9, 1, %s, %s)",
                    (w.v["a1"], a, fp, made[1][0]),  # type: ignore[index]
                )

            split_ok(w, a, TWO)
            a1, a2 = new_entities(w, a)
            first = with_names(w, [a1, a2], TWO[0][0])
            second = with_names(w, [a1, a2], TWO[1][0])
            (row,) = current(w, "a1")
            assert sorted(candidate_ids(row)) == sorted([first, second]), row

            pushed = run_std(["review", "push", "--type", "field_of_study"], w.env)
            assert pushed.returncode == 0, (
                f"`std review push` exited {pushed.returncode}:\n{(pushed.stdout or '')[-1500:]}"
                f"{(pushed.stderr or '')[-1500:]}"
            )
            records = {
                int(r["metadata"]["value_id"]): r
                for r in rest.records(rest.must_dataset(DATASET)["id"])
            }
            record = records.get(w.v["a1"])
            assert record is not None, f"no record of a1 in {DATASET}: {sorted(records)}"
            # The record offers exactly the two new entities (not A, which is split).
            assert len(candidate_lines(record)) == 2, (
                f"a1 has a tier-1 suggestion of A: candidate lines {candidate_lines(record)}, "
                f"expected the two new entities {first} and {second}"
            )
            assert candidate_label(record, TWO[0][0]) != candidate_label(record, TWO[1][0])
    finally:
        drop_dataset(rest)
