"""P2-S07 fix round 1: tests X04 to X08 for the red-team findings F1 to F5
(evidence/P2-S07/REDTEAM.md; 30-phase-2.md P2-S07), marker `review`. Each is a probe of the red
team (evidence/P2-S07/redteam/test_rt_p2s07.py) turned into assertions. Real Postgres, real
Argilla, real `std` command; no model.

Oracles (L2), none read from the code under test:

- X04 (F1): D29 and the plan, "each response becomes exactly one event": N planted responses give
  N `review.approve` events, one `entity.propose` per `new_entity` response and one `alias.add` per
  `exact` choice, however many pulls run at the same time. The counts come from the planted answers.
- X05 (F2): the plan's `new_entity` row gives the new entity "the value's display name as a trusted
  `common` name"; the names of a record's candidates are lines of the `candidates` field
  (`p2_s07_world` docstring, P1-S13 schema), so a name must be one line. The name rule is the
  whitespace collapse of the norm definition (10-phase-0.md, "NFKC + casefold + NFKC + whitespace
  collapse"): the stored name must hold the words of the display value and no control character
  (Unicode category Cc), and a later push with the new entity as a candidate must succeed.
- X06 (F3): plan row `choice = c<n>`: global "**and** the name is unique among the current trusted
  names of the type"; decision #120, playbook RT-RULE-08 ("Global alias for a non-unique name
  through review: stored as scoped, with the message"). Two global answers for one name in one
  pull: the first makes the name global, the second then finds it taken.
- X07 (F4): plan, "Accepting a relation suggestion adds the `entity_relation`";
  `ref.entity_relation` never holds `subject_id = object_id` (CHECK `entity_relation_check` of
  stdref 0001), so a relation whose two ends are one survivor cannot be applied. It must be refused
  at pull (the item stays open, the exit code is non-zero, the message names the suggestion and
  says how to fix it, J11), and `std events apply` must not stop at it (the outbox applies events
  in order).
- X08 (F5): the plan: "`other_entity` (with an ID that exists, resolved by `public_api.resolve`)".
  An answer that is no ID is a response that cannot be applied: "the others are committed" (the
  `pull` contract: the failed item stays open, the exit code is non-zero) and the later valid
  responses of the same pull are applied. No Python exception may reach the user.

NUL cannot be tested for F2: PostgreSQL text cannot hold U+0000, so no source value carries it.
"""

from __future__ import annotations

import contextlib
import time
import unicodedata
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psycopg
import pytest
from p2_s07_t01 import name_of
from p2_s07_world import (
    GLOBAL_BLOCKED,
    REL,
    RWorld,
    argilla_stack,
    bare_world,
    by_value,
    decision_question,
    drop_suggestion_datasets,
    event_text,
    events_of,
    label_of,
    plant_candidates,
    plant_entity,
    plant_relation_suggestion,
    push,
    ref_rows,
    remove_entities,
    review_answer,
    review_event_of,
    review_world,
    server_records,
    submit,
    suggestion_datasets_lock,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb


@contextlib.contextmanager
def world(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    etype: str,
) -> Iterator[tuple[RWorld, Any]]:
    """A world of one tier-0-unresolved value of the type; the Argilla REST client."""
    svc, rest = argilla_stack(request)
    with review_world(refdb, src_pg, work_db, tmp_path, svc, entity_type=etype, count=1) as w:
        w.run_ok("--tiers", "0")
        yield w, rest


def std(w: RWorld, *args: str) -> tuple[int, str]:
    r = run_std(list(args), w.env)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def pull(w: RWorld, kind: str) -> tuple[int, str]:
    return std(w, "review", "pull", "--type", kind)


def add_rows(w: RWorld, rows: list[tuple[str, str]]) -> None:
    """New source rows (value, country) and a tier-0 run, so that each is a decision unit."""
    with w.source() as conn, conn.cursor() as cur:
        cur.executemany("INSERT INTO public.t (v, country) VALUES (%s, %s)", rows)
    w.run_ok("--tiers", "0")


def vids_for(w: RWorld, display: str) -> list[int]:
    rows = w.rows(
        "SELECT value_id FROM work.observed_value WHERE binding_id = %s AND display_value = %s "
        "ORDER BY value_id",
        [w.binding_id, display],
    )
    return [int(r["value_id"]) for r in rows]


def mapping(w: RWorld, vid: int) -> tuple[Any, ...]:
    rows = w.rows(
        "SELECT * FROM work.value_mapping WHERE value_id = %s AND valid_to IS NULL", [vid]
    )
    assert len(rows) == 1, f"value {vid}: {len(rows)} current mapping rows"
    return (rows[0]["state"], rows[0]["entity_id"], rows[0]["method"], rows[0]["match_type"])


def count_events(w: RWorld, where: str, params: list[Any] | None = None) -> int:
    return int(
        w.scalar(f"SELECT count(*) AS n FROM work.decision_event WHERE {where}", params)  # noqa: S608
    )


def item_status(w: RWorld, vid: int) -> str:
    return str(
        w.rows("SELECT status FROM work.review_item WHERE value_id = %s", [vid])[0]["status"]
    )


def record_of(w: RWorld, rest: Any, etype: str, vid: int) -> dict[str, Any]:
    return by_value(server_records(rest, f"std_review_{etype}"))[vid]


def choose(w: RWorld, rest: Any, rev: Any, etype: str, vid: int, entity: int, **kw: Any) -> None:
    rec = record_of(w, rest, etype, vid)
    submit(rest, rev, rec, review_answer(label_of(rec, "c", name_of(w, entity)), **kw))


# --------------------------------------------------------------------------- X04 F1


@pytest.mark.review
def test_P2_S07_X04_concurrent_pulls_apply_each_response_once(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    """Three `std review pull` at the same time over 6 `new_entity` and 6 `exact` answers (F1):
    one `review.approve` per value, 6 `entity.propose`, 6 `alias.add`, 6 new entities in stdref."""
    etype, n = "skill", 6
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest):
        tag = w.prefix
        new_names = [f"{tag} new{i}" for i in range(n)]
        old_names = [f"{tag} old{i}" for i in range(n)]
        add_rows(w, [(v, "DE") for v in (*new_names, *old_names)])
        new_ids = [vids_for(w, v)[0] for v in new_names]
        old_ids = [vids_for(w, v)[0] for v in old_names]
        entity = {vid: plant_entity(w, etype, f"{tag} ent{i}") for i, vid in enumerate(old_ids)}
        for vid, eid in entity.items():
            plant_candidates(w, vid, [eid])
        push(w, etype)
        rev = rest.new_user()
        for vid in new_ids:
            submit(rest, rev, record_of(w, rest, etype, vid), review_answer("new_entity"))
        for vid, eid in entity.items():
            choose(w, rest, rev, etype, vid, eid)
        with ThreadPoolExecutor(3) as pool:
            results = [f.result() for f in [pool.submit(pull, w, etype) for _ in range(3)]]
        rc, text = std(w, "events", "apply")
        assert rc == 0, f"`std events apply` exited {rc}: {text}"
        per_value = {
            vid: count_events(w, "action = 'review.approve' AND subject_id = %s", [str(vid)])
            for vid in (*new_ids, *old_ids)
        }
        assert all(c == 1 for c in per_value.values()), (
            f"`review.approve` events per value {per_value}; D29: exactly one each "
            f"(pull results: {[(r[0], r[1][:200]) for r in results]})"
        )
        proposes = len(events_of(w, "entity.propose"))
        assert proposes == n, f"{proposes} `entity.propose` events for {n} `new_entity` answers"
        aliases = len(events_of(w, "alias.add"))
        assert aliases == n, f"{aliases} `alias.add` events for {n} `exact` answers"
        names = ref_rows(
            w,
            "SELECT entity_id FROM ref.entity_name WHERE entity_type = %s AND norm_name = ANY(%s) "
            "AND trusted AND valid_to IS NULL",
            [etype, new_names],
        )
        assert len(names) == n and len({r["entity_id"] for r in names}) == n, (
            f"stdref holds {len(names)} trusted names of {len({r['entity_id'] for r in names})} "
            f"entities for the {n} new values, expected {n} of {n}"
        )
        assert any(r[0] == 0 for r in results), (
            f"no pull exited 0: {[(r[0], r[1][:200]) for r in results]}"
        )


# --------------------------------------------------------------------------- X05 F2


@pytest.mark.review
def test_P2_S07_X05_new_entity_from_a_display_value_with_control_characters_has_a_valid_name(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    """New entities from `"x\\n"`, `"a\\nb"` and `"a\\tb"` (F2): the stored name has no control
    character, and a later push with these entities as candidates succeeds."""
    etype = "field_of_study"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest):
        tag = w.prefix
        displays = [f"{tag} trail\n", f"{tag} in\nner", f"{tag} tab\tinner"]
        add_rows(w, [(d, "DE") for d in displays])
        vids = [vids_for(w, d)[0] for d in displays]
        shown = {
            vid: w.scalar("SELECT display_value AS d FROM work.observed_value WHERE value_id = %s",
                          [vid])
            for vid in vids
        }  # fmt: skip
        assert all(shown[vid] == d for vid, d in zip(vids, displays, strict=True)), (
            f"precondition: the observed display values are {list(shown.values())!r}, "
            f"expected the raw values {displays!r}"
        )
        push(w, etype)
        rev = rest.new_user()
        for vid in vids:
            submit(rest, rev, record_of(w, rest, etype, vid), review_answer("new_entity"))
        rc, text = pull(w, etype)
        assert rc == 0, f"`std review pull` exited {rc}: {text}"
        rc, text = std(w, "events", "apply")
        assert rc == 0, f"`std events apply` exited {rc}: {text}"
        new_entities = []
        for vid, display in zip(vids, displays, strict=True):
            state, eid, *_ = mapping(w, vid)
            assert state == "resolved" and eid is not None, f"value {display!r}: {state}, {eid}"
            new_entities.append(eid)
            stored = ref_rows(
                w,
                "SELECT name FROM ref.entity_name WHERE entity_id = %s AND trusted "
                "AND valid_to IS NULL",
                [eid],
            )
            assert stored, f"entity {eid} of {display!r} has no trusted name"
            for row in stored:
                name = row["name"]
                control = [c for c in name if unicodedata.category(c) == "Cc"]
                assert not control and name.split() == display.split(), (
                    f"the name of the new entity for {display!r} is stored as {name!r}: control "
                    f"characters {control!r}; expected the same words on one line"
                )
        add_rows(w, [(f"{tag} victim", "DE")])
        victim = vids_for(w, f"{tag} victim")[0]
        plant_candidates(w, victim, new_entities)
        rc, text = std(w, "review", "push", "--type", etype)
        assert rc == 0, (
            f"`std review push --type {etype}` exited {rc} with the new entities as candidates "
            f"(the whole type is not pushed): {text}"
        )
        assert victim in by_value(server_records(rest, f"std_review_{etype}")), (
            f"the value {victim} is not in Argilla after the push: {text}"
        )


# --------------------------------------------------------------------------- X06 F3


@pytest.mark.review
def test_P2_S07_X06_two_global_aliases_for_one_name_in_one_pull_are_not_both_global(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    """Twin values (same text, countries DE and FR) answered `global` for two entities in one pull
    (F3): one alias is global, the other is scoped to its binding with "global blocked"."""
    etype = "industry"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest):
        tag = w.prefix
        twin = f"{tag} twin"
        add_rows(w, [(twin, "DE"), (twin, "FR")])
        de, fr = vids_for(w, twin)
        x, y = (plant_entity(w, etype, f"{tag} {n}") for n in ("x", "y"))
        plant_candidates(w, de, [x])
        plant_candidates(w, fr, [y])
        push(w, etype)
        rev = rest.new_user()
        choose(w, rest, rev, etype, de, x, scope="global")
        choose(w, rest, rev, etype, fr, y, scope="global")
        rc, text = pull(w, etype)
        assert rc == 0, f"`std review pull` exited {rc}: {text}"
        rc, text = std(w, "events", "apply")
        assert rc == 0, f"`std events apply` exited {rc}: {text}"
        owners = ref_rows(
            w,
            "SELECT entity_id, scope_binding_id FROM ref.entity_name WHERE norm_name = %s "
            "AND name_type = 'alias' AND trusted AND valid_to IS NULL AND entity_id = ANY(%s)",
            [twin, [x, y]],
        )
        assert len(owners) == 2, f"alias rows of {twin!r}: {owners}, expected one per entity"
        scopes = sorted(o["scope_binding_id"] is None for o in owners)
        assert scopes == [False, True], (
            f"alias rows {owners}: expected one global (scope NULL) and one scoped to the binding "
            "(#120: the name is global only while no other entity has it)"
        )
        blocked = [
            vid
            for vid, eid in ((de, x), (fr, y))
            if GLOBAL_BLOCKED
            in event_text(review_event_of(w, vid))
            + "".join(
                event_text(e) for e in events_of(w, "alias.add") if e["subject_id"] == str(eid)
            )
        ]
        assert len(blocked) == 1, (
            f"{len(blocked)} of the two twins carry {GLOBAL_BLOCKED!r} in their events, expected 1"
        )


# --------------------------------------------------------------------------- X07 F4


@pytest.mark.review
def test_P2_S07_X07_accepted_relation_with_one_survivor_is_refused_at_pull_and_the_outbox_runs(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    """Two accepted relation suggestions, one whose subject and object were both merged into one
    survivor (F4): it stays open with a message and a fix, the other is stored, and
    `std events apply` succeeds with nothing failed in the outbox."""
    with suggestion_datasets_lock():
        svc, rest = argilla_stack(request)
        drop_suggestion_datasets(rest)
        w = bare_world(refdb, work_db, tmp_path, svc)
        try:
            tag = w.prefix
            a = plant_entity(w, "skill", f"{tag} a skill")
            b = plant_entity(w, "technology", f"{tag} b tech")
            c = plant_entity(w, "skill", f"{tag} c skill")
            d = plant_entity(w, "technology", f"{tag} d tech")
            survivor = plant_entity(w, "technology", f"{tag} survivor")
            same = plant_relation_suggestion(w, a, b, "skill_technology", "skill_technology_name")
            fine = plant_relation_suggestion(w, c, d, "skill_technology", "skill_technology_name")
            rc, text = std(w, "review", "push", "--type", "relation_suggest")
            assert rc == 0, f"`std review push --type relation_suggest` exited {rc}: {text}"
            records = {int(r["metadata"]["value_id"]): r for r in server_records(rest, REL)}
            question = decision_question(rest, REL)
            with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
                ref.execute("UPDATE ref.entity SET status = 'merged' WHERE entity_id = ANY(%s)",
                            [[a, b]])  # fmt: skip
                for old in (a, b):
                    ref.execute(
                        "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) "
                        "VALUES (%s, %s, 0)",
                        [old, survivor],
                    )
            rev = rest.new_user()
            for sid in (same, fine):
                rest.submit(rev, records[sid]["id"], {question: "accept"}, "submitted")
            rc, text = pull(w, "relation_suggest")
            status = {
                sid: w.rows(
                    "SELECT status FROM work.relation_suggestion WHERE suggestion_id = %s", [sid]
                )[0]["status"]
                for sid in (same, fine)
            }
            assert status == {same: "open", fine: "accepted"}, (
                f"statuses {status}: the relation whose ends are one survivor must stay open, "
                f"the other is accepted (pull exit {rc}: {text})"
            )
            assert rc == 1 and f"suggestion {same}" in text and "Fix:" in text, (
                f"pull exit {rc}, expected 1 with a message that names `suggestion {same}` and a "
                f"`Fix:` hint (J11): {text}"
            )
            added = [e["payload"]["subject_id"] for e in events_of(w, "relation.add")]
            assert added == [c], f"`relation.add` events for subjects {added}, expected [{c}]"
            rc, text = std(w, "events", "apply")
            assert rc == 0, f"`std events apply` exited {rc}: {text}"
            failed = w.scalar(
                "SELECT count(*) AS n FROM work.outbox_state WHERE last_error IS NOT NULL"
            )
            assert failed == 0, f"{failed} outbox events have a last_error: {text}"
            related = ref_rows(
                w,
                "SELECT 1 FROM ref.entity_relation WHERE subject_id = %s AND object_id = %s",
                [c, d],
            )
            assert related, f"the relation {c} -> {d} is not in ref.entity_relation: {text}"
        finally:
            remove_entities(w)
            drop_suggestion_datasets(rest)


# --------------------------------------------------------------------------- X08 F5


@pytest.mark.review
def test_P2_S07_X08_an_other_entity_id_that_is_no_id_is_refused_and_later_responses_apply(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    """`other_entity` with "²" and "①" (digits `str.isdigit` accepts but `int` does not), none,
    a negative number and 30 digits (F5), answered before a valid response: each poison item stays
    open with its message, no Python exception reaches the user, the valid response is applied."""
    etype = "language"
    poison = {"sup": "²", "circ": "①", "empty": None, "neg": "-7", "big": "9" * 30}
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest):
        tag = w.prefix
        add_rows(w, [(f"{tag} {n}", "DE") for n in (*poison, "after")])
        vids = {n: vids_for(w, f"{tag} {n}")[0] for n in (*poison, "after")}
        good = plant_entity(w, etype, f"{tag} ent after")
        plant_candidates(w, vids["after"], [good])
        push(w, etype)
        rev = rest.new_user()
        for n, other in poison.items():
            submit(
                rest, rev, record_of(w, rest, etype, vids[n]),
                review_answer("other_entity", other=other),
            )  # fmt: skip
        time.sleep(1.1)  # the valid response is the last by `inserted_at`
        choose(w, rest, rev, etype, vids["after"], good)
        rc, text = pull(w, etype)
        assert "ValueError" not in text and "Traceback" not in text, (
            f"a Python exception reached the user: {text}"
        )
        assert mapping(w, vids["after"])[:2] == ("resolved", good), (
            f"the valid response after the poison ones is {mapping(w, vids['after'])}, expected "
            f"resolved to entity {good} (pull exit {rc}: {text})"
        )
        assert rc == 1, f"pull exit {rc}, expected 1: the poison items are not applied: {text}"
        for n in poison:
            vid = vids[n]
            assert item_status(w, vid) == "open" and mapping(w, vid)[0] == "unresolved", (
                f"{n} ({poison[n]!r}): item {item_status(w, vid)}, mapping {mapping(w, vid)}, "
                "expected the item open and the value unresolved"
            )
            assert count_events(w, "subject_id = %s AND action LIKE 'review.%%'", [str(vid)]) == 0
            assert f"value {vid}" in text, (
                f"{n} ({poison[n]!r}): the pull output names no `value {vid}`: {text}"
            )
