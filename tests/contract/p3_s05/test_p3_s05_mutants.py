"""Kill tests for the P3-S05 mutation gate (03-test-strategy.md §6, RT-OWN-26).

The owner marked T01 + T03 M (decision #297 of 2026-12-08: "MUT-M: approved as recommended —
mark M tests for P3-S05/P3-S07/P2-S06, widen P0-S07 selection"; scope per #299: "T01 + T03 —
merge core + mappings/PIT-closure"). `std entity merge` and `std entity merge --accepted` are
owner-terminal commands whose typed confirmation the world helpers drive through the pty
subprocess `p2_s10_world.owner_run` — invisible to mutmut's coverage (#143: only
`tests/support/cli.py::run_std` runs the CLI in-process). So the T01/T03 nodes themselves never
reach `entities/merge.py`, and the gate's reachability rule (RT-OWN-26) needs family nodes that
do: the `test_P3_S05_T01_mut_*` / `test_P3_S05_T03_mut_*` tests below drive the same plan
behaviour in-process, with the pseudo-terminal of `require_owner` (02 §4) supplied the way
`p1_s04/test_p1_s04_mutants.py` supplies it. The `T9x` tests kill the rest of `merge.py`: the
rule checks, the accepted-suggestion executor, the external-map move. Everything runs on
`merge_world`'s small seeded CIP release — generated small inputs, no full reference load (03 §6).
"""

from __future__ import annotations

import contextlib
import os
import select
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import pytest
from contract.p1_s04.p1_s04_world import TYPE_EXACTLY
from contract.p3_s04.p3_s04_world import rows
from p3_s05_world import (
    AFFECTED_A,
    REASON,
    MWorld,
    entity_row,
    history,
    merge_world,
    plant_entity_of_type,
    redirect_of,
)
from support.containers import PgServer, WorkDb

from standard import events
from standard.config import Settings
from standard.entities.merge import MergeError, check, check_pending, merge_accepted
from standard.entities.merge import merge as merge_in_proc
from standard.refdata import stage
from standard.vocab import OwnerOnlyError

# --------------------------------------------------------------------------helpers


def settings_of(w: MWorld) -> Settings:
    """Settings from the world's own `.env` (what `std` itself loads), with the app work URL."""
    values: dict[str, str] = {}
    for line in w.env.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, _, val = line.partition("=")
            values[key.strip()] = val
    return Settings(
        _env_file=None,
        std_admin_url=values["STD_ADMIN_URL"],
        std_ref_url=values["STD_REF_URL"],
        std_work_url=w.work_db.app_url(),
    )


@dataclass
class Outcome:
    ok: bool  # the function returned
    name: str  # the exception class when it did not
    text: str  # the return value, or the exception message
    printed: str  # everything the function printed on its terminal


def owner_call(
    fn: Callable[[], Any], expected: str | None = None, *, answer: str | None = None
) -> Outcome:
    """Run `fn` in this process with a pseudo-terminal as `sys.stdin` and `sys.stdout`, as
    `require_owner` (02 §4: a terminal is part of the gate) needs: the code under test runs in
    the test process, so mutmut's stats see which test reaches it (#143). A thread plays the
    owner: it types `answer` (default: `expected`) once `fn` has printed
    `type exactly: <expected>`; any other printed confirmation, or one when `expected` is None,
    is answered with end of file (the pattern of `p1_s04/test_p1_s04_mutants.owner_call`)."""
    master, slave = os.openpty()
    seen = bytearray()
    stop = threading.Event()

    def owner() -> None:
        typed = False
        while not stop.is_set():
            if not select.select([master], [], [], 0.05)[0]:
                continue
            try:
                chunk = os.read(master, 65536)
            except OSError:
                return
            seen.extend(chunk)
            if typed:
                continue
            shown = TYPE_EXACTLY.findall(seen.decode("utf-8", "replace"))
            if expected is not None and expected in shown:
                os.write(master, ((answer if answer is not None else expected) + "\n").encode())
                typed = True
            elif shown:
                os.write(master, b"\x04")  # end of file: the owner types nothing
                typed = True

    thread = threading.Thread(target=owner, daemon=True)
    old_stdin = sys.stdin
    tty_in = open(slave, closefd=False)  # noqa: SIM115
    tty_out = open(slave, "w", closefd=False)  # noqa: SIM115
    thread.start()
    try:
        sys.stdin = tty_in
        try:
            with contextlib.redirect_stdout(tty_out):
                result = Outcome(True, "", fn(), "")
        except Exception as exc:  # noqa: BLE001 - the caller asserts on the error
            result = Outcome(False, type(exc).__name__, str(exc), "")
        tty_out.flush()
    finally:
        sys.stdin = old_stdin
        stop.set()
        thread.join(30)
        tty_in.close()
        tty_out.close()
        os.close(master)
        os.close(slave)
    result.printed = seen.decode("utf-8", "replace").replace("\r", "")
    return result


def merge_done(w: MWorld, s: Settings, a: int, b: int) -> tuple[str, str]:
    """The typed merge in-process; returns (everything printed, the returned text), asserting it
    succeeded. The caller pins the text and the state."""
    res = owner_call(
        lambda: merge_in_proc(s, a, b, REASON, "boss", "human"), f"merge entity {a} into {b}"
    )
    assert res.ok, f"the typed merge failed: {res.name}: {res.text}\n{res.printed}"
    return res.printed, res.text


def merge_event_of(w: MWorld, merged: int) -> int:
    """The `entity.merge` event recorded for merging `merged` (work side; the redirect row in
    stdref is written by the apply with the same event)."""
    found = rows(
        w.work_url,
        "SELECT event_id FROM work.decision_event WHERE action = 'entity.merge'"
        " AND (payload->>'from')::bigint = %s ORDER BY event_id",
        (merged,),
    )
    assert found, f"no entity.merge event recorded for entity {merged}"
    return int(found[0][0])


def moved_lines(w: MWorld, event: int) -> str:
    """The propagate lines the merge of `event` must print: one per binding whose mappings it
    changed; the world's binding has no write mode and no column action (P1-S04 never confirmed
    one), so each line is the stdwork-only message, in binding order."""
    bindings = sorted(
        int(r[0])
        for r in rows(
            w.work_url,
            "SELECT DISTINCT o.binding_id FROM work.value_mapping m "
            "JOIN work.observed_value o USING (value_id) WHERE m.event_id = %s",
            (event,),
        )
    )
    assert bindings, f"the merge event {event} changed no binding's mappings"
    return "\n".join(
        f"binding {bid}: nothing written (write mode not confirmed, column action not "
        f"confirmed): results in stdwork only"
        for bid in bindings
    )


# ------------------------------------------------------- the M tests, in-process (RT-OWN-26 reachab


def test_P3_S05_T01_mut_typed_merge_makes_redirect_status_version_and_the_summary_line(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """T01 in-process: prompt + typed confirmation, the one-line summary (event, moved count,
    propagate lines), the redirect, `A.status = 'merged'`, and the survivor's `version + 1`."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        before = entity_row(w, b)[1]
        printed, line = merge_done(w, settings_of(w), a, b)
        event = merge_event_of(w, a)
        subject = rows(
            w.work_url,
            "SELECT subject_kind, subject_id FROM work.decision_event WHERE event_id = %s",
            (event,),
        )[0]
        assert (str(subject[0]), str(subject[1])) == ("entity", str(a)), (
            f"the merge event {event} records subject {subject}, expected ('entity', '{a}')"
        )
        core = f"entity {a} merged into {b} (event {event}, {len(AFFECTED_A)} mappings moved)"
        want = f"{core}\n{moved_lines(w, event)}"
        assert line == want, f"the summary text: {line!r}, expected {want!r}"
        prompt = f"To merge entity {a} into {b}, type exactly: merge entity {a} into {b}"
        assert prompt in printed, f"the confirmation prompt was not printed: {printed!r}"
        assert [(r[0], r[1]) for r in redirect_of(w, a)] == [(a, b)], (
            f"redirects of A: {redirect_of(w, a)}"
        )
        assert entity_row(w, a)[0] == "merged", f"A has status {entity_row(w, a)[0]!r}"
        assert entity_row(w, b)[1] == before + 1, (
            f"B's version: {entity_row(w, b)[1]}, expected {before} + 1"
        )


def test_P3_S05_T01_mut_wrong_and_empty_confirmations_refuse_without_touching_anything(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """T01's confirmation rule (J11) in-process: a wrong answer and an empty one (EOF) both
    print the prompt, refuse with the exact message, and record and change nothing."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        s = settings_of(w)
        expected = f"merge entity {a} into {b}"
        refused = f"not merged: the confirmation was not {expected!r}. Fix: run it again"
        attempts = (
            owner_call(lambda: merge_in_proc(s, a, b, REASON, "boss", "human"), expected,
                       answer="merge accepted"),
            owner_call(lambda: merge_in_proc(s, a, b, REASON, "boss", "human"), expected,
                       answer="yes"),
            owner_call(lambda: merge_in_proc(s, a, b, REASON, "boss", "human"), None),  # EOF
        )  # fmt: skip
        for res in attempts:
            assert not res.ok and res.name == "MergeError", (
                f"the answer was accepted: {res.name}: {res.text!r}"
            )
            assert res.text == refused, f"refusal message {res.text!r}"
            assert f"To merge entity {a} into {b}, type exactly: {expected}\n> " in res.printed, (
                f"no prompt printed: {res.printed!r}"
            )
            left = rows(
                w.work_url,
                "SELECT count(*) FROM work.decision_event WHERE action = 'entity.merge'"
                " AND (payload->>'from')::bigint = %s",
                (a,),
            )[0][0]
            assert left == 0, f"the refusal still recorded {left} merge row(s)"
            assert not redirect_of(w, a), "a redirect exists after the refusal"
            assert entity_row(w, a)[0] == "active", "A is no longer active after the refusal"
        with pytest.raises(OwnerOnlyError):
            merge_in_proc(s, a, b, REASON, "boss", "agent")  # no terminal, wrong actor type


def test_P3_S05_T03_mut_mappings_move_to_b_with_the_merge_event_and_the_old_rows_are_closed(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """T03 in-process: after `merge()`, every current mapping of A is closed and a row of B with
    method `propagation` and the merge event is open; the summary counts exactly those rows."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        _, line = merge_done(w, settings_of(w), a, b)
        event = merge_event_of(w, a)
        for label in AFFECTED_A:
            steps = history(w, label)
            assert len(steps) == 2, f"the mapping history of {label!r}: {steps}"
            old, new = steps
            assert old["entity_id"] == a and old["valid_to"] is not None, (
                f"the old mapping row of {label!r} is not a closed row of A: {old}"
            )
            assert (new["entity_id"], new["method"], new["valid_to"]) == (b, "propagation", None), (
                f"the new mapping row of {label!r}: {new}, expected entity {b}, method "
                "'propagation', open"
            )
            assert new["event_id"] == event, (
                f"the new mapping row of {label!r}: event {new['event_id']}, expected {event}"
            )
        control = history(w, "a4")  # CONTROL: a needs_review mapping of another entity — untouched
        assert all(step["valid_to"] is None for step in control) and all(
            step["method"] != "propagation" for step in control
        ), f"a control mapping was touched by the merge: {control}"
        assert line.splitlines()[0] == (
            f"entity {a} merged into {b} (event {event}, {len(AFFECTED_A)} mappings moved)"
        ), f"the moved count in the summary line: {line.splitlines()[0]!r}"


# --------------------------------------------------------------------------the rest of merge.py


def test_P3_S05_T90_check_rules_and_the_pending_rule_refuse_with_their_exact_messages(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`check()` and `check_pending()` on the in-process path: every rule of the plan with its
    message, and a merge refused while an `entity.merge` event of the entity is not applied yet."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        s = settings_of(w)
        entity_type = str(
            rows(w.ref_url, "SELECT entity_type FROM ref.entity WHERE entity_id = %s", (a,))[0][0]
        )
        skill = plant_entity_of_type(w.ref_url, "skill")
        fresh = plant_entity_of_type(w.ref_url, entity_type)
        with psycopg.connect(w.ref_url, autocommit=True) as ref:
            with pytest.raises(MergeError) as raised:
                check(ref, a, a)
            assert str(raised.value) == (
                "cannot merge an entity into itself. Fix: pass two different entity IDs"
            ), f"the self-merge message: {str(raised.value)!r}"
            with pytest.raises(
                MergeError, match=r"entity 999999 does not exist\. Fix: check the ID in ref\.entity"
            ):
                check(ref, a, 999999)
            with pytest.raises(MergeError) as raised:
                check(ref, a, skill)
            assert str(raised.value) == (
                f"entity {a} is a {entity_type} and entity {skill} a skill. "
                "Fix: merge entities of the same type"
            ), f"the type message: {str(raised.value)!r}"
        printed, line = merge_done(w, s, a, b)
        assert line, printed
        event = merge_event_of(w, a)
        with psycopg.connect(w.ref_url, autocommit=True) as ref:
            with pytest.raises(MergeError) as raised:
                check(ref, a, fresh)
            assert str(raised.value).startswith(
                f"entity {a} is merged, not active. Fix: merge only active entities"
            ), f"the merged message: {str(raised.value)!r}"
            # an active entity that nevertheless carries a redirect row: the redirect rule
            other = plant_entity_of_type(w.ref_url, entity_type)
            ref.execute(
                "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id)"
                " VALUES (%s, %s, %s)",
                (other, a, event),
            )
            with pytest.raises(MergeError) as raised:
                check(ref, other, b)
            assert str(raised.value) == (
                f"entity {other} already redirects to another entity. "
                "Fix: merge into the entity it redirects to (`public_api.resolve`)"
            ), f"the redirect message: {str(raised.value)!r}"
        # the pending rule: an entity.merge event recorded for `fresh`, not applied yet
        # (`events.record`, so the outbox row exists: the rule reads `work.outbox_state`)
        with psycopg.connect(w.work_url) as work:
            pending_id = events.record(
                work, events.Actor("p3-s05", "human"), "entity.merge", "entity", str(fresh),
                reason="a not-applied merge", payload={"from": fresh, "into": b},
            )  # fmt: skip
            work.commit()
        message = (
            f"entity.merge event {pending_id} of entity {fresh} is not applied yet. Fix: run "
            "`std events apply`, then merge again (the rules are checked on the result)"
        )
        with psycopg.connect(w.work_url, autocommit=True) as work:
            with pytest.raises(MergeError) as raised:
                check_pending(work, fresh, b)
            assert str(raised.value) == message, f"the pending message: {str(raised.value)!r}"
        res = owner_call(lambda: merge_in_proc(s, fresh, b, REASON, "boss", "human"), None)
        assert not res.ok and res.name == "MergeError" and res.text == message, (
            f"the merge with a pending event: {res.name}: {res.text!r}, "
            "expected the pending refusal"
        )
        assert not redirect_of(w, fresh), "the pending-blocked merge still made a redirect"


def test_P3_S05_T91_merge_accepted_performs_in_the_reviewers_direction_and_notes_the_rest(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`merge_accepted()` in-process: empty list; the one confirmation for the whole list (a wrong
    answer performs nothing); a performed item keeps its `accepted` status and is skipped with a
    note on the next run; a suggestion accepted `into` its lower ID merges the other entity
    (decision 12); an `into` outside the pair is only noted."""
    from contract.p3_s05.p3_s05_suggest import (
        SUGGEST_REASON,
        accept,
        plant_suggestion,
        suggestion_row,
    )

    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        s = settings_of(w)
        entity_type = str(
            rows(w.ref_url, "SELECT entity_type FROM ref.entity WHERE entity_id = %s", (a,))[0][0]
        )

        res = owner_call(lambda: merge_accepted(s, "boss", "human"))
        assert res.ok and res.text == "nothing to perform", (
            f"the empty list: {res.name}: {res.text!r}, expected 'nothing to perform'"
        )
        with pytest.raises(OwnerOnlyError):
            merge_accepted(s, "boss", "agent")

        sid1 = plant_suggestion(w, a, b, {"planted": "p3-s05 mutants case 1"})
        accept(w, sid1, into=b)
        res = owner_call(
            lambda: merge_accepted(s, "boss", "human"), "merge accepted",
            answer="merge entity 1 into 2",
        )  # fmt: skip
        assert not res.ok and res.name == "MergeError", (
            f"the wrong answer was accepted: {res.name}: {res.text!r}"
        )
        assert res.text == (
            "not merged: the confirmation was not 'merge accepted'. Fix: run it again"
        ), f"the refusal message: {res.text!r}"
        assert f"To merge {a} into {b}, type exactly: merge accepted\n> " in res.printed, (
            f"the list prompt: {res.printed!r}"
        )
        assert not redirect_of(w, a), "the refused list performed a merge"

        # a second suggestion, accepted into its LOWER id: the survivor is the target (decision 12)
        e1 = plant_entity_of_type(w.ref_url, entity_type)
        e2 = plant_entity_of_type(w.ref_url, entity_type)
        sid2 = plant_suggestion(w, e1, e2, {"planted": "p3-s05 mutants case 2"})
        accept(w, sid2, into=e1)
        res = owner_call(lambda: merge_accepted(s, "boss", "human"), "merge accepted")
        assert res.ok, f"the accepted list failed: {res.name}: {res.text}\n{res.printed}"
        line = res.text
        assert (
            f"To merge {a} into {b}, {e2} into {e1}, type exactly: merge accepted" in res.printed
        ), f"the two-item list prompt: {res.printed!r}"
        ev1, ev2 = merge_event_of(w, a), merge_event_of(w, e2)
        assert line.splitlines()[0] == (
            f"entity {a} merged into {b} (event {ev1}, {len(AFFECTED_A)} mappings moved)"
        ), f"the first performed item: {line.splitlines()[0]!r}"
        assert any(
            ln.startswith(f"entity {e2} merged into {e1} (event {ev2}, 0 mappings moved)")
            for ln in line.splitlines()
        ), f"the direction of the second item: {line!r}"
        assert not redirect_of(w, e1), f"entity {e1} (the survivor) must not redirect"
        assert redirect_of(w, e2), f"entity {e2} (merged) has no redirect"
        assert suggestion_row(w, sid1)[2] == "accepted", "a performed item lost its accepted status"

        # every merge's event reason names the suggestion it performs (decision 13)
        reasons = {
            int(r[0]): str(r[1])
            for r in rows(
                w.work_url,
                "SELECT (payload->>'from')::bigint, reason FROM work.decision_event WHERE action ="
                " 'entity.merge' AND subject_kind = 'entity'",
            )
        }
        assert reasons[a] == f"accepted merge suggestion {sid1} ({SUGGEST_REASON})", (
            f"the merge event reason of the performed suggestion: {reasons[a]!r}"
        )

        # the next run: both items are still accepted, both are skipped with notes; nothing merges
        res = owner_call(lambda: merge_accepted(s, "boss", "human"))
        assert res.ok, f"the skip run: {res.name}: {res.text}"
        assert res.text == (
            f"nothing to perform; suggestion {sid1}: entity {a} is already merged into {b}; "
            f"suggestion {sid2}: entity {e2} is already merged into {e1}"
        ), f"the skip notes: {res.text!r}"

        # an `into` outside the pair: only a note, never a merge
        e3 = plant_entity_of_type(w.ref_url, entity_type)
        e4 = plant_entity_of_type(w.ref_url, entity_type)
        sid3 = plant_suggestion(w, e3, e4, {"planted": "p3-s05 mutants case 3"})
        accept(w, sid3, into=a)  # `a` is neither e3 nor e4 (and already merged)
        res = owner_call(lambda: merge_accepted(s, "boss", "human"))
        assert res.ok, f"the note run: {res.name}: {res.text}"
        assert res.text.endswith(f"suggestion {sid3}: into {a} is neither entity {e3} nor {e4}"), (
            f"the out-of-pair note: {res.text!r}"
        )
        assert not redirect_of(w, e3) and not redirect_of(w, e4), (
            "the out-of-pair item merged anyway"
        )

        # a SECOND out-of-pair item after the first: the loop must continue past the first note
        # (kill for `x_merge_accepted__mutmut_9`: with the note only ever on the last row, a
        # `break` in its branch renders the identical text; this row makes the note non-last)
        e5 = plant_entity_of_type(w.ref_url, entity_type)
        e6 = plant_entity_of_type(w.ref_url, entity_type)
        sid4 = plant_suggestion(w, e5, e6, {"planted": "p3-s05 mutants case 4"})
        accept(w, sid4, into=b)  # `b` is neither e5 nor e6 (and already a survivor)
        res = owner_call(lambda: merge_accepted(s, "boss", "human"))
        assert res.ok, f"the second note run: {res.name}: {res.text}"
        assert res.text == (
            f"nothing to perform; suggestion {sid1}: entity {a} is already merged into {b}; "
            f"suggestion {sid2}: entity {e2} is already merged into {e1}; "
            f"suggestion {sid3}: into {a} is neither entity {e3} nor {e4}; "
            f"suggestion {sid4}: into {b} is neither entity {e5} nor {e6}"
        ), f"the out-of-pair notes, second item last: {res.text!r}"
        assert not redirect_of(w, e5) and not redirect_of(w, e6), (
            "the second out-of-pair item merged anyway"
        )


def test_P3_S05_T92_external_map_rows_move_to_the_survivor_with_via_merge(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The stdref side of the apply: A's open `entity_external_map` rows are closed and reopened
    on B with `via = 'merge'` and the merge event; B's own rows stay open and untouched."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        # one concept per external map, plus our `manual` row on A: every open map of A moves
        (concept,) = rows(w.ref_url, "SELECT concept_id FROM ref.external_concept"
                          " ORDER BY concept_id LIMIT 1")[0]  # fmt: skip
        b_before = rows(
            w.ref_url,
            "SELECT count(*) FROM ref.entity_external_map"
            " WHERE entity_id = %s AND valid_to IS NULL",
            (b,),
        )[0][0]
        with psycopg.connect(w.ref_url, autocommit=True) as ref:
            ref.execute(
                "INSERT INTO ref.entity_external_map"
                " (entity_id, concept_id, match_type, via, event_id)"
                " VALUES (%s, %s, 'value_narrower', 'manual', 1)",
                (a, concept),
            )  # fmt: skip
        a_open = int(
            rows(
                w.ref_url,
                "SELECT count(*) FROM ref.entity_external_map"
                " WHERE entity_id = %s AND valid_to IS NULL",
                (a,),
            )[0][0]
        )
        _, line = merge_done(w, settings_of(w), a, b)
        event = merge_event_of(w, a)
        closed = rows(
            w.ref_url,
            "SELECT valid_to FROM ref.entity_external_map"
            " WHERE entity_id = %s AND concept_id = %s AND via = 'manual'",
            (a, concept),
        )
        assert closed and all(r[0] is not None for r in closed), (
            "A's external-map row stayed open after the merge"
        )
        moved = rows(
            w.ref_url,
            "SELECT entity_id, via, event_id FROM ref.entity_external_map"
            " WHERE entity_id = %s AND valid_to IS NULL AND via = 'merge'",
            (b,),
        )
        assert len(moved) == a_open and all(
            (int(r[0]), str(r[1]), int(r[2])) == (b, "merge", event) for r in moved
        ), f"the rows reopened on {b}: {moved}, expected {a_open} ('merge', event {event}) rows"
        b_after = rows(
            w.ref_url,
            "SELECT count(*) FROM ref.entity_external_map"
            " WHERE entity_id = %s AND valid_to IS NULL",
            (b,),
        )[0][0]
        assert int(b_after) == int(b_before) + a_open, (
            f"B's open external-map rows: {b_before} + {a_open} moved = {b_after}"
        )
        assert f"(event {event}, {len(AFFECTED_A)} mappings moved)" in line, (
            f"the map move changed the mapping count in the summary: {line!r}"
        )


def test_P3_S05_T93_a_merge_of_two_unmapped_entities_returns_the_one_line_exactly(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The summary of a merge that moves nothing and writes nothing: exactly one line — no
    propagate lines (no binding changed) and no trailing separator (`written` was empty)."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        entity_type = str(
            rows(w.ref_url, "SELECT entity_type FROM ref.entity WHERE entity_id = %s", (a,))[0][0]
        )
        x = plant_entity_of_type(w.ref_url, entity_type)
        y = plant_entity_of_type(w.ref_url, entity_type)
        res = owner_call(
            lambda: merge_in_proc(settings_of(w), x, y, REASON, "boss", "human"),
            f"merge entity {x} into {y}",
        )
        assert res.ok, f"the merge of two unmapped entities failed: {res.name}: {res.text}"
        event = merge_event_of(w, x)
        assert res.text == f"entity {x} merged into {y} (event {event}, 0 mappings moved)", (
            f"the summary of an empty merge: {res.text!r}"
        )


def test_P3_S05_T94_the_merge_re_registers_its_handlers_and_the_outbox_applies_them(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`register()` is what teaches the outbox the `entity.merge` handlers: with the action
    tables emptied, the command re-registers through `stage.register()` and the apply runs.
    A renamed action string in `register()` stops the outbox with `no handler registered for
    action 'entity.merge'` — this test is where that mutation dies."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        events._HANDLERS.clear()  # noqa: SLF001 - the action table is the subject of the test
        events._WORK_HANDLERS.clear()  # noqa: SLF001
        try:
            printed, line = merge_done(w, settings_of(w), a, b)
            assert redirect_of(w, a), f"the merge event applied no redirect:\n{printed}"
            assert line.splitlines()[0].startswith(f"entity {a} merged into {b}"), (
                f"the summary after the fresh registration: {line.splitlines()[0]!r}"
            )
        finally:
            stage.register()


def test_P3_S05_T95_a_poisoned_outbox_event_before_the_merge_names_the_merge_label(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`apply_until_done` is called by the merge with the label `merge A into B`: an older
    outbox event no handler knows stops the apply, the failure names that label, and the
    merge's own event stays unapplied (no redirect)."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b = w.e["A"], w.e["B"]
        s = settings_of(w)
        with psycopg.connect(w.work_url) as work:
            poison = events.record(
                work, events.Actor("p3-s05", "human"), "alias.retire", "entity", str(b),
                reason="an event whose step never landed",
            )  # fmt: skip
            work.commit()
        res = owner_call(
            lambda: merge_in_proc(s, a, b, REASON, "boss", "human"), f"merge entity {a} into {b}"
        )
        assert not res.ok and res.name == "LoadError", (
            f"the poisoned apply was swallowed: {res.name}: {res.text!r}"
        )
        assert res.text.startswith(f"merge {a} into {b}: event {poison} failed: LookupError"), (
            f"the failure line: {res.text!r}"
        )
        assert redirect_of(w, a) == [], "the poisoned apply still wrote the redirect"
