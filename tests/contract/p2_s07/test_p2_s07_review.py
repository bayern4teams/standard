"""P2-S07 contract tests T01 and T02 (30-phase-2.md P2-S07), marker `review`: the review queue end
to end on the real Argilla stack.

T01: 30 job-title values are pushed, a reviewer answers 30 records and 2 relation suggestions
through the Argilla REST API, `std review pull` turns them into events. Each outcome is read in
`work.*` and `stdref` with the test's own SQL (D1); the expected values come from the plan's table
and from the test's own construction (L2). T02: the aliases that T01 created resolve twin values
of the same binding in tier 0, with no value going to tier 1.

The plan fixes no output text and no event column for the "global blocked" message; the readings
the tests lock are in the docstring of `p2_s07_world.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from p2_s07_t01 import (
    BLOCKED_GLOBAL,
    DATASET,
    JOB,
    KINDS,
    NEW_MATCH,
    T01,
    t01_world,
)
from p2_s07_world import (
    GLOBAL_BLOCKED,
    REVIEW_EVENTS_SQL,
    carries_argilla_time,
    current_mapping,
    event_text,
    events_of,
    names_of,
    ref_rows,
    review_event_of,
)
from support.containers import PgServer, WorkDb


def alias_rows(t: T01, entity_id: int, norm: str) -> list[dict[str, object]]:
    """The current trusted names of the entity that equal the value's normalized text."""
    return [
        n
        for n in names_of(t.w, entity_id)
        if n["norm_name"] == norm and n["trusted"] and n["entity_type"] == JOB
    ]


def check_reviewer_events(t: T01) -> int:
    w, name = t.w, t.reviewer["username"]
    reviews = w.rows(REVIEW_EVENTS_SQL)
    assert len(reviews) == 32, (
        f"{len(reviews)} review events, expected 32 (30 responses and 2 relation suggestions; "
        f"actions {sorted({e['action'] for e in reviews})})"
    )
    for i, vid in enumerate(t.vids):
        event = review_event_of(w, vid)
        assert event["actor"] == name and event["actor_type"] == "human", (
            f"value {i}: actor {event['actor']!r}/{event['actor_type']!r}, expected {name!r}/human"
        )
        if KINDS[i] in ("binding", "global", "none"):
            assert event["action"] == "review.approve", f"value {i}: action {event['action']}"
        if KINDS[i] == "none":
            assert event_field_of(event, "match_type") == "none", f"value {i}: {event_text(event)}"
        response = t.argilla_records[vid]["responses"][0]
        assert carries_argilla_time(event, response), (
            f"value {i}: no Argilla timestamp {response['inserted_at']} / "
            f"{response['updated_at']} in {event_text(event)} (at {event['at']})"
        )
    others = [e for e in reviews if e["subject_kind"] != "value"]
    assert len(others) == 2 and {e["actor"] for e in others} == {name}, (
        f"the 2 relation-suggestion reviews: {[(e['subject_kind'], e['actor']) for e in others]}"
    )
    return len(reviews)


def event_field_of(event: dict[str, object], key: str) -> object:
    for column in ("evidence", "payload"):
        data = event[column] or {}
        if key in data:  # type: ignore[operator]
            return data[key]  # type: ignore[index]
    return None


def check_mappings_and_aliases(t: T01) -> None:
    w = t.w
    binding = w.binding_id
    for i, vid in enumerate(t.vids):
        kind, norm, row = KINDS[i], w.values[i], current_mapping(w, vid)
        if kind in ("binding", "global"):
            entity = t.target[i]
            assert (row["state"], row["entity_id"], row["method"], row["match_type"]) == (
                "resolved", entity, "review", "exact"
            ), f"value {i} ({kind}): mapping {dict(row)}"  # fmt: skip
            alias = alias_rows(t, entity, norm)
            assert len(alias) == 1, (
                f"value {i}: {len(alias)} trusted aliases of {norm!r} on {entity}"
            )
            scoped = kind == "binding" or i in BLOCKED_GLOBAL
            want = binding if scoped else None
            assert alias[0]["scope_binding_id"] == want, (
                f"value {i} ({kind}): alias scope {alias[0]['scope_binding_id']!r}, expected "
                f"{want!r} (binding {binding})"
            )
            assert alias[0]["name_type"] == "alias", f"value {i}: name_type {alias[0]['name_type']}"
            text = event_text(review_event_of(w, vid))
            alias_events = [e for e in events_of(w, "alias.add") if e["subject_id"] == str(entity)]
            assert alias_events, f"value {i}: no alias.add event for entity {entity}"
            text += "".join(event_text(e) for e in alias_events)
            if i in BLOCKED_GLOBAL:
                assert GLOBAL_BLOCKED in text or GLOBAL_BLOCKED in t.pull_output, (
                    f"value {i}: a global alias of a name that another entity has is stored as "
                    f"scoped, and the result must say {GLOBAL_BLOCKED!r} (events {text[:300]}, "
                    f"pull output {t.pull_output[-300:]!r})"
                )
            else:
                assert GLOBAL_BLOCKED not in text, f"value {i} ({kind}) was blocked: {text[:300]}"
        elif kind == "none":
            assert (row["state"], row["entity_id"], row["reason"]) == (
                "needs_review", None, "no_entity"
            ), f"value {i} (none): {row['state']}/{row['entity_id']}/{row['reason']}"  # fmt: skip
        elif kind == "invalid":
            assert row["state"] == "invalid", f"value {i} (invalid): state {row['state']}"
        if kind in ("none", "invalid"):
            names = ref_rows(
                w,
                "SELECT 1 FROM ref.entity_name WHERE entity_type = %s AND norm_name = %s",
                [JOB, norm],
            )
            assert not names, f"value {i} ({kind}) got a name in stdref"
    for i in BLOCKED_GLOBAL:  # the decoy keeps its own name
        assert len(alias_rows(t, t.decoy[i], t.w.values[i])) == 1, f"decoy of value {i} changed"


def check_new_entities(t: T01) -> None:
    w, name = t.w, t.reviewer["username"]
    proposed = events_of(w, "entity.propose")
    approved = events_of(w, "entity.approve")
    assert len(proposed) == 5 and len(approved) == 5, (
        f"{len(proposed)} entity.propose and {len(approved)} entity.approve events, expected 5 each"
    )
    assert {e["actor"] for e in proposed + approved} == {name}, (
        "single approver (#15): the reviewer"
    )
    assert {e["actor_type"] for e in proposed + approved} == {"human"}
    for i in NEW_MATCH:
        row = current_mapping(w, t.vids[i])
        entity = row["entity_id"]
        assert row["state"] == "resolved" and row["method"] == "review", f"value {i}: {row}"
        assert entity not in (None, *t.target.values()), f"value {i}: no new entity ({entity})"
        info = ref_rows(
            w, "SELECT entity_type, status FROM ref.entity WHERE entity_id = %s", [entity]
        )
        assert [(r["entity_type"], r["status"]) for r in info] == [(JOB, "active")], (
            f"value {i}: entity {entity} is {info}"
        )
        names = names_of(w, entity)
        assert len(names) == 1, f"value {i}: {len(names)} current names on the new entity"
        got = names[0]
        assert (got["name"], got["name_type"], got["lang"], got["trusted"]) == (
            w.values[i], "common", None, True
        ), f"value {i}: name row {got}"  # fmt: skip
        want = {
            "title_occupation": (t.occupation[i], NEW_MATCH[i]),
            "title_seniority": (t.seniority, None),
            "title_function": (t.function, None),
        }
        rels = ref_rows(
            w,
            "SELECT relation_type, object_id, match_type FROM ref.entity_relation "
            "WHERE subject_id = %s AND valid_to IS NULL ORDER BY relation_type",
            [entity],
        )
        got_rels = {r["relation_type"]: r["object_id"] for r in rels}
        assert got_rels == {k: v[0] for k, v in want.items()} and len(rels) == 3, (
            f"value {i}: relations {[(r['relation_type'], r['object_id']) for r in rels]}, "
            f"expected {sorted((k, v[0]) for k, v in want.items())}"
        )
        occupation = next(r for r in rels if r["relation_type"] == "title_occupation")
        assert occupation["match_type"] == NEW_MATCH[i], (
            f"value {i}: title_occupation match type {occupation['match_type']!r}, "
            f"expected {NEW_MATCH[i]!r} (`value_narrower` unless the reviewer chose `exact`)"
        )
        mine = [e for e in proposed + approved if e["subject_id"] == str(entity)]
        assert sorted(e["action"] for e in mine) == ["entity.approve", "entity.propose"], (
            f"value {i}: events of entity {entity}: {[e['action'] for e in mine]}"
        )


def check_relation_suggestions(t: T01) -> None:
    w = t.w
    for (subject, obj), kind in ((t.skill_technology, "skill_technology"), (t.cip_isced, "parent")):
        found = ref_rows(
            w,
            "SELECT relation_id FROM ref.entity_relation WHERE subject_id = %s AND object_id = %s "
            "AND relation_type = %s AND valid_to IS NULL",
            [subject, obj, kind],
        )
        assert len(found) == 1, f"{len(found)} current `{kind}` relations {subject} -> {obj}"
    states = w.rows("SELECT status FROM work.relation_suggestion")
    assert [r["status"] for r in states] == ["accepted", "accepted"], f"suggestions: {states}"
    assert len(events_of(w, "relation.add")) >= 2, "no relation.add events for the 2 acceptances"


def check_events_counts(t: T01) -> int:
    w = t.w
    assert len(events_of(w, "alias.add")) == 15, (
        f"{len(events_of(w, 'alias.add'))} alias.add events, expected 15: one per `exact` "
        "response (10 binding scope, 3 unique global, 2 blocked global)"
    )
    pending = w.scalar("SELECT count(*) AS n FROM work.outbox_state WHERE applied_at IS NULL")
    assert pending == 0, f"{pending} events were not applied to stdref"
    return len(events_of(w, "alias.add"))


def check_review_items(t: T01) -> None:
    w = t.w
    rows = {
        int(r["value_id"]): r
        for r in w.rows("SELECT * FROM work.review_item WHERE dataset = %s", [DATASET])
    }
    assert sorted(rows) == sorted(t.vids), f"review_item rows for {len(rows)} values, expected 30"
    for i, vid in enumerate(t.vids):
        row = rows[vid]
        assert row["status"] == "done", f"value {i}: review_item status {row['status']!r}"
        assert str(row["record_id"]) == str(t.argilla_records[vid]["id"]), f"value {i}: record_id"
        assert row["pushed_event"] is not None, f"value {i}: no pushed_event"
        assert row["response_event"] == review_event_of(w, vid)["event_id"], (
            f"value {i}: response_event {row['response_event']}"
        )


@pytest.mark.review
def test_P2_S07_T01_push_30_values_answer_them_and_pull_one_event_per_response(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    with t01_world(request, refdb, src_pg, work_db, tmp_path) as t:
        reviews = check_reviewer_events(t)
        check_mappings_and_aliases(t)
        check_new_entities(t)
        check_relation_suggestions(t)
        aliases = check_events_counts(t)
        check_review_items(t)
    assert (reviews, aliases) == (32, 15), "32 review events (D29) and one alias.add per exact"


@pytest.mark.review
def test_P2_S07_T02_alias_growth_tier_0_resolves_twins_with_no_value_going_to_tier_1(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    approved = range(10)  # the 10 `exact` answers with binding scope
    with t01_world(request, refdb, src_pg, work_db, tmp_path) as t:
        w = t.w
        for i in approved:
            assert len(alias_rows(t, t.target[i], w.values[i])) == 1, (
                f"the review of value {i} did not add its alias, so tier 0 cannot learn it"
            )
        # A twin: the same text in another country is a new decision unit of the same binding.
        with w.source() as conn:
            for i in approved:
                conn.execute("INSERT INTO public.t (v, country) VALUES (%s, 'FR')", [w.values[i]])
        # The plan says `--phase tier0` (P2-S08); `std run` has `--tiers 0` today: the same code.
        run = w.run_ok("--tiers", "0")
        twins = w.rows(
            "SELECT o.norm_value, m.state, m.entity_id, m.method FROM work.observed_value o "
            "JOIN work.value_mapping m USING (value_id) WHERE o.binding_id = %s "
            "AND m.valid_to IS NULL AND o.context->>'country' = 'FR' ORDER BY o.norm_value",
            [w.binding_id],
        )
    assert len(twins) == 10, f"{len(twins)} twin values, expected 10"
    by_norm = {r["norm_value"]: r for r in twins}
    for i in approved:
        row = by_norm[w.values[i]]
        assert (row["state"], row["entity_id"], row["method"]) == (
            "resolved", t.target[i], "tier0.alias"
        ), f"twin of value {i}: {row['state']}/{row['entity_id']}/{row['method']}"  # fmt: skip
    calls = run["matcher_calls"]
    assert calls.get("tier1", 0) == 0, f"values went to tier 1: matcher_calls {calls}"
    assert calls.get("tier0", 0) >= 10, f"matcher_calls {calls}: the 10 twins ran through tier 0"
