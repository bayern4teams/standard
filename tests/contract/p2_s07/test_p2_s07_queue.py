"""P2-S07 contract tests T04, T05, T06 and the extras X01 to X03 (30-phase-2.md P2-S07), marker
`review`: the queue's order and pre-filled suggestions, candidate rejection, a merged entity, the
rules "one event per response" and "a `none` is not pushed again", and the suggestion datasets.

Tier-1 candidates and tier-2 and tier-3 suggestions are rows the tests write themselves (the plan's
"suggestions that already exist in tables"; no model is needed). Every test uses its own entity
type, so the Argilla datasets `std_review_<type>` of tests that run side by side never meet.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from p1_s13_world import Rest
from p2_s07_t01 import find_record, name_of
from p2_s07_world import (
    DECISION_MODEL,
    LLM_MODEL,
    MERGE,
    REL,
    RERANK_MODEL,
    RWorld,
    argilla_stack,
    bare_world,
    by_value,
    current_mapping,
    decision_question,
    drop_suggestion_datasets,
    events_of,
    label_of,
    names_of,
    numbered,
    plant_candidates,
    plant_entity,
    plant_merge_suggestion,
    plant_model,
    plant_relation_suggestion,
    plant_suggestion,
    pull_and_apply,
    push,
    ref_rows,
    remove_entities,
    review_answer,
    review_world,
    server_records,
    submit,
    suggestion_datasets_lock,
    value_ids,
)
from support.containers import PgServer, WorkDb

# --------------------------------------------------------------------------- T04 priority

P_AGREE = {0: 0.62, 1: 0.95, 2: 0.81}  # values whose tier-2 and tier-3 answers agree: probability
TIER_2_ONLY, TIER_3_ONLY = 3, 4
NO_OPINION = (5, 6)
SHOWN = 4  # the policy `k`: the number of candidates a record shows
CANDIDATES = 6  # more than k are planted, to see the cut


@contextlib.contextmanager
def priority_world(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    etype: str,
) -> Iterator[tuple[RWorld, Rest, list[int], list[int], list[int]]]:
    """7 values pushed with tier-1 candidates (the answer of value i is the second candidate for
    i in 0..4, so it is not rank 1), tier-2 and tier-3 suggestions as in the constants."""
    svc, rest = argilla_stack(request)
    with review_world(
        refdb, src_pg, work_db, tmp_path, svc, entity_type=etype, count=7, k=SHOWN
    ) as w:
        w.run_ok("--phase", "tier0")
        vids = value_ids(w)
        tag = w.prefix
        answers = [plant_entity(w, etype, f"{tag} answer {i}") for i in range(7)]
        fillers = [plant_entity(w, etype, f"{tag} filler {j}") for j in range(CANDIDATES - 1)]
        plant_model(w, DECISION_MODEL, "decision")
        plant_model(w, LLM_MODEL, "llm")
        for i, vid in enumerate(vids):
            plant_candidates(w, vid, [fillers[0], answers[i], *fillers[1:]])
        for i, prob in P_AGREE.items():  # tier 2 and tier 3 agree on entity and match type
            plant_suggestion(w, vids[i], 2, DECISION_MODEL, answers[i], "exact", prob)
            plant_suggestion(w, vids[i], 2, DECISION_MODEL, fillers[0], "exact", prob / 4)
            plant_suggestion(w, vids[i], 3, LLM_MODEL, answers[i], "exact", prob)
        i = TIER_2_ONLY  # one opinion, with the highest probability of all
        plant_suggestion(w, vids[i], 2, DECISION_MODEL, answers[i], "exact", 0.99)
        plant_suggestion(w, vids[i], 2, DECISION_MODEL, fillers[0], "exact", 0.01)
        plant_suggestion(
            w, vids[TIER_3_ONLY], 3, LLM_MODEL, answers[TIER_3_ONLY], "value_narrower", None
        )
        push(w, etype)
        yield w, rest, vids, answers, fillers


@pytest.mark.review
def test_P2_S07_T04_priority_one_when_tier_2_and_3_agree_by_probability_descending(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    etype = "industry"
    with priority_world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, vids, _, _):
        records = server_records(rest, f"std_review_{etype}")
        ordered = sorted(
            records, key=lambda r: r["inserted_at"]
        )  # stable: ties keep the server order
    sequence = [int(r["metadata"]["value_id"]) for r in ordered]
    priority = {int(r["metadata"]["value_id"]): str(r["metadata"].get("priority")) for r in records}
    expected = {vids[0]: "1", vids[1]: "1", vids[2]: "1", vids[3]: "2", vids[4]: "2",
                vids[5]: "3", vids[6]: "3"}  # fmt: skip
    assert priority == expected, f"metadata.priority {priority}, expected {expected}"
    by_probability = [vids[1], vids[2], vids[0]]  # 0.95, 0.81, 0.62
    assert sequence[:3] == by_probability, (
        f"the first three records are {sequence[:3]}, expected the agreeing values by probability "
        f"descending {by_probability}"
    )
    assert {*sequence[3:5]} == {vids[3], vids[4]} and {*sequence[5:]} == {vids[5], vids[6]}, (
        f"order after the agreeing values: {sequence[3:]}, expected the two single-opinion values "
        "(priority 2) and then the two without opinion (priority 3)"
    )


@pytest.mark.review
def test_P2_S07_X02_suggestions_prefill_choice_and_match_type_from_the_best_tier(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    etype = "field_of_study"
    with priority_world(request, refdb, src_pg, work_db, tmp_path, etype) as (
        w, rest, vids, answers, fillers,
    ):  # fmt: skip
        ds_id = rest.must_dataset(f"std_review_{etype}")["id"]
        question = {q["id"]: n for n, q in rest.questions(ds_id).items()}
        stored = by_value(rest.records(ds_id, "suggestions"))
        shown = {
            vid: label_of(stored[vid], "c", name_of(w, answers[i])) for i, vid in enumerate(vids)
        }
        rank_one = label_of(stored[vids[5]], "c", name_of(w, fillers[0]))
        got = {
            vid: {
                question[s["question_id"]]: (s["value"], s.get("agent")) for s in rec["suggestions"]
            }
            for vid, rec in stored.items()
        }
        shown_max = max(max(numbered(str(r["fields"]["candidates"]), "c")) for r in stored.values())
    # tier 3 wins over tier 2 (value 1), tier 2 over tier 1 (value 3), else tier 1 rank 1 (value 5)
    assert got[vids[1]].get("choice") == (shown[vids[1]], LLM_MODEL), f"value 1: {got[vids[1]]}"
    assert got[vids[1]].get("match_type") == ("exact", LLM_MODEL), f"value 1: {got[vids[1]]}"
    assert got[vids[TIER_3_ONLY]].get("match_type") == ("value_narrower", LLM_MODEL), (
        f"tier-3 only: {got[vids[TIER_3_ONLY]]}"
    )
    assert got[vids[TIER_2_ONLY]].get("choice") == (shown[vids[TIER_2_ONLY]], DECISION_MODEL), (
        f"tier-2 only: {got[vids[TIER_2_ONLY]]}"
    )
    assert got[vids[5]].get("choice") == (rank_one, RERANK_MODEL), f"no opinion: {got[vids[5]]}"
    assert rank_one == "c1", f"the tier-1 rank 1 is shown as {rank_one}"
    assert shown_max == SHOWN, f"records show up to c{shown_max}, expected the policy k = {SHOWN}"


# --------------------------------------------------------------------------- T05 rejection


@pytest.mark.review
def test_P2_S07_T05_reject_note_stores_a_rejection_and_the_candidate_leaves_tier_1(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    from standard.match.tier1 import retrieve

    etype = "language"
    svc, rest = argilla_stack(request)
    with review_world(refdb, src_pg, work_db, tmp_path, svc, entity_type=etype, count=1) as w:
        w.run_ok("--phase", "tier0")
        (vid,) = value_ids(w)
        tag = w.prefix
        # Names close to the value `<tag> v00 engnr` (trigram similarity far above 0.3).
        wrong = plant_entity(w, etype, f"{tag} v00 engineer")
        other = plant_entity(w, etype, f"{tag} v00 engineers")
        plant_candidates(w, vid, [wrong, other])
        row = w.rows(
            "SELECT norm_value, context, context_hash FROM work.observed_value WHERE value_id = %s",
            [vid],
        )[0]
        binding = {"binding_id": w.binding_id, "entity_type": etype}

        def tier_1_output() -> list[int]:
            with (
                psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref,
                psycopg.connect(work_db.admin_url(), autocommit=True) as work,
            ):
                found = retrieve(
                    ref, work, binding=binding, norm_value=row["norm_value"],
                    context=row["context"], policy={"trgm_threshold": None},
                )  # fmt: skip
            return [int(c["entity_id"]) for c in found]

        before = tier_1_output()
        assert {wrong, other} <= set(before), f"tier 1 finds {before}, expected {wrong} and {other}"

        push(w, etype)
        record = by_value(server_records(rest, f"std_review_{etype}"))[vid]
        label = label_of(record, "c", name_of(w, wrong))
        reviewer = rest.new_user()
        submit(rest, reviewer, record, review_answer("none", "none", note=f"reject:{label}"))
        pull_and_apply(w, etype)

        rejections = w.rows("SELECT * FROM work.candidate_rejection")
        after = tier_1_output()
    assert len(rejections) == 1, f"{len(rejections)} candidate_rejection rows, expected 1"
    got = rejections[0]
    assert (got["norm_value"], got["entity_type"], got["entity_id"], got["entity_version"]) == (
        row["norm_value"], etype, wrong, 1
    ), f"rejection row {dict(got)}"  # fmt: skip
    assert got["scope_binding_id"] == w.binding_id, f"scope binding {got['scope_binding_id']}"
    assert got["scope_context_hash"] == row["context_hash"], "the context hash of the value (#13)"
    event = w.rows(
        "SELECT action, actor FROM work.decision_event WHERE event_id = %s", [got["event_id"]]
    )
    assert [(e["action"], e["actor"]) for e in event] == [
        ("candidate.reject", reviewer["username"])
    ]
    assert wrong not in after, (
        f"the rejected candidate {wrong} is still in the tier-1 output {after}"
    )
    assert other in after, f"the other candidate {other} left the tier-1 output {after}"


# --------------------------------------------------------------------------- T06 merged entity


@pytest.mark.review
def test_P2_S07_T06_approve_for_an_entity_merged_in_the_meantime_is_stored_against_the_survivor(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    etype = "country"
    svc, rest = argilla_stack(request)
    with review_world(refdb, src_pg, work_db, tmp_path, svc, entity_type=etype, count=1) as w:
        w.run_ok("--phase", "tier0")
        (vid,) = value_ids(w)
        tag = w.prefix
        victim = plant_entity(w, etype, f"{tag} victim")
        survivor = plant_entity(w, etype, f"{tag} survivor")
        plant_candidates(w, vid, [victim])
        push(w, etype)
        record = by_value(server_records(rest, f"std_review_{etype}"))[vid]
        reviewer = rest.new_user()
        submit(rest, reviewer, record, review_answer(label_of(record, "c", name_of(w, victim))))
        # The merge happens between the push and the pull (the entity.merge handler is P3-S05).
        with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
            ref.execute(
                "UPDATE ref.entity SET status = 'merged', version = version + 1 "
                "WHERE entity_id = %s",
                [victim],
            )
            ref.execute(
                "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) "
                "VALUES (%s, %s, 0)",
                [victim, survivor],
            )
        resolved = ref_rows(w, "SELECT public_api.resolve(%s) AS r", [victim])[0]["r"]
        assert resolved == survivor, f"the setup is wrong: resolve({victim}) = {resolved}"
        pull_and_apply(w, etype)
        row = current_mapping(w, vid)
        norm = w.values[0]
        on_survivor = [n for n in names_of(w, survivor) if n["norm_name"] == norm]
        on_victim = [n for n in names_of(w, victim) if n["norm_name"] == norm]
    assert (row["state"], row["entity_id"], row["method"]) == ("resolved", survivor, "review"), (
        f"mapping {row['state']}/{row['entity_id']}/{row['method']}, expected the survivor "
        f"{survivor}, not the merged entity {victim}"
    )
    assert len(on_survivor) == 1 and not on_victim, (
        f"the alias is on the survivor: {len(on_survivor)}, on the merged entity: {len(on_victim)}"
    )


# --------------------------------------------------------------------------- X01 one event, none


@pytest.mark.review
def test_P2_S07_X01_no_duplicate_push_one_event_per_response_and_none_stays_out(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    etype = "seniority"
    ds = f"std_review_{etype}"
    svc, rest = argilla_stack(request)
    with review_world(refdb, src_pg, work_db, tmp_path, svc, entity_type=etype, count=3) as w:
        w.run_ok("--phase", "tier0")
        vids = value_ids(w)
        push(w, etype)
        push(w, etype)  # an item that is open is not pushed twice
        records = by_value(server_records(rest, ds))
        assert sorted(records) == sorted(vids), f"{len(records)} records after 2 pushes, expected 3"
        reviewer = rest.new_user()
        for vid, answer in zip(
            vids, [review_answer("none", "none"), review_answer("none", "none"),
                   review_answer("invalid", "none")], strict=True,
        ):  # fmt: skip
            submit(rest, reviewer, records[vid], answer)
        pull_and_apply(w, etype)
        pull_and_apply(w, etype)  # a second pull finds nothing new
        reviews = w.rows("SELECT * FROM work.decision_event WHERE action LIKE 'review.%'")
        states = [current_mapping(w, vid) for vid in vids]
        push(w, etype)  # no reference data changed: nothing to ask again
        again = server_records(rest, ds)
        items = w.rows("SELECT status FROM work.review_item WHERE dataset = %s", [ds])
    assert len(reviews) == 3, f"{len(reviews)} review events after 2 pulls, expected 3 (D29)"
    assert [(s["state"], s["reason"]) for s in states[:2]] == [("needs_review", "no_entity")] * 2
    assert states[2]["state"] == "invalid", f"invalid answer: state {states[2]['state']}"
    assert len(again) == 3, f"{len(again)} records after the third push: a `none` was pushed again"
    assert [i["status"] for i in items] == ["done"] * 3, f"review items {items}"


# --------------------------------------------------------------------------- X03 suggestions


@pytest.mark.review
def test_P2_S07_X03_reject_a_relation_and_accept_a_merge_suggestion_stores_the_decision_only(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with suggestion_datasets_lock():
        svc, rest = argilla_stack(request)
        drop_suggestion_datasets(rest)
        w = bare_world(refdb, work_db, tmp_path, svc)
        try:
            tag = w.prefix
            skill = plant_entity(w, "skill", f"{tag} skill rust")
            tech = plant_entity(w, "technology", f"{tag} tech cargo")
            one = plant_entity(w, "skill", f"{tag} skill golang")
            two = plant_entity(w, "skill", f"{tag} skill go lang")
            plant_relation_suggestion(w, skill, tech, "skill_technology", "skill_technology_name")
            plant_merge_suggestion(w, one, two)
            push(w, "relation_suggest")
            push(w, "merge_suggest")
            reviewer = rest.new_user()
            relation = find_record(server_records(rest, REL), name_of(w, skill), name_of(w, tech))
            merge = find_record(server_records(rest, MERGE), name_of(w, one), name_of(w, two))
            submit(rest, reviewer, relation, {decision_question(rest, REL): "reject"})
            submit(rest, reviewer, merge, {decision_question(rest, MERGE): "accept"})
            pull_and_apply(w, "relation_suggest", "merge_suggest")
            relations = ref_rows(
                w,
                "SELECT 1 FROM ref.entity_relation WHERE subject_id = %s OR object_id = %s",
                [skill, skill],
            )
            statuses = (
                w.rows("SELECT status FROM work.relation_suggestion"),
                w.rows("SELECT status FROM work.merge_suggestion"),
            )
            reviews = w.rows("SELECT subject_kind, actor, actor_type FROM work.decision_event "
                             "WHERE action LIKE 'review.%'")  # fmt: skip
            merged = events_of(w, "entity.merge")
            active = ref_rows(
                w, "SELECT status FROM ref.entity WHERE entity_id = ANY(%s)", [[one, two]]
            )
        finally:
            remove_entities(w)
    assert [s["status"] for s in statuses[0]] == ["rejected"], f"relation suggestion {statuses[0]}"
    assert not relations, "a rejected relation suggestion created an entity_relation"
    assert [s["status"] for s in statuses[1]] == ["accepted"], (
        f"merge suggestion {statuses[1]}: the accept is stored as the review decision"
    )
    assert not merged and [a["status"] for a in active] == ["active", "active"], (
        "the merge is executed by P3-S05, not by the review pull"
    )
    assert len(reviews) == 2 and {(r["actor"], r["actor_type"]) for r in reviews} == {
        (reviewer["username"], "human")
    }, f"review events {reviews}"
