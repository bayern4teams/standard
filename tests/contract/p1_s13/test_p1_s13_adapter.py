"""P1-S13 contract test T01 and the extras X01-X05: the Argilla adapter against the real stack of
docker/argilla/compose.yml (Argilla 2.8.0, marker `review`).

T01 pushes 50 audit records and reads the stored fields back through the Argilla REST API: they
must equal `html.escape(text, quote=True)` of the originals (computed here, L2). A reviewer
creates a response through the REST API as a second user; the adapter's pull must give that user's
name, ID and the server's timestamps. The extras check the dataset layout of the plan (names,
fields, `use_markdown=False`, questions and labels), the suggestions with agent attribution,
the 2,000-character cut and that only `submitted` responses are pulled.

The `argilla` fixture is requested in the test body (03 §2, 03 §9 style): a missing stack fails
the test, not the collection. Open choices are in evidence/P1-S13/progress.md.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from p1_s13_world import Rest, adapter, by_value_id, escaped, new_type, utc

AUDIT_LABELS = {"correct", "wrong_entity", "wrong_match_type", "invalid_value", "unsure"}
MATCH_TYPES = {"exact", "value_narrower", "value_broader", "related", "none"}  # D27
REVIEW_CHOICES = (
    {f"c{i}" for i in range(1, 21)}
    | {"other_entity", "none", "invalid", "ambiguous", "new_entity"}
)  # fmt: skip
SPECIAL = [
    "<b>",
    "&amp;",
    '"',
    "'",
    '<a href="x">',
    "a & b",
    "</p>",
    "ä ö ü ß",
    "日本語",
    "<>",
    "&",
]
CLOCK_SLACK = timedelta(seconds=60)


def make_text(rng: random.Random, tag: str) -> str:
    """A text of 20-120 characters with random HTML special characters (the oracle escapes it)."""
    parts = [tag] + [rng.choice(SPECIAL) for _ in range(rng.randint(3, 8))]
    rng.shuffle(parts)
    return " ".join(parts)


def audit_records(rng: random.Random, count: int) -> list[dict[str, Any]]:
    base = rng.randrange(10_000, 900_000)
    return [
        {
            "value_id": base + i,
            "batch": 7,
            "value": make_text(rng, f"value{i}"),
            "context": make_text(rng, f"context{i}"),
            "approved_entity": make_text(rng, f"entity{i}"),
        }
        for i in range(count)
    ]


def stack(request: pytest.FixtureRequest) -> tuple[Any, Rest]:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    return svc, rest


@pytest.mark.review
def test_P1_S13_T01_audit_push_pull_escaped_fields_and_reviewer_response(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    svc, rest = stack(request)
    etype = new_type()
    records = audit_records(rng, 50)
    ad = adapter(svc)
    name = ad.push_audit(etype, records)
    assert name == f"std_audit_{etype}", f"push_audit returned {name!r}"

    server = by_value_id(rest.records(rest.must_dataset(name)["id"]))
    assert len(server) == 50, f"{len(server)} records stored, 50 pushed"
    for rec in records:
        stored = server[str(rec["value_id"])]
        for field in ("value", "context", "approved_entity"):
            assert stored["fields"][field] == escaped(rec[field]), (
                f"value_id {rec['value_id']} field {field}: stored {stored['fields'][field]!r}, "
                f"expected {escaped(rec[field])!r}"
            )
        assert str(stored["metadata"].get("batch")) == "7", f"metadata.batch: {stored['metadata']}"

    # A response as a second user, through the REST API (the SDK Response has no timestamps).
    reviewer = rest.new_user()
    target = records[23]
    record_id = server[str(target["value_id"])]["id"]
    before = datetime.now(UTC)
    rest.submit(
        reviewer, record_id, {"verdict": "wrong_entity", "note": "checked by the second user"},
        "submitted",
    )  # fmt: skip
    after = datetime.now(UTC)

    pulled = ad.pull(name)
    assert len(pulled) == 1, f"pull gave {len(pulled)} responses, one was submitted: {pulled}"
    got = pulled[0]
    assert str(got["value_id"]) == str(target["value_id"]), f"pull: {got}"
    assert got["username"] == reviewer["username"], f"username {got['username']!r}"
    assert str(got["user_id"]) == reviewer["id"], f"user_id {got['user_id']!r}"
    assert got["status"] == "submitted", f"status {got['status']!r}"
    assert got["values"] == {"verdict": "wrong_entity", "note": "checked by the second user"}, got
    for key in ("inserted_at", "updated_at"):
        stamp = utc(got[key])
        assert before - CLOCK_SLACK <= stamp <= after + CLOCK_SLACK, (
            f"{key} {stamp} is not within {CLOCK_SLACK} of the submit ({before} .. {after})"
        )
    # The same timestamps as the server states them (the test's own read of the REST API).
    stored = rest.records(rest.must_dataset(name)["id"], "responses")
    responses = [r for rec in stored for r in rec.get("responses", [])]
    assert len(responses) == 1, f"the server holds {len(responses)} responses"
    for key in ("inserted_at", "updated_at"):
        assert abs(utc(got[key]) - utc(responses[0][key])) < timedelta(seconds=1), (
            f"{key}: pull {got[key]!r}, server {responses[0][key]!r}"
        )


@pytest.mark.review
def test_P1_S13_X01_audit_dataset_layout(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    svc, rest = stack(request)
    etype = new_type()
    name = adapter(svc).push_audit(etype, audit_records(rng, 2))
    assert name == f"std_audit_{etype}"
    ds_id = rest.must_dataset(name)["id"]  # in workspace STD_ARGILLA_WORKSPACE (checked by lookup)

    fields = rest.fields(ds_id)
    assert set(fields) == {"value", "context", "approved_entity"}, f"fields {sorted(fields)}"
    for fname, field in fields.items():
        assert field["settings"]["type"] == "text", f"{fname}: {field['settings']}"
        assert field["settings"]["use_markdown"] is False, f"{fname}: use_markdown is not False"

    questions = rest.questions(ds_id)
    assert set(questions) == {"verdict", "note"}, f"questions {sorted(questions)}"
    verdict = questions["verdict"]
    assert verdict["settings"]["type"] == "label_selection", verdict["settings"]
    assert {o["value"] for o in verdict["settings"]["options"]} == AUDIT_LABELS
    assert verdict["required"] is True, "verdict must be required"
    assert questions["note"]["settings"]["type"] == "text", questions["note"]["settings"]
    assert questions["note"]["required"] is False, "note is optional"


def review_records(rng: random.Random, count: int) -> list[dict[str, Any]]:
    base = rng.randrange(10_000, 900_000)
    return [
        {
            "value_id": base + i,
            "batch": 3,
            "value": make_text(rng, f"value{i}"),
            "context": make_text(rng, f"context{i}"),
            "candidates": [make_text(rng, f"cand{i}x{j}") for j in range(1, 21)],
            "ai_opinions": make_text(rng, f"opinion{i}"),
        }
        for i in range(count)
    ]


@pytest.mark.review
def test_P1_S13_X02_review_dataset_layout_and_numbered_candidates(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    svc, rest = stack(request)
    etype = new_type()
    records = review_records(rng, 3)
    name = adapter(svc).push_review(etype, records)
    assert name == f"std_review_{etype}"
    ds_id = rest.must_dataset(name)["id"]

    fields = rest.fields(ds_id)
    assert set(fields) == {"value", "context", "candidates", "ai_opinions"}, sorted(fields)
    for fname, field in fields.items():
        assert field["settings"]["type"] == "text", f"{fname}: {field['settings']}"
        assert field["settings"]["use_markdown"] is False, f"{fname}: use_markdown is not False"

    questions = rest.questions(ds_id)
    assert set(questions) == {
        "choice", "match_type", "other_entity_id", "alias_scope", "note"
    }, sorted(questions)  # fmt: skip
    expected = {
        "choice": REVIEW_CHOICES,
        "match_type": MATCH_TYPES,
        "alias_scope": {"binding", "global"},
    }
    for qname, labels in expected.items():
        q = questions[qname]
        assert q["settings"]["type"] == "label_selection", f"{qname}: {q['settings']}"
        assert {o["value"] for o in q["settings"]["options"]} == labels, f"{qname} labels"
        assert q["required"] is True, f"{qname} must be required"
    for qname in ("other_entity_id", "note"):
        assert questions[qname]["settings"]["type"] == "text", f"{qname}"
        assert questions[qname]["required"] is False, f"{qname} is optional"

    server = by_value_id(rest.records(ds_id))
    for rec in records:
        stored = server[str(rec["value_id"])]["fields"]
        assert stored["value"] == escaped(rec["value"])
        assert stored["context"] == escaped(rec["context"])
        assert stored["ai_opinions"] == escaped(rec["ai_opinions"])
        text = stored["candidates"]
        for i, cand in enumerate(rec["candidates"], 1):
            assert escaped(cand) in text, f"value_id {rec['value_id']}: candidate c{i} missing"
            assert f"c{i}" in text, f"value_id {rec['value_id']}: label c{i} missing"
        assert text.index("c1") < text.index("c20"), "candidates are numbered in order c1 .. c20"


@pytest.mark.review
def test_P1_S13_X03_suggestions_carry_the_agent(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    svc, rest = stack(request)
    etype = new_type()
    suggestion = {"choice": "c4", "match_type": "value_narrower", "alias_scope": "global"}
    records = review_records(rng, 4)
    for rec in records:
        rec["suggestions"] = dict(suggestion)
    name = adapter(svc).push_review(etype, records, agent="test-model-key")
    ds_id = rest.must_dataset(name)["id"]
    by_id = {q["id"]: n for n, q in rest.questions(ds_id).items()}
    stored = rest.records(ds_id, "suggestions")
    assert len(stored) == 4
    for rec in stored:
        got = {by_id[s["question_id"]]: (s["value"], s.get("agent")) for s in rec["suggestions"]}
        assert got == {q: (v, "test-model-key") for q, v in suggestion.items()}, (
            f"record {rec['metadata']}: suggestions {got}"
        )


@pytest.mark.review
def test_P1_S13_X04_long_values_are_cut_at_2000_characters_and_the_length_is_noted(
    request: pytest.FixtureRequest,
) -> None:
    svc, rest = stack(request)
    name = adapter(svc).push_audit(
        new_type(),
        [{"value_id": 1, "batch": 1, "value": "a" * 5000, "context": "c", "approved_entity": "e"}],
    )
    rec = rest.records(rest.must_dataset(name)["id"])[0]
    stored = rec["fields"]["value"]
    assert "a" * 2000 in stored and "a" * 2001 not in stored, (
        f"stored value is {len(stored)} characters; the cut is at 2,000 'a' characters"
    )
    assert "5000" in stored or "5000" in str(rec["metadata"]), (
        f"the full length 5000 is not noted (field tail {stored[-80:]!r}, "
        f"metadata {rec['metadata']})"
    )


@pytest.mark.review
def test_P1_S13_X05_pull_returns_only_submitted_responses_with_their_own_user(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    svc, rest = stack(request)
    etype = new_type()
    records = audit_records(rng, 3)
    ad = adapter(svc)
    name = ad.push_audit(etype, records)
    server = by_value_id(rest.records(rest.must_dataset(name)["id"]))
    one, two = rest.new_user(), rest.new_user()
    rid = [server[str(r["value_id"])]["id"] for r in records]
    rest.submit(one, rid[0], {"verdict": "correct"}, "submitted")
    rest.submit(two, rid[0], {"verdict": "unsure"}, "submitted")  # the same record, another user
    rest.submit(one, rid[1], {"verdict": "invalid_value"}, "draft")  # not submitted: not pulled
    pulled = ad.pull(name)
    seen = sorted((str(p["value_id"]), p["username"], p["values"]["verdict"]) for p in pulled)
    want = sorted(
        [
            (str(records[0]["value_id"]), one["username"], "correct"),
            (str(records[0]["value_id"]), two["username"], "unsure"),
        ]
    )
    assert seen == want, f"pull gave {seen}, expected only the two submitted responses {want}"
    assert {p["status"] for p in pulled} == {"submitted"}
