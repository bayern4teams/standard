"""P3-S06 contract tests T01 to T03 (40-phase-3.md P3-S06, splits; D33, #18): `std entity split
--entity A --into-new N --reason R` (owner-only), the mappings of A that become `needs_review` with
the new entities as candidates and none reassigned, the reviewer's assignments through the Argilla
REST API (T02, marker `review`), and the public views of a split entity.

The world is `p3_s06_world.split_world`: a seeded CIP release (one `field_of_study` entity per
concept) with values and current mappings planted, and four names and two concepts of A to choose
from. Outcomes are read with the test's own SQL and REST calls (D1); expected values come from the
plan and the planted input (L2). The prompts of the command are not in the plan: the surface the
tests use is in the docstring of `p3_s06_world.py` and evidence/P3-S06/progress.md.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from contract.p1_s13.p1_s13_world import Rest, escaped
from contract.p3_s04.p3_s04_world import add_argilla, events_apply, rows
from contract.p3_s05.p3_s05_world import (
    AFFECTED_A,
    CONTROL,
    entity_row,
    history,
    redirect_of,
    resolve,
)
from p3_s06_world import (
    DATASET,
    TWO,
    candidate_ids,
    current,
    new_entities,
    split_events,
    split_ok,
    split_world,
    with_names,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

REVIEW_ACTIONS = ("review.approve", "review.reject")


def test_P3_S06_T01_split_makes_the_mappings_of_a_needs_review_with_the_new_entities_as_candidates(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with split_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        before = {label: history(w, label) for label in w.v}
        for label in AFFECTED_A:
            now = current(w, label)
            assert [(r["entity_id"], r["state"]) for r in now] == [(a, "resolved")], (
                f"planted value {label}: {now}"
            )
        assert not new_entities(w, a), "A has entity_split rows before the split"

        split_ok(w, a, TWO)

        (event,) = split_events(w)
        a1, a2 = new_entities(w, a)
        assert a not in (a1, a2) and a1 != a2, f"the new entities {(a1, a2)} of {a}"
        for label in AFFECTED_A:
            found = current(w, label)
            assert len(found) == 1, f"value {label}: {len(found)} current mapping rows: {found}"
            (row,) = found
            # Every current mapping to A is now needs_review, method propagation, reason
            # entity_split, with the split event.
            assert (row["state"], row["method"], row["reason"]) == (
                "needs_review",
                "propagation",
                "entity_split",
            ), f"value {label}: {row}"
            assert row["event_id"] == event["event_id"], (
                f"value {label}: the mapping has event {row['event_id']}, the split event is "
                f"{event['event_id']}"
            )
            # The candidates are exactly the new entities.
            assert sorted(candidate_ids(row)) == sorted([a1, a2]), (
                f"value {label}: candidates {row['candidates']}, expected exactly {[a1, a2]}"
            )

        # No value is reassigned: 0 mappings, current or closed, point to A1 or A2.
        pointing = rows(
            w.work_url,
            "SELECT count(*) FROM work.value_mapping WHERE entity_id = ANY(%s)",
            ([a1, a2],),
        )
        assert pointing == [(0,)], f"{pointing} mappings point to the new entities before review"

        # Mappings of other entities or of no entity are not touched.
        for label in (*CONTROL, "x1"):
            assert history(w, label) == before[label], f"value {label} changed"


@pytest.mark.review
def test_P3_S06_T02_the_reviewer_assigns_each_value_and_each_has_its_own_review_approve_event(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    rest = Rest(request.getfixturevalue("argilla"))
    rest.wait_ready()
    drop_dataset(rest)
    try:
        with split_world(refdb, work_db, tmp_path) as w:
            add_argilla(w.env, request.getfixturevalue("argilla"))
            a = w.e["A"]
            split_ok(w, a, TWO)
            a1, a2 = new_entities(w, a)
            first = with_names(w, [a1, a2], TWO[0][0])  # the new entity that took the first picks
            second = with_names(w, [a1, a2], TWO[1][0])

            pushed = run_std(["review", "push", "--type", "field_of_study"], w.env)
            assert pushed.returncode == 0, (
                f"`std review push` exited {pushed.returncode}:\n{(pushed.stdout or '')[-1500:]}"
                f"{(pushed.stderr or '')[-1500:]}"
            )
            records = {
                int(r["metadata"]["value_id"]): r
                for r in rest.records(rest.must_dataset(DATASET)["id"])
            }
            wanted = {"a1": first, "a2": second, "a3": first}
            reviewer = rest.new_user()
            for label, target in wanted.items():
                record = records.get(w.v[label])
                assert record is not None, (
                    f"no record of value {label} ({w.v[label]}) in {DATASET}: {sorted(records)}"
                )
                names = TWO[0][0] if target == first else TWO[1][0]
                # The record offers exactly the two new entities as candidates (not A).
                assert len(candidate_lines(record)) == 2, (
                    f"value {label}: candidate lines {candidate_lines(record)}"
                )
                choice = candidate_label(record, names)
                rest.submit(
                    reviewer,
                    record["id"],
                    {"choice": choice, "match_type": "exact", "alias_scope": "binding"},
                    "submitted",
                )

            pulled = run_std(["review", "pull", "--type", "field_of_study"], w.env)
            assert pulled.returncode == 0, (
                f"`std review pull` exited {pulled.returncode}:\n{(pulled.stdout or '')[-1500:]}"
                f"{(pulled.stderr or '')[-1500:]}"
            )
            events_apply(w.env)

            seen: set[int] = set()
            for label, target in wanted.items():
                (row,) = current(w, label)
                assert (row["state"], row["entity_id"]) == ("resolved", target), (
                    f"value {label}: mapping {row}, expected resolved to {target}"
                )
                found = rows(
                    w.work_url,
                    "SELECT event_id, action, actor, actor_type FROM work.decision_event "
                    "WHERE subject_kind = 'value' AND subject_id = %s AND action = ANY(%s) "
                    "ORDER BY event_id",
                    (str(w.v[label]), list(REVIEW_ACTIONS)),
                )
                assert len(found) == 1, f"value {label}: {len(found)} review events: {found}"
                assert (found[0][1], found[0][2], found[0][3]) == (
                    "review.approve",
                    reviewer["username"],
                    "human",
                ), f"value {label}: {found}"
                assert found[0][0] not in seen, f"value {label} shares its review event"
                seen.add(found[0][0])
            left = rows(
                w.work_url,
                "SELECT count(*) FROM work.value_mapping WHERE entity_id = %s AND valid_to IS NULL",
                (a,),
            )
            assert left == [(0,)], f"{left} current mappings still point to A"
    finally:
        drop_dataset(rest)


def test_P3_S06_T03_the_public_views_show_a_as_split_with_no_redirect_and_resolve_a_to_a(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with split_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        assert entity_row(w, a)[0] == "active"
        split_ok(w, a, TWO)

        assert entity_row(w, a)[0] == "split", f"A has status {entity_row(w, a)[0]!r}"
        assert not redirect_of(w, a), f"A has a redirect: {redirect_of(w, a)}"
        assert resolve(w, a) == a, f"public_api.resolve(A) = {resolve(w, a)}, expected A ({a})"
        view = rows(
            w.ref_url,
            "SELECT current_entity_id, status FROM public_api.entity WHERE entity_id = %s",
            (a,),
        )
        assert view == [(a, "split")], f"public_api.entity row of A: {view}"
        redirects = rows(
            w.ref_url, "SELECT count(*) FROM public_api.redirect WHERE old_entity_id = %s", (a,)
        )
        assert redirects == [(0,)], f"public_api.redirect rows of A: {redirects}"
        for new in new_entities(w, a):  # the new entities do not redirect either
            assert not redirect_of(w, new) and resolve(w, new) == new


# --------------------------------------------------------------------------- the review dataset


def drop_dataset(rest: Rest) -> None:
    """The dataset name is fixed by the type: remove the one of an earlier test (its own data)."""
    ds = rest.dataset(DATASET)
    if ds is not None:
        rest.ok("DELETE", f"/api/v1/datasets/{ds['id']}")


def candidate_lines(record: dict[str, Any]) -> list[str]:
    """The lines `c<n>: <text>` of the fields of a record."""
    return [
        m.group(0)
        for text in record["fields"].values()
        for m in re.finditer(r"^c\d+:.*$", str(text), re.M)
    ]


def candidate_label(record: dict[str, Any], names: list[str]) -> str:
    """The label `c<n>` of the candidate line that holds one of the `names`."""
    found = [
        line.split(":", 1)[0]
        for line in candidate_lines(record)
        if any(escaped(n) in line for n in names)
    ]
    assert len(found) == 1, (
        f"{len(found)} candidate lines hold one of {names}: {candidate_lines(record)}"
    )
    return found[0]
