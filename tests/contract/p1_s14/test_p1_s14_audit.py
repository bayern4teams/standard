"""P1-S14 contract tests T03, T04, T05 and the extras X03-X07 (20-phase-1.md P1-S14): `std audit
draw|pull|report|resume` and the pause of tier 0 (#118, #127), end to end on the real stack.

Every test runs `std` as a user does and reads `work.*` with its own SQL (D1). The reviewers answer
through the Argilla REST API (no browser: Chromium cannot start on the test server). The
Argilla-backed tests carry the marker `review`. The plan fixes no confirmation text, report format
or event column for the seed; the readings the tests lock are in evidence/P1-S14/progress.md.
"""

from __future__ import annotations

import random
import re
import subprocess
from decimal import Decimal
from math import ceil
from pathlib import Path

import pytest
from p1_s04_world import ACTOR, make_env, owner_args, owner_run
from p1_s06_world import out
from p1_s14_world import (
    RESUME_TEXT,
    TARGET,
    TYPE,
    VALUE_ID_BASE,
    WRONG_VERDICTS,
    argilla_stack,
    audit_world,
    cp_lower,
    cp_upper,
    current_resolved,
    dataset_records,
    draw,
    event_field,
    events,
    int_tokens,
    items,
    plant_audit,
    plant_pause,
    policy,
    prints_number,
    pull,
    record_value_ids,
    report,
    rows_of,
    status_words,
    submit_verdicts,
)
from support import gen
from support.cli import run_std
from support.containers import PgServer, WorkDb

REPO = Path(__file__).parents[3]


def check_items_are_tier0_approvals(rows: list[dict[str, object]]) -> None:
    for row in rows:
        assert row["entity_type"] == TYPE, row
        assert row["state"] == "resolved" and str(row["method"]).startswith("tier0."), row
        assert row["valid_to"] is None, f"the approval of an audit item is current: {row}"


# --------------------------------------------------------------------------- T03


@pytest.mark.review
def test_P1_S14_T03_draw_takes_5_percent_once_and_records_the_seed(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    _, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, request.getfixturevalue("argilla"),
                     resolved=1000) as w:  # fmt: skip
        w.run_ok()
        approvals = current_resolved(w)
        assert len(approvals) == 1000  # the test's own construction
        assert all(a["method"].startswith("tier0.") for a in approvals)
        assert policy(w)[-1]["audit_rate"] == Decimal("0.05")  # the seeded rate (D5)

        draw(w)
        rows = items(w)
        assert len(rows) == 50, f"{len(rows)} audit items, expected ceil(0.05 * 1000) = 50"
        assert len({r["mapping_id"] for r in rows}) == 50, "the items are distinct"
        assert len({r["value_id"] for r in rows}) == 50
        check_items_are_tier0_approvals(rows)
        assert all(r["verdict"] is None for r in rows), "no verdict before a review"

        samples = events(w, "audit.sample")
        assert len(samples) == 1, f"{len(samples)} audit.sample events after one draw"
        assert {r["draw_event"] for r in rows} == {samples[0]["event_id"]}
        seed = event_field(samples[0], "seed")
        assert isinstance(seed, int) and 0 <= seed < 2**64, (
            f"the seed (an 8-byte integer) is in the audit.sample event: {samples[0]}"
        )

        pushed = dataset_records(rest)  # the items are pushed to std_audit_<type>
        assert sorted(record_value_ids(pushed)) == sorted(r["value_id"] for r in rows)

        draw(w)  # no new approvals: nothing left to draw
        assert len(items(w)) == 50, "a second draw added audit items"
        assert len(dataset_records(rest)) == 50, "a second draw pushed records"
        assert len({r["mapping_id"] for r in items(w)}) == 50


@pytest.mark.review
def test_P1_S14_X03_sample_size_is_the_rounded_up_rate_and_the_selection_is_random(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    """201 approvals at 0.05 give 10.05, so 11 items (not 10: ceil, not round or floor). Choosing
    the 11 oldest or the 11 newest of 201 has a chance of 1 in 10**16 under a random sample."""
    argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, request.getfixturevalue("argilla"),
                     resolved=201) as w:  # fmt: skip
        w.run_ok()
        mapping_ids = [a["mapping_id"] for a in current_resolved(w)]
        draw(w)
        chosen = sorted(r["mapping_id"] for r in items(w))
        assert len(chosen) == ceil(Decimal("0.05") * 201) == 11, f"{len(chosen)} items"
        assert chosen != mapping_ids[:11], "the sample is the 11 oldest approvals: not random"
        assert chosen != mapping_ids[-11:], "the sample is the 11 newest approvals: not random"
        assert set(chosen) <= set(mapping_ids)


@pytest.mark.review
def test_P1_S14_X04_population_is_the_current_tier0_approvals_only(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    """20 values with one trusted entity, 5 ambiguous, 5 unresolved, the blank value (method
    `tier0.blank`), and one value approved by a person (method `review`, not tier 0): at audit rate
    1 the draw takes exactly the 20 tier-0 approvals."""
    argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, request.getfixturevalue("argilla"),
                     resolved=20, ambiguous=5, unresolved=5, audit_rate=1.0) as w:  # fmt: skip
        w.run_ok()
        tier0 = {a["mapping_id"] for a in current_resolved(w)}
        assert len(tier0) == 20
        manual = w.rows(
            "SELECT m.mapping_id, m.value_id, m.ref_fingerprint, m.event_id "
            "FROM work.value_mapping m JOIN work.observed_value v USING (value_id) "
            "WHERE v.binding_id = %s AND "
            "m.state = 'unresolved' AND m.valid_to IS NULL ORDER BY m.mapping_id LIMIT 1",
            [w.binding_id],
        )[0]
        with w.work() as conn:  # close the unresolved mapping, add an approval by a person
            conn.execute(
                "UPDATE work.value_mapping SET valid_to = now() WHERE mapping_id = %s",
                [manual["mapping_id"]],
            )
            conn.execute(
                "INSERT INTO work.value_mapping (value_id, state, entity_id, method, "
                "ref_fingerprint, event_id) VALUES (%s, 'resolved', %s, 'review', %s, %s)",
                [manual["value_id"], next(iter(w.entity_of.values())), manual["ref_fingerprint"],
                 manual["event_id"]],
            )  # fmt: skip
        assert len(current_resolved(w)) == 21

        draw(w)
        rows = items(w)
        assert {r["mapping_id"] for r in rows} == tier0, (
            "the population is the current approvals with method tier0.%, not the review one, "
            f"the blank value, or the ambiguous and unresolved values; items: {rows}"
        )
        assert all(r["verdict"] is None for r in rows)
        check_items_are_tier0_approvals(rows)


# --------------------------------------------------------------------------- T04


@pytest.mark.review
def test_P1_S14_T04_five_wrong_in_100_pause_tier0_until_the_owner_resumes(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path, rng: random.Random,
) -> None:  # fmt: skip
    """End to end: draw all 100 approvals (audit rate 1, so that 100 are audited), a reviewer
    answers through the Argilla REST API (5 wrong), `std audit pull` pauses tier 0, the next run
    sends would-be approvals to review, the owner (pseudo-TTY) resumes, approvals resume."""
    svc, rest = argilla_stack(request)
    print(f"P1-S14 T04 seed STD_TEST_SEED={gen.SEED}")
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=100, audit_rate=1.0,
                     offset_ids=True) as w:  # fmt: skip
        w.run_ok()
        draw(w)
        drawn = items(w)
        assert len(drawn) == 100, f"{len(drawn)} items at audit rate 1 on 100 approvals"
        value_ids = [r["value_id"] for r in drawn]
        assert min(value_ids) > VALUE_ID_BASE
        wrong = set(rng.sample(value_ids, 5))
        verdict_of = {v: rng.choice(WRONG_VERDICTS) if v in wrong else "correct" for v in value_ids}
        reviewer = submit_verdicts(rest, verdict_of)
        policy_before = policy(w)
        assert policy_before[-1]["tier0_paused"] is False

        pull(w)

        # The verdicts, one audit.result event each, the reviewer as the actor (human).
        rows = items(w)
        assert {r["value_id"]: r["verdict"] for r in rows} == verdict_of
        results = {e["event_id"]: e for e in events(w, "audit.result")}
        assert len(results) == 100, f"{len(results)} audit.result events, one per item"
        for r in rows:
            assert r["reviewer"] == reviewer["username"], r
            event = results.get(r["verdict_event"])
            assert event is not None, f"verdict_event {r['verdict_event']} is no audit.result event"
            assert (event["actor"], event["actor_type"]) == (reviewer["username"], "human")

        # The pause: a new policy version, one audit.pause event with the figures.
        policy_after = policy(w)
        assert len(policy_after) == len(policy_before) + 1, policy_after
        paused = policy_after[-1]
        assert paused["tier0_paused"] is True
        assert (paused["audit_rate"], paused["error_target"]) == (
            policy_before[-1]["audit_rate"], policy_before[-1]["error_target"])  # fmt: skip
        pauses = events(w, "audit.pause")
        assert len(pauses) == 1, f"{len(pauses)} audit.pause events"
        assert pauses[0]["actor_type"] == "rule" and pauses[0]["event_id"] == paused["event_id"]
        ev = pauses[0]["evidence"]
        assert (ev.get("n"), ev.get("x")) == (100, 5), f"evidence n, x: {ev}"
        assert abs(float(ev["lower"]) - cp_lower(5, 100)) < 1e-6, f"evidence lower: {ev}"
        assert float(ev["target"]) == TARGET, f"evidence target: {ev}"

        # The report of the wrong approvals: audit-reports/<type>-<date>.md, value and entity IDs.
        files = list((w.env.parent / "audit-reports").glob(f"{TYPE}-*.md"))
        assert len(files) == 1, f"audit-reports/{TYPE}-<date>.md files: {files}"
        assert re.fullmatch(rf"{TYPE}-\d{{4}}-\d{{2}}-\d{{2}}\.md", files[0].name), files[0].name
        listed = int_tokens(files[0].read_text(encoding="utf-8"))
        for r in rows:
            if r["value_id"] in wrong:
                assert r["value_id"] in listed, f"value ID {r['value_id']} not in the report"
                assert r["entity_id"] in listed, f"entity ID {r['entity_id']} not in the report"

        # The next run: would-be approvals wait for review (reason tier0_paused).
        batch1 = [f"{w.prefix} paused {i}" for i in range(4)]
        for norm in batch1:
            w.plant_entity([norm])
        w.add_source_values(batch1)
        w.run_ok()
        for norm in batch1:
            m = w.current()[norm]
            got = (m["state"], m["entity_id"], m["reason"])
            assert got == ("needs_review", None, "tier0_paused"), (norm, m)

        # Resume is owner-only: no terminal, no resume.
        r = run_std(owner_args("audit", "resume", "--type", TYPE), w.env)  # a pipe, no terminal
        assert r.returncode == 3 and "owner-only" in out(r), f"no TTY: {r.returncode} {out(r)}"
        assert len(policy(w)) == len(policy_after), "resume without a terminal changed the policy"
        code, text = owner_run(w.env, owner_args("audit", "resume", "--type", TYPE), RESUME_TEXT)
        assert code == 0, f"owner resume exited {code}:\n{text[-2000:]}"
        policy_resumed = policy(w)
        assert len(policy_resumed) == len(policy_after) + 1
        assert policy_resumed[-1]["tier0_paused"] is False
        resumes = events(w, "audit.resume")
        assert len(resumes) == 1, f"{len(resumes)} audit.resume events"
        assert (resumes[0]["actor"], resumes[0]["actor_type"]) == (ACTOR, "human")
        assert resumes[0]["event_id"] == policy_resumed[-1]["event_id"]

        # Approvals resume: the values that waited and a new batch are approved by tier 0.
        batch2 = [f"{w.prefix} resumed {i}" for i in range(4)]
        for norm in batch2:
            w.plant_entity([norm])
        w.add_source_values(batch2)
        w.run_ok()
        current = w.current()
        for norm in [*batch1, *batch2]:
            assert current[norm]["state"] == "resolved", (norm, current[norm])
            assert current[norm]["method"].startswith("tier0."), (norm, current[norm])


# --------------------------------------------------------------------------- T05


@pytest.mark.review
def test_P1_S14_T05_unsure_verdicts_are_not_counted_and_are_listed_separately(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path, rng: random.Random,
) -> None:  # fmt: skip
    """100 audited, 6 `unsure`, 1 wrong: n = 94, x = 1, so `not_yet_certified`. Counting the unsure
    ones as errors (n = 100, x = 7) would pause tier 0; counting them as audited gives n = 100."""
    svc, rest = argilla_stack(request)
    print(f"P1-S14 T05 seed STD_TEST_SEED={gen.SEED}")
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=100, audit_rate=1.0,
                     offset_ids=True) as w:  # fmt: skip
        w.run_ok()
        draw(w)
        value_ids = [r["value_id"] for r in items(w)]
        assert len(value_ids) == 100
        picked = rng.sample(value_ids, 7)
        unsure, wrong = set(picked[:6]), picked[6]
        verdict_of = {
            v: "unsure" if v in unsure else "wrong_entity" if v == wrong else "correct"
            for v in value_ids
        }
        submit_verdicts(rest, verdict_of)
        pull(w)

        assert sum(1 for r in items(w) if r["verdict"] == "unsure") == 6
        assert policy(w)[-1]["tier0_paused"] is False, "7 of 100 would pause; 1 of 94 must not"
        assert events(w, "audit.pause") == []

        text = report(w)
        assert 94 in int_tokens(text), f"the report does not state n = 94:\n{text}"
        lower, upper = cp_lower(1, 94), cp_upper(1, 94)
        assert prints_number(text, lower), f"lower(1, 94) = {lower:.6f}:\n{text}"
        assert prints_number(text, upper), f"upper(1, 94) = {upper:.6f}:\n{text}"
        assert status_words(text) == {"not_yet_certified"}, f"status words {status_words(text)}"
        listed = int_tokens(text)
        missing = sorted(unsure - listed)
        assert not missing, f"unsure value IDs {missing} are not listed:\n{text}"


# --------------------------------------------------------------------------- the report


@pytest.mark.parametrize(
    ("correct", "wrong", "expected"),
    [(95, 5, "paused"), (50, 0, "not_yet_certified"), (300, 0, "certified")],
)
def test_P1_S14_X05_report_prints_n_x_bounds_and_status_per_type(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path,
    correct: int, wrong: int, expected: str,
) -> None:  # fmt: skip
    """`std audit report --type T` over audit items in the tables of the plan (the plan's figures
    of T02): n, x, the two bounds (as a fraction with 4 decimals, or a percent) and the status."""
    n = correct + wrong
    with audit_world(refdb, src_pg, work_db, tmp_path, None, resolved=n) as w:
        w.run_ok()
        plant_audit(w, correct=correct, wrong=wrong)
        text = report(w)
        assert n in int_tokens(text), f"n = {n} not in the report:\n{text}"
        assert prints_number(text, cp_lower(wrong, n)), f"lower {cp_lower(wrong, n):.6f}:\n{text}"
        assert prints_number(text, cp_upper(wrong, n)), f"upper {cp_upper(wrong, n):.6f}:\n{text}"
        assert status_words(text) == {expected}, f"status words {status_words(text)}:\n{text}"


# --------------------------------------------------------------------------- pull and pause once


@pytest.mark.review
def test_P1_S14_X06_pull_twice_writes_each_result_and_the_pause_once(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=20, audit_rate=1.0) as w:
        w.run_ok()
        draw(w)
        value_ids = [r["value_id"] for r in items(w)]
        assert len(value_ids) == 20
        submit_verdicts(rest, dict.fromkeys(value_ids, "wrong_entity"))  # 20 of 20 are errors
        pull(w)
        assert len(events(w, "audit.result")) == 20
        assert len(events(w, "audit.pause")) == 1
        versions = len(policy(w))
        pull(w)
        assert len(events(w, "audit.result")) == 20, "a second pull wrote the results again"
        assert len(events(w, "audit.pause")) == 1, "a second pull paused again"
        assert len(policy(w)) == versions, "a second pull added a policy version"
        assert policy(w)[-1]["tier0_paused"] is True


# --------------------------------------------------------------------------- resume is owner-only


def test_P1_S14_X07_resume_needs_a_terminal_and_the_exact_text(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = make_env(tmp_path, refdb, work_db)
    plant_pause(work_db, True)
    paused = policy(work_db)
    assert paused[-1]["tier0_paused"] is True

    r = run_std(["audit", "resume", "--type", TYPE, *owner_args()], env)  # a pipe, no terminal
    assert r.returncode == 3, f"exit {r.returncode}:\n{out(r)}"
    assert "owner-only" in out(r), out(r)
    code, text = owner_run(
        env, owner_args("audit", "resume", "--type", TYPE), RESUME_TEXT, answer=f"{RESUME_TEXT}x"
    )
    assert code != 0, f"a wrong typed text resumed tier 0:\n{text[-2000:]}"
    assert policy(work_db) == paused, "the policy changed without the exact confirmation"
    assert rows_of(work_db, "SELECT 1 AS n FROM work.decision_event WHERE action = 'audit.resume'"
                   ) == [], "an audit.resume event without a resume"  # fmt: skip


def test_P1_S14_X08_audit_reports_are_git_ignored() -> None:
    """`audit-reports/<type>-<date>.md` is git-ignored (the plan): a `.gitignore` rule."""
    r = subprocess.run(
        ["git", "check-ignore", "-q", f"audit-reports/{TYPE}-2026-01-01.md"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, "audit-reports/ is not in .gitignore (git check-ignore exit 1)"
