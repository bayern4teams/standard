"""The world of T01 and T02 (30-phase-2.md P2-S07): 30 job-title values pushed to the review queue,
answered by one reviewer through the Argilla REST API, pulled; two relation suggestions accepted.
Both tests start from the same state ("after T01"), so one function builds it.

The 30 values (`KINDS`): 10 `exact` with binding scope (two of them answered as `other_entity`
with the entity's ID), 5 `exact` with global scope (3 whose name no other entity has as a
trusted name, 2 whose name a decoy entity has), 5 `none`, 5 `invalid`, 5 `new_entity` with an
occupation, a seniority and a job function (3 with match type `value_narrower`, 2 with `exact`).
Two relation suggestions: `skill_technology` and CIP -> ISCED-F `parent`.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from p1_s06_world import World
from p1_s13_world import Rest
from p2_s07_world import (
    REL,
    RWorld,
    argilla_stack,
    by_value,
    decision_question,
    drop_suggestion_datasets,
    label_of,
    labels,
    plant_candidates,
    plant_entity,
    plant_relation_suggestion,
    pull_and_apply,
    push,
    review_answer,
    review_world,
    server_records,
    submit,
    suggestion_datasets_lock,
    value_ids,
)
from support.containers import PgServer, WorkDb

JOB = "job_title"
DATASET = f"std_review_{JOB}"
KINDS = ["binding"] * 10 + ["global"] * 5 + ["none"] * 5 + ["invalid"] * 5 + ["new"] * 5
OTHER_ENTITY = (0, 1)  # answered as `other_entity` + the ID: not among the candidates
UNIQUE_GLOBAL = (10, 11, 12)
BLOCKED_GLOBAL = (13, 14)  # a decoy entity has the same trusted name
NEW_MATCH = {
    25: "value_narrower",
    26: "value_narrower",
    27: "value_narrower",
    28: "exact",
    29: "exact",
}
JOB_QUESTIONS = {"occupation", "seniority", "job_function"}


@dataclass
class T01:
    w: RWorld
    rest: Rest
    reviewer: dict[str, str]
    vids: list[int]
    target: dict[int, int]  # value index -> the entity the reviewer chose (kinds binding, global)
    occupation: dict[int, int]  # value index -> the occupation chosen for a new entity
    seniority: int
    function: int
    decoy: dict[int, int]
    skill_technology: tuple[int, int]
    cip_isced: tuple[int, int]
    pull_output: str
    argilla_records: dict[int, dict[str, Any]]  # value_id -> the record with its responses


def name_of(w: World, entity_id: int) -> str:
    from p2_s07_world import names_of

    return str(names_of(w, entity_id)[0]["name"])


def find_record(records: list[dict[str, Any]], *needles: str) -> dict[str, Any]:
    """The one record whose fields hold every needle as text."""
    from p1_s13_world import escaped

    found = [
        r
        for r in records
        if all(escaped(n) in " ".join(str(v) for v in r["fields"].values()) for n in needles)
    ]
    assert len(found) == 1, f"{len(found)} records show {needles}, expected 1"
    return found[0]


@contextlib.contextmanager
def t01_world(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> Iterator[T01]:
    with suggestion_datasets_lock():
        svc, rest = argilla_stack(request)
        drop_suggestion_datasets(rest)
        with review_world(refdb, src_pg, work_db, tmp_path, svc, entity_type=JOB, count=30) as w:
            w.run_ok("--phase", "tier0")
            vids = value_ids(w)
            tag = w.prefix
            filler = [plant_entity(w, JOB, f"{tag} filler {n}") for n in (1, 2)]
            target = {
                i: plant_entity(w, JOB, f"{tag} target {i:02d} title")
                for i, kind in enumerate(KINDS)
                if kind in ("binding", "global")
            }
            occupation = {
                i: plant_entity(w, "occupation", f"{w.values[i].removesuffix('engnr')}engineer")
                for i in NEW_MATCH
            }
            seniority = plant_entity(w, "seniority", f"{tag} senior")
            function = plant_entity(w, "job_function", f"{tag} engineering")
            for i, vid in enumerate(vids):
                shown = [filler[0], filler[1]]
                if i in target and i not in OTHER_ENTITY:
                    shown.insert(1, target[i])
                plant_candidates(w, vid, shown)
            skill = plant_entity(w, "skill", f"{tag} skill sql")
            tech = plant_entity(w, "technology", f"{tag} tech postgres")
            cip = plant_entity(w, "field_of_study", f"{tag} cip computer science")
            isced = plant_entity(w, "field_of_study", f"{tag} isced software")
            plant_relation_suggestion(w, skill, tech, "skill_technology", "skill_technology_name")
            plant_relation_suggestion(w, cip, isced, "parent", "statcan_cip_iscedf")

            push(w, JOB)
            push(w, "relation_suggest")
            records = by_value(server_records(rest, DATASET))
            questions = labels(rest, DATASET)
            assert set(questions) >= JOB_QUESTIONS, (
                f"{DATASET} lacks the job-title questions {sorted(JOB_QUESTIONS - set(questions))}"
                f"; it has {sorted(questions)}"
            )
            for question, name in (
                ("seniority", f"{tag} senior"),
                ("job_function", f"{tag} engineering"),
            ):
                assert name in questions[question] and "none" in questions[question], (
                    f"{question} labels {sorted(questions[question])}: expected the approved names "
                    f"(here {name!r}) and `none`"
                )
            # The names are what the reviewer sees: a decoy for the global names is planted after
            # the push, so the uniqueness is judged when the response is pulled (the plan: "the
            # current trusted names").
            decoy = {i: plant_entity(w, JOB, w.values[i]) for i in BLOCKED_GLOBAL}

            reviewer = rest.new_user()
            for i, vid in enumerate(vids):
                record, kind = records[vid], KINDS[i]
                if kind in ("binding", "global"):
                    scope = "global" if kind == "global" else "binding"
                    if i in OTHER_ENTITY:
                        answer = review_answer("other_entity", scope=scope, other=str(target[i]),
                                               job={})  # fmt: skip
                    else:
                        choice = label_of(record, "c", name_of(w, target[i]))
                        answer = review_answer(choice, scope=scope, job={})
                elif kind == "none":
                    answer = review_answer("none", "none", job={})
                elif kind == "invalid":
                    answer = review_answer("invalid", "none", job={})
                else:
                    job = {
                        "occupation": label_of(record, "o", name_of(w, occupation[i])),
                        "seniority": f"{tag} senior",
                        "job_function": f"{tag} engineering",
                    }
                    answer = review_answer("new_entity", NEW_MATCH[i], job=job)
                submit(rest, reviewer, record, answer)

            suggestions = server_records(rest, REL)
            decision = decision_question(rest, REL)
            for subject, obj in ((skill, tech), (cip, isced)):
                record = find_record(suggestions, name_of(w, subject), name_of(w, obj))
                submit(rest, reviewer, record, {decision: "accept"})

            printed = pull_and_apply(w, JOB, "relation_suggest")
            yield T01(
                w, rest, reviewer, vids, target, occupation, seniority, function, decoy,
                (skill, tech), (cip, isced), printed,
                by_value(server_records(rest, DATASET, "responses")),
            )  # fmt: skip
