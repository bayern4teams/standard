"""Kill tests for the P3-S07 mutation gate (03-test-strategy.md §6, RT-OWN-26).

The owner marked T01–T04 M (decision #297 of 2026-12-08: "MUT-M: approved as recommended — mark
M tests for P3-S05/P3-S07/P2-S06, widen P0-S07 selection"; scope per #299: "T01–T04 — propagation
paths + the PIT row that alone exercises pit.py; T05 (mode-R) unmarked"). The T01/T03/T04 nodes
reach `writeback/propagate.py` and `entities/pit.py` in-process through `run_std` (#143); T02's
merge runs through the pty subprocess `owner_run`, invisible to coverage, so the
`test_P3_S07_T02_m_*` node below drives the same plan behaviour in-process and carries the family
node id RT-OWN-26 needs. `merge()` gates on `vocab.require_owner(actor_type)` only, so the typed
confirmation is driven by feeding `sys.stdin` (03 §1: no mocks — a real `input()` on a real
stream); `confirm=False` is the documented parameter of decision 13 (F5). The `T9x` tests kill the
branches the M tests leave alive in the two modules: the mode-R and not-confirmed arms of
`propagate`, the failure-and-retry path with `work.writeback_pending`, `run_pending`'s empty
answer, `of_event`, and the PIT chain, boundary and JSON rules. Small planted worlds only (03 §6).
"""

from __future__ import annotations

import contextlib
import json
import os
import select
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import p1_s04_world as s04
import psycopg
import pytest
from contract.p3_s04.p3_s04_world import rows
from p1_s04_world import TYPE_EXACTLY, pg_run
from p3_s07_world import (
    db_now,
    new_tag,
    pending_rows,
    pg_prop,
    pg_read_only,
    pit_world,
    plant_skill,
    source_counters,
    std_ok,
    write_batches,
)
from support.containers import HttpService, PgServer, WorkDb

from standard.config import Settings
from standard.entities.merge import merge as merge_in_proc
from standard.entities.pit import PitError, at, to_json
from standard.values.stream import context_hash
from standard.writeback.propagate import LOCK_CLASS, of_event, propagate, run_pending

# --------------------------------------------------------------------------helpers


def settings_from(env: Path, work_db: Any) -> Settings:
    """The world's own `.env` as `std` loads it (every block, SRC_* included), with the app URL."""
    return Settings(_env_file=env, std_work_url=work_db.app_url())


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


def merge_typed(s: Settings, a: int, b: int) -> str:
    """The typed merge in-process (pty owner terminal), asserting it succeeded; returns the
    summary text."""
    res = owner_call(
        lambda: merge_in_proc(s, a, b, "p3-s07 mutants", "boss", "human"),
        f"merge entity {a} into {b}",
    )
    assert res.ok, f"the typed merge failed: {res.name}: {res.text}\n{res.printed}"
    return res.text


def merge_event_of(work_url: str, merged: int) -> int:
    """The `entity.merge` event recorded for merging `merged` (work side)."""
    found = rows(
        work_url,
        "SELECT event_id FROM work.decision_event WHERE action = 'entity.merge'"
        " AND (payload->>'from')::bigint = %s ORDER BY event_id",
        (merged,),
    )
    assert found, f"no entity.merge event recorded for entity {merged}"
    return int(found[0][0])


# ------------------------------------------------------- T02's in-process twin (propagate)


def test_P3_S07_T02_m_typed_merge_propagates_the_merged_rows_to_the_source_in_process(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    argilla: HttpService,
    tmp_path: Path,
) -> None:
    """T02 in-process: after a typed merge of A into B, the source rows of A's values show B
    right away (mode D, confirmed action), `work.writeback_pending` is empty again, and
    `of_event` names exactly the changed binding."""
    tag = new_tag()
    with pg_prop(
        refdb,
        src_pg,
        work_db,
        tmp_path,
        tag,
        [f"{tag} alpha one", f"{tag} alpha two", f"{tag} beta"],
        svc=argilla,
    ) as p:
        a = p.plant(f"{tag} alpha one", f"{tag} alpha two")
        b = p.plant(f"{tag} beta")
        p.run()
        p.apply()
        base = p.state()
        assert base[1][0] == a and base[2][0] == a and base[3][0] == b, f"before the merge: {base}"
        s = settings_from(p.env, work_db)
        line = merge_typed(s, a, b)
        event = merge_event_of(p.work_url, a)
        assert line.splitlines()[0] == (
            f"entity {a} merged into {b} (event {event}, 2 mappings moved)"
        ), f"the summary line: {line.splitlines()[0]!r}"
        state = p.state()
        assert state == {1: (b, base[1][1]), 2: (b, base[2][1]), 3: (b, base[3][1])}, (
            f"the source rows after the merge: {state}, expected rows 1 and 2 on {b}"
        )
        assert pending_rows(p.work_url) == [], (
            f"pending rows stayed after the successful write: {pending_rows(p.work_url)}"
        )
        with psycopg.connect(p.work_url, autocommit=True) as work:
            assert of_event(work, event) == {p.binding_id: event}, (
                f"of_event for the merge event: {of_event(work, event)}"
            )
            assert of_event(work, 10**9) == {}, (
                "of_event answered for an event that changed nothing"
            )


# ------------------------------------------------------- the arms the M tests leave alive


def test_P3_S07_T90_mode_r_says_stdwork_only_and_writes_nothing(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """A merge over a binding whose confirmed write mode is R and whose column action is
    CONFIRMED (so the stdwork-only line is taken through the mode test, not the confirmation
    test — the `or not confirmed` arm of `propagate`): the summary carries the exact
    stdwork-only line (with the confirmed column action), the source is untouched, no batch is
    made and nothing is queued for retry."""
    tag = new_tag()
    with pg_read_only(refdb, src_pg, work_db, tmp_path, tag, [f"{tag} one"]) as r:
        p = r.prop
        e1 = p.plant(f"{tag} one")
        e2 = plant_skill(p.ref_url, f"{tag} two")
        p.run()
        s04.run_ok(p.env, ["actions", "suggest", "--binding", str(p.binding_id)])
        code, printed = s04.owner_run(
            p.env,
            s04.action_confirm_args(p.binding_id, in_place=False),
            s04.action_text(p.binding_id, in_place=False),
        )
        assert code == 0, f"`std actions confirm` exited {code}:\n{printed[-2000:]}"
        before = source_counters(r.db)
        s = settings_from(p.env, work_db)
        line = merge_typed(s, e1, e2)
        (mode, confirmed) = rows(
            p.work_url,
            "SELECT d.write_mode, b.status = 'confirmed' AND a.status = 'confirmed' "
            "FROM work.source_binding b JOIN work.source_db d USING (db_id) "
            "LEFT JOIN work.column_action a ON a.binding_id = b.binding_id WHERE b.binding_id = %s",
            (p.binding_id,),
        )[0]
        assert str(mode) == "R", f"the world's write mode: {mode!r}, expected 'R'"
        assert confirmed, (
            "the world lost its confirmed column action, so the mode-R arm of propagate was "
            f"never taken alone: mode {mode!r}, confirmed {confirmed!r}"
        )
        want = (
            f"binding {p.binding_id}: nothing written (write mode R, column action "
            f"{'confirmed' if confirmed else 'not confirmed'}): results in stdwork only"
        )
        assert line.splitlines()[1] == want, f"the stdwork-only line: {line.splitlines()[1:]!r}"
        assert str(line.splitlines()[-1]).endswith("results in stdwork only"), (
            f"a second, unexpected line: {line!r}"
        )
        assert source_counters(r.db) == before, "the mode-R binding wrote to the source"
        assert write_batches(p.work_url, p.binding_id) == 0, "the mode-R binding made a write batch"
        assert pending_rows(p.work_url) == [], "the mode-R binding queued a retry"


def test_P3_S07_T91_a_failed_write_keeps_the_mapping_and_pending_retries_it(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    argilla: HttpService,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The failure arm: with the source table gone, the merge keeps the mapping change, says so
    with the plan's message (a real error class in the reason), queues `work.writeback_pending`
    and makes no batch. `std writeback apply --pending` (in-process `run_pending`) writes after
    the table returns, clears the pending row, and answers with the empty message when nothing
    is left."""
    tag = new_tag()
    values = [f"{tag} alpha one", f"{tag} alpha two", f"{tag} beta"]
    with pg_prop(refdb, src_pg, work_db, tmp_path, tag, values, svc=argilla) as p:
        a = p.plant(f"{tag} alpha one", f"{tag} alpha two")
        b = p.plant(f"{tag} beta")
        p.run()
        p.apply()
        base = p.state()
        s = settings_from(p.env, work_db)
        pg_run(p.source, ["ALTER TABLE public.t RENAME TO t_gone"])  # the source "fails"
        line = merge_typed(s, a, b)
        event = merge_event_of(p.work_url, a)
        assert line.splitlines()[0] == (
            f"entity {a} merged into {b} (event {event}, 2 mappings moved)"
        ), f"the merge summary stayed when the write failed: {line.splitlines()[0]!r}"
        failure = (
            f"binding {p.binding_id}: write-back failed and is kept in "
            "work.writeback_pending. Fix: start the source database, then run "
            "`std writeback apply --pending`. "
        )
        assert any(ln.startswith(failure) for ln in line.splitlines()), (
            f"the failure line: {line.splitlines()[1:]!r}"
        )
        detail = next(ln for ln in line.splitlines() if ln.startswith(failure))
        detail = detail.split("Detail:", 1)[1].strip()
        assert detail.split(":")[0] in {
            "UndefinedTable",
            "UndefinedColumn",
            "WritebackError",
            "PlanError",
            "PgError",
        }, f"the failure reason does not name a real error class: {detail!r}"
        assert detail == (
            "PlanError: column skills_std_id is missing from public.t. Fix: run "
            f"`std writeback plan --binding {p.binding_id}` and give the script to the DBA (mode D)"
        ), f"the reason is not the failure's own message, redacted: {detail!r}"
        queued = pending_rows(p.work_url)
        assert [(int(q[0]), str(q[2])) for q in queued] == [(p.binding_id, detail)], (
            f"the pending row: {queued}, expected the same reason the command printed"
        )
        current = rows(
            p.work_url,
            "SELECT m.entity_id FROM work.value_mapping m JOIN work.observed_value o USING "
            "(value_id) WHERE o.binding_id = %s AND m.valid_to IS NULL ORDER BY o.norm_value",
            (p.binding_id,),
        )
        assert [int(r[0]) for r in current[:2]] == [b, b], (
            f"the failed write rolled the mapping back: {current}"
        )
        assert write_batches(p.work_url, p.binding_id) == 1, "the failed write made a new batch"

        # the same failing binding a second time, straight through `propagate`: exactly one
        # binding failed (the count, not just its truthiness — the CLI exit code reads it)
        text2, failed2 = propagate(s, {p.binding_id: event})
        assert failed2 == 1, (
            f"a second failing write-back returned failed={failed2}, expected exactly 1: {text2!r}"
        )
        assert text2 == failure + f"Detail: {detail}", f"the second failure line: {text2!r}"

        pg_run(p.source, ["ALTER TABLE public.t_gone RENAME TO t"])  # the source is back
        text, failed = run_pending(s)
        assert failed == 0, f"the retry failed: {text!r}"
        assert f"binding {p.binding_id}" in text, f"the retry text: {text!r}"
        assert pending_rows(p.work_url) == [], "the successful retry left a pending row"
        status = {i: st[1] for i, st in base.items()}  # the statuses the first apply wrote
        assert p.state() == {1: (b, status[1]), 2: (b, status[2]), 3: (b, status[3])}, (
            f"the source after the retry: {p.state()}"
        )
        text, failed = run_pending(s)
        assert (text, failed) == ("no binding is waiting for write-back", 0), (
            f"the empty retry answer: {(text, failed)!r}"
        )

        # the bounded wait of #285-9 seen through `propagate`'s own per-binding lock: a real
        # second session holds it, so the command gives up after the injected 2 s — exits 1,
        # prints the one error line naming the holder's backend pid, and the STARTED mark it
        # wrote before the wait stays in `work.writeback_pending` (autocommit: a rolled-back
        # session would lose it and the binding would silently stop being retried).
        holder = psycopg.connect(p.work_url, autocommit=True)
        holder_pid = int(holder.execute("SELECT pg_backend_pid()").fetchone()[0])
        holder.execute("SELECT pg_advisory_lock(%s, %s::int)", (LOCK_CLASS, p.binding_id))
        try:
            s2 = settings_from(p.env, work_db).model_copy(update={"std_lock_wait_s": 2})
            with pytest.raises(SystemExit) as raised:
                propagate(s2, {p.binding_id: None})
            assert raised.value.code == 1, f"the give-up exit code: {raised.value.code!r}"
            err = capsys.readouterr().err
            assert (
                f"error: write-back of binding {p.binding_id} lock: this command waited 2 s "
                "for the lock and gives up; " in err
            ), f"the give-up line: {err!r}"
            assert f"held by server pid {holder_pid}." in err, (
                f"the give-up line does not name the holder pid {holder_pid}: {err!r}"
            )
            assert "retry later" in err, f"the give-up line has no retry: {err!r}"
            queued = pending_rows(p.work_url)
            assert len(queued) == 1 and int(queued[0][0]) == p.binding_id, (
                f"the STARTED row did not stay through the give-up: {queued}"
            )
            assert str(queued[0][2]).startswith("write-back started and not finished"), (
                f"the pending reason after the give-up: {queued[0][2]!r}"
            )
        finally:
            holder.close()


def test_P3_S07_T92_pit_follows_the_chain_and_the_json_rule(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`at()` in-process on the PIT world: before the merge the redirect is not followed
    (`at <= D`), after one merge the answer names the writer, the survivor and both entities'
    names, after a second merge the chain is two hops, `mapping` is the row valid at the date,
    `to_json` is exactly `json.dumps(..., indent=2, default=str)`, and the two PitError messages
    say what to fix. The merge prints the not-confirmed stdwork-only line (the PIT binding has
    no write mode)."""
    tag = new_tag()
    first = f"{tag} first"
    n1, n2, n3 = f"{tag} one", f"{tag} two", f"{tag} three"
    with pit_world(refdb, src_pg, work_db, tmp_path, [first]) as w:
        e1 = plant_skill(w.ref_url, n1, first)
        e2 = plant_skill(w.ref_url, n2)
        e3 = plant_skill(w.ref_url, n3)
        std_ok(w.env, "run", "--binding", str(w.binding_id))
        s = settings_from(w.env, w.work_db)
        now0 = db_now(w.work_url)
        answer = at(s, w.binding_id, first, {}, now0)
        assert answer["entity"] == {"as_written": e1, "survivor": e1, "redirects": []}, (
            f"before any merge: {answer['entity']}"
        )
        assert answer["mapping"] is not None and int(answer["mapping"]["entity_id"]) == e1, (
            f"the mapping valid before the merge: {answer['mapping']}"
        )

        line = merge_typed(s, e1, e2)
        ev1 = merge_event_of(w.work_url, e1)
        assert line.splitlines()[1] == (
            f"binding {w.binding_id}: nothing written (write mode not confirmed, column action "
            "not confirmed): results in stdwork only"
        ), f"the not-confirmed stdwork-only line: {line.splitlines()[1:]!r}"
        d1 = db_now(w.work_url)
        answer = at(s, w.binding_id, first, {}, d1)
        assert answer["entity"]["as_written"] == e1, (
            f"the merged entity must still be named as written: {answer['entity']}"
        )
        assert answer["entity"]["survivor"] == e2 and [
            (int(r["old_entity_id"]), int(r["new_entity_id"]), int(r["event_id"]))
            for r in answer["entity"]["redirects"]
        ] == [(e1, e2, ev1)], f"one-hop answer: {answer['entity']}"
        assert (
            int(answer["mapping"]["entity_id"]) == e2
            and str(answer["mapping"]["method"]) == "propagation"
        ), f"the mapping row valid after the merge: {answer['mapping']}"
        assert sorted(str(nm["name"]) for nm in answer["names"]) == sorted([n1, first, n2]), (
            f"the names of the written entity and its survivor: {answer['names']}"
        )
        assert ev1 in {int(e["event_id"]) for e in answer["events"]}, (
            f"the merge event is missing from the events: {answer['events']}"
        )
        assert to_json(answer) == json.dumps(answer, indent=2, default=str), (
            "to_json is not json.dumps(..., indent=2, default=str)"
        )

        line = merge_typed(s, e2, e3)
        ev2 = merge_event_of(w.work_url, e2)
        d2 = db_now(w.work_url)
        answer = at(s, w.binding_id, first, {}, d2)
        assert answer["entity"]["as_written"] == e1 and answer["entity"]["survivor"] == e3, (
            f"the two-hop chain: {answer['entity']}"
        )
        assert [
            (int(r["old_entity_id"]), int(r["new_entity_id"]))
            for r in answer["entity"]["redirects"]
        ] == [(e1, e2), (e2, e3)], f"the redirect chain: {answer['entity']['redirects']}"
        assert {int(e["event_id"]) for e in answer["events"]} >= {ev1, ev2}, (
            f"the events of both redirects: {answer['events']}"
        )
        before = answer
        answer0 = at(s, w.binding_id, first, {}, now0)  # now two merges exist, both made after now0
        assert answer0["entity"] == {"as_written": e1, "survivor": e1, "redirects": []}, (
            f"at t0 later redirects must not be followed (at <= D): {answer0['entity']}"
        )
        assert int(answer0["mapping"]["entity_id"]) == e1, (
            f"the mapping valid at t0 after later merges: {answer0['mapping']}"
        )
        assert before["entity"]["survivor"] == e3, "the t2+ answer lost its survivor"

        # the JSON keys of the answer itself (the plan names none; the owner item made the other
        # tests read key-agnostic, so the three keys below had no owner at all): the answer of
        # `at()` is the printed document, so its key spellings are the CLI's contract.
        assert before["binding_id"] == w.binding_id, (
            f"the binding_id key of the answer: {sorted(before)!r}"
        )
        assert before["value"] == first, f"the value key of the answer: {sorted(before)!r}"
        assert before["date"] == d2.isoformat(), (
            f"the date key: {before.get('date')!r}, expected {d2.isoformat()!r}"
        )

        # the half-open mapping rule (`valid_from <= D < valid_to`) at its boundary, and the
        # empty-valid answer: close the current mapping at one instant and open nothing —
        # exactly at that instant NOTHING is valid, and the answer says mapping: null.
        with psycopg.connect(w.work_url, autocommit=True) as conn:
            vid = int(
                conn.execute(
                    "SELECT value_id FROM work.observed_value "
                    "WHERE binding_id = %s AND norm_value = %s",
                    (w.binding_id, first),
                ).fetchone()[0]
            )
            close = conn.execute("SELECT clock_timestamp()").fetchone()[0]
            conn.execute(
                "UPDATE work.value_mapping SET valid_to = %s "
                "WHERE value_id = %s AND valid_to IS NULL",
                (close, vid),
            )
        answer = at(s, w.binding_id, first, {}, close)
        assert answer["mapping"] is None, (
            f"nothing is valid exactly at the closing instant: {answer['mapping']!r}"
        )
        assert answer["entity"]["as_written"] == e1 and answer["entity"]["survivor"] == e3, (
            f"the written entity and survivor at the closing instant: {answer['entity']}"
        )

        # the entity answer for a value whose only history row is a propagation row: nothing
        # was ever WRITTEN for it, so as_written/survivor are null and the names query must
        # not run at all (an empty entity list). The rows are appended with the test's own
        # SQL, the way `review_change` writes them — the value_mapping UPDATE trigger keeps
        # history immutable, so the world must be planted, not rewritten.
        only = f"{tag} only"
        with psycopg.connect(w.work_url, autocommit=True) as conn:
            tier, fingerprint = conn.execute(
                "SELECT tier, ref_fingerprint FROM work.value_mapping ORDER BY mapping_id LIMIT 1"
            ).fetchone()
            ev0 = conn.execute(
                "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
                "subject_id) VALUES ('p3s07-reviewer', 'human', 'review.approve', 'value', '0') "
                "RETURNING event_id"
            ).fetchone()[0]
            vid2 = int(
                conn.execute(
                    "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                    "display_value, occurrences) VALUES (%s, %s, %s, %s, 1) RETURNING value_id",
                    (w.binding_id, only, context_hash({}), only),
                ).fetchone()[0]
            )
            conn.execute(
                "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
                "tier, ref_fingerprint, event_id, valid_from) "
                "VALUES (%s, 'resolved', %s, 'exact', 'propagation', %s, %s, %s, now())",
                (vid2, e1, tier, fingerprint, ev0),
            )
        answer = at(s, w.binding_id, only, {}, db_now(w.work_url))
        assert answer["entity"] == {"as_written": None, "survivor": None, "redirects": []}, (
            f"a value whose rows are all propagations names an entity: {answer['entity']}"
        )
        assert answer["names"] == [], f"names of no entity: {answer['names']!r}"
        assert answer["mapping"] is not None and int(answer["mapping"]["entity_id"]) == e1, (
            f"the mapping row of the propagation-only value: {answer['mapping']!r}"
        )

        # the two PitError messages: the naive date is rejected before any DB work; an unseen
        # value answers with the fix, naming the binding and the run.
        naive = datetime.now()
        with pytest.raises(PitError) as raised:
            at(s, w.binding_id, first, {}, naive)
        assert str(raised.value) == (
            f"--date {naive.isoformat()} has no offset. Fix: pass an explicit UTC offset or Z, "
            "e.g. 2026-11-18T10:00+01:00"
        ), f"the naive-date message: {str(raised.value)!r}"
        missing = f"{tag} never seen"
        with pytest.raises(PitError) as raised:
            at(s, w.binding_id, missing, {}, db_now(w.work_url))
        assert str(raised.value) == (
            f"binding {w.binding_id} has no value {missing!r} with this context. Fix: check the "
            "binding and the spelling, pass --context as the binding's context JSON, and run "
            f"`std run --binding {w.binding_id}` if the value is new"
        ), f"the unknown-value message: {str(raised.value)!r}"
