"""P3-S07 contract test T04 (40-phase-3.md P3-S07, point in time; D33, #19): `std entity at
--binding B --value V --date D` follows the mapping and the redirects over time.

Sequence of the plan: t0 a run (tier 0 resolves the value to E1), t1 a review changes it to E2, t2 a
merge of E2 into E3 (the real `std entity merge`). The answers at t0+, t1+ and t2+ are read
key-agnostic (the plan names no JSON key): the entity IDs, the event IDs and the name texts that
appear anywhere in the document. Entity and event IDs are high numbers made by the test (the
sequences are moved), so a number of the document cannot be taken for one by chance. The test also
asks at the instant t1 itself, which is the half-open rule `valid_from <= D < valid_to`.

The review is made by the test's own SQL (`review_change`): the plan does not say how a review
reaches a value that tier 0 resolved. P3-S05 closes the mappings of the merged entity and opens
them on the survivor, while this test's table says "E2 written, survivor E3" at t2+: the test only
requires that E2 and E3 both appear in the answer at t2+ (progress.md, owner item).
"""

from __future__ import annotations

import time
from pathlib import Path

from contract.p3_s04.p3_s04_world import events_apply, rows
from p3_s07_world import (
    db_now,
    entity_at,
    ints_in,
    mapping_history,
    merge,
    new_tag,
    pit_world,
    plant_skill,
    review_change,
    std_ok,
    text_of,
    valid_at,
)
from support.containers import PgServer, WorkDb


def test_P3_S07_T04_point_in_time_follows_the_mapping_and_the_redirects(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    first, other = f"{tag} first", f"{tag} other"
    n1, n2, n3 = f"{tag} one", f"{tag} two", f"{tag} three"
    with pit_world(refdb, src_pg, work_db, tmp_path, [first, other]) as w:
        e1 = plant_skill(w.ref_url, n1, first)  # `first` is a trusted alias of E1
        e2 = plant_skill(w.ref_url, n2)
        e3 = plant_skill(w.ref_url, n3)
        std_ok(w.env, "run", "--binding", str(w.binding_id))
        (found,) = rows(
            w.work_url,
            "SELECT value_id FROM work.observed_value WHERE binding_id = %s AND norm_value = %s",
            (w.binding_id, first),
        )
        value_id = int(found[0])
        run_rows = mapping_history(w.work_url, value_id)
        assert [h["entity_id"] for h in run_rows if h["valid_to"] is None] == [e1], (
            f"tier 0 did not resolve {first!r} to E1 ({e1}): {run_rows}"
        )
        d0 = db_now(w.work_url)  # t0+
        time.sleep(0.1)
        review_event, t1 = review_change(w.work_url, value_id, e2)
        time.sleep(0.1)
        d1 = db_now(w.work_url)  # t1+
        time.sleep(0.1)
        code, printed = merge(w.env, e2, e3)
        assert code == 0, f"`std entity merge` exited {code}:\n{printed[-2000:]}"
        events_apply(w.env)
        d2 = db_now(w.work_url)  # t2+
        history = mapping_history(w.work_url, value_id)
        (merged,) = rows(w.work_url, "SELECT event_id FROM work.decision_event "
                         "WHERE action = 'entity.merge'")  # fmt: skip
        merge_event = int(merged[0])

        # t0+: E1, no E2, no E3; the answer lists the event of the mapping valid then.
        doc0 = entity_at(w.env, w.binding_id, first, d0)
        ints0, text0 = ints_in(doc0), text_of(doc0)
        (row0,) = valid_at(history, d0)
        assert e1 in ints0 and not {e2, e3} & ints0, f"answer at t0+: {doc0}"
        assert row0["event_id"] in ints0, f"the event {row0['event_id']} of the mapping is missing"
        assert n1 in text0 and n2 not in text0, f"names valid at t0+: {text0}"

        # t1+ and the instant t1: E2 as written and as survivor; E1 and E3 are not in the answer.
        for when, label in ((d1, "t1+"), (t1, "t1")):
            doc = entity_at(w.env, w.binding_id, first, when)
            ints, text = ints_in(doc), text_of(doc)
            (row,) = valid_at(history, when)
            assert row["entity_id"] == e2, f"the test's own rule gives {row} at {label}"
            assert e2 in ints and not {e1, e3} & ints, f"answer at {label}: {doc}"
            assert review_event in ints and row["event_id"] in ints, f"events at {label}: {doc}"
            assert n2 in text and n1 not in text, f"names valid at {label}: {text}"

        # t2+: written E2 (or its survivor's mapping), survivor E3, with the merge among the events.
        doc2 = entity_at(w.env, w.binding_id, first, d2)
        ints2 = ints_in(doc2)
        assert {e2, e3} <= ints2 and e1 not in ints2, f"answer at t2+: {doc2}"
        assert merge_event in ints2, f"the merge event {merge_event} is missing at t2+: {doc2}"
