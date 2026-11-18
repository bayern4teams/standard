"""P3-S10 contract test T02 (40-phase-3.md P3-S10, the phase-3 exit; D33): the whole life of one
value, end to end. A run (tier 0) maps it to E1, a review changes it to E2, a merge of E2 into E3
(the real `std entity merge`) and a split of E3 into two new entities (the real `std entity split`)
follow. `std entity at --binding B --value V --date D` is asked at four dates, one after each step,
and every answer lists the events involved.

The review is made by the test's own SQL (`review_change`, as in P3-S07 T04: the plan does not
say how a review reaches a value that tier 0 resolved). The answers are read key-agnostic (the plan
names no JSON key): the entity IDs, the event IDs and the name texts that appear anywhere in the
document. The mapping valid at each date is computed by the test's own rule (`valid_from <= D <
valid_to`) from `work.value_mapping`. After the split the plan makes the mapping `needs_review` with
the split event (P3-S06) and names no further content, so the test asks for that event only. Owner
items in evidence/P3-S10/progress.md.
"""

from __future__ import annotations

import time
from pathlib import Path

from contract.p3_s04.p3_s04_world import events_apply, rows
from contract.p3_s06.p3_s06_world import new_entities, script_of, split_args, split_dialogue
from contract.p3_s07.p3_s07_world import (
    db_now,
    entity_at,
    ints_in,
    mapping_history,
    merge,
    review_change,
    std_ok,
    text_of,
    valid_at,
)
from p3_s10_world import CODE, CODE_SPLIT, CODE_TO, EXTRA_NAMES, NAME_OF, lifecycle_world
from support.containers import PgServer, WorkDb


def _event_of(work_url: str, action: str) -> int:
    (found,) = rows(
        work_url, "SELECT event_id FROM work.decision_event WHERE action = %s", (action,)
    )
    return int(found[0])


def test_P3_S10_T02_d33_run_review_merge_split_and_the_point_in_time_answers_at_four_dates(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    n1, n2, n3 = (NAME_OF[c].casefold() for c in (CODE, CODE_TO, CODE_SPLIT))
    with lifecycle_world(refdb, src_pg, work_db, tmp_path) as life:
        e1, e2, e3 = life.e1, life.e2, life.e3
        env, url = life.w.env, life.work_url
        assert min(e1, e2, e3) > 5_000_000, (
            f"entity IDs {(e1, e2, e3)}: not from the moved sequence"
        )

        # t0: a run; tier 0 resolves the code to the entity of its concept
        std_ok(env, "run", "--binding", str(life.binding_id))
        (found,) = rows(
            url,
            "SELECT value_id FROM work.observed_value WHERE binding_id = %s AND norm_value = %s",
            (life.binding_id, CODE),
        )
        value_id = int(found[0])
        run_rows = mapping_history(url, value_id)
        assert [h["entity_id"] for h in run_rows if h["valid_to"] is None] == [e1], (
            f"tier 0 did not resolve {CODE!r} to E1 ({e1}): {run_rows}"
        )
        d0 = db_now(url)
        time.sleep(0.1)

        # t1: a review changes it to E2
        review_event, _ = review_change(url, value_id, e2)
        time.sleep(0.1)
        d1 = db_now(url)
        time.sleep(0.1)

        # t2: E2 is merged into E3
        code, printed = merge(env, e2, e3)
        assert code == 0, f"`std entity merge` exited {code}:\n{printed[-2000:]}"
        events_apply(env)
        d2 = db_now(url)
        time.sleep(0.1)

        # t3: E3 is split into two new entities; E3's names and concepts are chosen for them
        picks = [([EXTRA_NAMES[0]], [CODE_SPLIT]), ([EXTRA_NAMES[1]], [CODE_TO])]
        code, printed = split_dialogue(env, split_args(e3, 2), script_of(picks))
        assert code == 0, f"`std entity split --entity {e3}` exited {code}:\n{printed[-2000:]}"
        events_apply(env)
        d3 = db_now(url)
        history = mapping_history(url, value_id)
        merge_event, split_event = _event_of(url, "entity.merge"), _event_of(url, "entity.split")
        new = new_entities(life.w, e3)
        assert len(new) == 2 and not {e1, e2, e3} & set(new), f"entities of the split: {new}"

        # t0+: E1 only; the answer lists the event of the mapping valid then
        doc0 = entity_at(env, life.binding_id, CODE, d0)
        ints0, text0 = ints_in(doc0), text_of(doc0).casefold()
        (row0,) = valid_at(history, d0)
        assert e1 in ints0 and not {e2, e3} & ints0, f"answer at t0+: {doc0}"
        assert row0["event_id"] in ints0, f"the event {row0['event_id']} of the run is missing"
        assert n1 in text0 and n2 not in text0, f"names valid at t0+: {text0}"

        # t1+: E2 as written and as survivor, with the review among the events
        doc1 = entity_at(env, life.binding_id, CODE, d1)
        ints1, text1 = ints_in(doc1), text_of(doc1).casefold()
        (row1,) = valid_at(history, d1)
        assert row1["entity_id"] == e2, f"the test's own rule gives {row1} at t1+"
        assert e2 in ints1 and not {e1, e3} & ints1, f"answer at t1+: {doc1}"
        assert review_event in ints1 and row1["event_id"] == review_event, f"events at t1+: {doc1}"
        assert n2 in text1 and n1 not in text1, f"names valid at t1+: {text1}"

        # t2+: E2 written (or its survivor's mapping), survivor E3, with the merge among the events
        doc2 = entity_at(env, life.binding_id, CODE, d2)
        ints2 = ints_in(doc2)
        assert {e2, e3} <= ints2 and e1 not in ints2, f"answer at t2+: {doc2}"
        assert merge_event in ints2, f"the merge event {merge_event} is missing at t2+: {doc2}"

        # t3+: the mapping is `needs_review` with the split event, which the answer lists
        doc3 = entity_at(env, life.binding_id, CODE, d3)
        ints3 = ints_in(doc3)
        (row3,) = valid_at(history, d3)
        assert row3["event_id"] == split_event, f"the test's own rule gives {row3} at t3+"
        assert split_event in ints3 and e1 not in ints3, f"answer at t3+: {doc3}"
