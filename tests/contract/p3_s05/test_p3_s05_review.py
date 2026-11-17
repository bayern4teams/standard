"""P3-S05 contract test X07, marker `review` (40-phase-3.md P3-S05, merges: "Merges are triggered by
an accepted `std_merge_suggest` review item (P2-S07)"; the event's actor is the reviewer).

Two merge suggestions between seeded entities are pushed to Argilla (P2-S07: `std review push --type
merge_suggest`). A reviewer accepts one and rejects the other through the REST API; the responses
are pulled (`std review pull --type merge_suggest`) and the outbox is applied. The plan does not
say which of the two entities of an accepted suggestion survives (the table has `a < b` and no
direction), so the test checks that exactly one of the pair is merged into the other.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from contract.p0_s07.p0_s07_refdata import out
from contract.p1_s13.p1_s13_world import Rest, escaped
from contract.p3_s04.p3_s04_world import add_argilla, events_apply, field_text, rows
from p3_s05_world import (
    CODES,
    MWorld,
    T,
    entity_row,
    merge_events,
    merge_world,
    redirect_of,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

DATASET = "std_merge_suggest"
ACCEPT, REJECT = "accept", "reject"


def plant_suggestion(w: MWorld, e1: int, e2: int) -> int:
    """A `work.merge_suggestion` row as `std refdata suggest` leaves it (P0-S14)."""
    a, b = sorted((e1, e2))
    (event,) = rows(
        w.work_url,
        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
        "VALUES ('p3-s05', 'system', 'merge.suggest', 'entity', %s) RETURNING event_id",
        (str(a),),
    )
    (row,) = rows(
        w.work_url,
        "INSERT INTO work.merge_suggestion (entity_a, entity_b, reason, evidence, event_id) "
        "VALUES (%s, %s, 'identical_trusted_name', '{}', %s) RETURNING suggestion_id",
        (a, b, event[0]),
    )
    return int(row[0])


def record_of_pair(records: list[dict[str, Any]], name1: str, name2: str) -> dict[str, Any]:
    """The record whose fields show both entity names."""
    found = [
        r for r in records if escaped(name1) in field_text(r) and escaped(name2) in field_text(r)
    ]
    assert len(found) == 1, (
        f"{len(found)} records of {DATASET} show {name1!r} and {name2!r}; texts: "
        f"{[field_text(r)[:200] for r in records]}"
    )
    return found[0]


@pytest.mark.review
def test_P3_S05_X07_an_accepted_merge_suggestion_merges_by_the_reviewer_a_rejected_one_does_not(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    old = rest.dataset(DATASET)
    if old is not None:  # fixed dataset name: remove the one of an earlier test (its own data)
        rest.ok("DELETE", f"/api/v1/datasets/{old['id']}")
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b, y, c = (w.e[k] for k in ("A", "B", "Y", "C"))
        add_argilla(w.env, svc)
        accepted, rejected = plant_suggestion(w, a, b), plant_suggestion(w, y, c)
        pushed = run_std(["review", "push", "--type", "merge_suggest"], w.env)
        assert pushed.returncode == 0, (
            f"`std review push --type merge_suggest` exited {pushed.returncode}:\n"
            f"{out(pushed)[-2000:]}"
        )
        ds_id = rest.must_dataset(DATASET)["id"]
        question = [
            name
            for name, q in rest.questions(ds_id).items()
            if q["settings"]["type"] == "label_selection"
            and {o["value"] for o in q["settings"]["options"]} == {ACCEPT, REJECT}
        ]
        assert len(question) == 1, f"{DATASET}: label questions with accept/reject: {question}"
        records = rest.records(ds_id)
        reviewer = rest.new_user()
        rest.submit(
            reviewer,
            record_of_pair(records, T[CODES["A"]], T[CODES["B"]])["id"],
            {question[0]: ACCEPT},
            "submitted",
        )
        rest.submit(
            reviewer,
            record_of_pair(records, T[CODES["Y"]], T[CODES["C"]])["id"],
            {question[0]: REJECT},
            "submitted",
        )
        pulled = run_std(["review", "pull", "--type", "merge_suggest"], w.env)
        assert pulled.returncode == 0, (
            f"`std review pull --type merge_suggest` exited {pulled.returncode}:\n"
            f"{out(pulled)[-2000:]}"
        )
        events_apply(w.env)

        status = dict(rows(w.work_url, "SELECT suggestion_id, status FROM work.merge_suggestion"))
        assert status == {accepted: "accepted", rejected: "rejected"}, f"suggestions: {status}"

        events = merge_events(w)
        assert len(events) == 1, f"{len(events)} entity.merge events, expected 1 (the accepted one)"
        assert (events[0]["actor"], events[0]["actor_type"]) == (reviewer["username"], "human"), (
            f"the merge event of an accepted suggestion: {events[0]}"
        )
        # The accepted pair: one entity is merged into the other, which stays active.
        states = sorted(entity_row(w, e)[0] for e in (a, b))
        assert states == ["active", "merged"], f"statuses of the accepted pair: {states}"
        merged = next(e for e in (a, b) if entity_row(w, e)[0] == "merged")
        survivor = b if merged == a else a
        assert [(r[0], r[1]) for r in redirect_of(w, merged)] == [(merged, survivor)]
        left = rows(
            w.work_url,
            "SELECT count(*) FROM work.value_mapping WHERE entity_id = %s AND valid_to IS NULL",
            (merged,),
        )
        assert left == [(0,)], f"{left} current mappings still point to the merged entity"
        # The rejected pair is untouched.
        assert [entity_row(w, e)[0] for e in (y, c)] == ["active", "active"]
        assert not redirect_of(w, y) and not redirect_of(w, c)
