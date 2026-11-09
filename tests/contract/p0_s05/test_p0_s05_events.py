"""P0-S05 contract tests T01, T02, T04, T05: decision events and the outbox, through the Python API
of `standard.events` (10-phase-0.md P0-S05; design.md D20a, D35).

These are the M tests. `record`, `allocate_entity_ids`, `apply_pending` and `register_handler` have
no CLI of their own, so the tests call them and check the outcome in `work.decision_event`,
`work.outbox_state`, `ref.entity` and `ref.applied_event` with their own SQL (D1). Expected values
come from the plan text and the test's own input (L2).

`work_db` and `refdb` are requested in the test body (`request.getfixturevalue`), as in P0-S04, and
`standard.*` is imported in the test body, so a missing module fails the test, not collection
(03 §2). The app connects as `std_app`, the role of STD_REF_URL and STD_WORK_URL.
"""

from __future__ import annotations

import random
from typing import Any

import psycopg
import pytest
from hypothesis import given
from hypothesis import strategies as st
from p0_s05_handlers import (
    ACTION_CREATE,
    ACTION_FAIL,
    FAIL_MESSAGE,
    cleanup_ref,
    handler_calls,
    prepare_work_db,
    register_all,
)
from support.containers import PgServer, WorkDb
from support.evidence import save_sql
from support.gen import rand_name

ACTOR_TYPES = ("human", "agent", "rule", "system")  # P0-S05 Actor.type, the decision_event CHECK

COUNTS_SQL = (
    "SELECT (SELECT count(*) FROM work.decision_event), (SELECT count(*) FROM work.outbox_state)"
)


def _actions(work_db: WorkDb, applies_to_ref: bool) -> list[str]:
    """The seeded action codes with the given `applies_to_ref` flag (P0-S04 SQL), test actions
    excluded."""
    with psycopg.connect(work_db.admin_url(), autocommit=True) as admin:
        rows = admin.execute(
            "SELECT code FROM work.action_type "
            "WHERE applies_to_ref = %s AND code NOT LIKE 'test.%%' ORDER BY code",
            [applies_to_ref],
        ).fetchall()
    codes = [r[0] for r in rows]
    assert codes, f"no seeded action with applies_to_ref = {applies_to_ref} (P0-S04 seed)"
    return codes


def _outbox(work_db: WorkDb, event_ids: list[int]) -> dict[int, tuple[Any, ...]]:
    query = (
        "SELECT event_id, applied_at IS NOT NULL, attempts, last_error FROM work.outbox_state "
        "WHERE event_id = ANY(%s)"
    )
    with psycopg.connect(work_db.admin_url(), autocommit=True) as admin:
        return {r[0]: r[1:] for r in admin.execute(query, [event_ids]).fetchall()}


def _ref_counts(refdb: PgServer, entity_ids: list[int], event_ids: list[int]) -> tuple[int, int]:
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
        n_entity = ref.execute(
            "SELECT count(*) FROM ref.entity WHERE entity_id = ANY(%s)", [entity_ids]
        ).fetchone()
        n_applied = ref.execute(
            "SELECT count(*) FROM ref.applied_event WHERE event_id = ANY(%s)", [event_ids]
        ).fetchone()
    assert n_entity is not None and n_applied is not None
    return n_entity[0], n_applied[0]


# --------------------------------------------------------------------------- T01


def test_P0_S05_T01_record_writes_outbox_row_only_for_ref_actions(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    work_db: WorkDb = request.getfixturevalue("work_db")
    no_ref = rng.choice(_actions(work_db, False))
    to_ref = rng.choice(_actions(work_db, True))

    from standard import events

    actor = events.Actor(name=rand_name(rng), type=rng.choice(ACTOR_TYPES))
    subject_id = str(rng.randrange(1, 10**9))
    reason = rand_name(rng)
    evidence = {"score": rng.randrange(100), "note": rand_name(rng)}
    payload = {"value_id": rng.randrange(1, 10**9)}

    with (
        psycopg.connect(work_db.app_url()) as app,
        psycopg.connect(work_db.admin_url(), autocommit=True) as check,
    ):
        # A migrated stdwork may already hold events (P1-S01 seeds one policy.change per entity
        # type): count relative to the start, never assume an empty table.
        base = check.execute(COUNTS_SQL).fetchone()
        assert base is not None
        event_1 = events.record(
            app,
            actor,
            no_ref,
            "value",
            subject_id,
            reason=reason,
            evidence=evidence,
            payload=payload,
        )
        # "Runs in the caller's transaction (the caller commits)": nothing is visible before.
        assert check.execute(COUNTS_SQL).fetchone() == base, "record() committed by itself"
        app.commit()
        after_1 = check.execute(COUNTS_SQL).fetchone()
        assert after_1 == (base[0] + 1, base[1]), (
            f"action {no_ref} (applies_to_ref false): want 1 event and 0 outbox rows"
        )
        row = check.execute(
            "SELECT event_id, actor, actor_type, action, subject_kind, subject_id, reason, "
            "evidence, payload FROM work.decision_event "
            "WHERE action = %s AND subject_kind = 'value' AND subject_id = %s",
            [no_ref, subject_id],
        ).fetchone()
        assert row == (
            event_1,
            actor.name,
            actor.type,
            no_ref,
            "value",
            subject_id,
            reason,
            evidence,
            payload,
        ), "the event row does not hold the record() arguments, or record() returned another ID"

        event_2 = events.record(app, actor, to_ref, "entity", subject_id)
        app.commit()
        counts = check.execute(COUNTS_SQL).fetchone()
        outbox = check.execute(
            "SELECT event_id, applied_at IS NULL FROM work.outbox_state"
        ).fetchall()
    save_sql("T01_counts", COUNTS_SQL, [counts] if counts else [])
    assert counts == (base[0] + 2, base[1] + 1), (
        f"action {to_ref} (applies_to_ref true): want 1 more event, 1 outbox row"
    )
    assert event_2 != event_1
    assert outbox == [(event_2, True)], "the outbox row must be the new event with applied_at NULL"


# --------------------------------------------------------------------------- T02


def test_P0_S05_T02_apply_pending_applies_once(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    prepare_work_db(refdb, work_db)

    from standard import events

    register_all()
    entity_ids: list[int] = []
    event_ids: list[int] = []
    try:
        with (
            psycopg.connect(refdb.app_url("stdref")) as ref,
            psycopg.connect(work_db.app_url()) as work,
        ):
            entity_ids = events.allocate_entity_ids(ref, 1)
            ref.commit()
            assert len(entity_ids) == 1
            event_id = events.record(
                work,
                events.Actor(name="p0-s05-t02", type="system"),
                ACTION_CREATE,
                "entity",
                str(entity_ids[0]),
                payload={"entity_id": entity_ids[0], "entity_type": "skill"},
            )
            work.commit()
            event_ids = [event_id]

            events.apply_pending(ref, work)

            with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as check:
                entity = check.execute(
                    "SELECT entity_id, entity_type, created_event_id FROM ref.entity "
                    "WHERE entity_id = %s",
                    [entity_ids[0]],
                ).fetchall()
            assert entity == [(entity_ids[0], "skill", event_id)], "the handler did not run once"
            first = _ref_counts(refdb, entity_ids, event_ids)
            assert first == (1, 1), f"ref.entity / ref.applied_event rows: {first}, want (1, 1)"
            outbox_first = _outbox(work_db, event_ids)
            assert outbox_first[event_id][0] is True, "outbox_state.applied_at not set"

            events.apply_pending(ref, work)  # a second run: no error, nothing changes

        second = _ref_counts(refdb, entity_ids, event_ids)
        outbox_second = _outbox(work_db, event_ids)
        save_sql("T02_ref_counts", "ref.entity, ref.applied_event rows for the test IDs", [second])
        assert second == first, f"the second apply_pending changed stdref: {first} -> {second}"
        calls = handler_calls(refdb, event_ids)
        assert calls == {event_id: 1}, f"handler runs per event after two apply_pending: {calls}"
        assert outbox_second == outbox_first, "the second apply_pending changed outbox_state"
    finally:
        cleanup_ref(refdb, entity_ids, event_ids)


# --------------------------------------------------------------------------- T04


def test_P0_S05_T04_failing_handler_stops_processing(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    prepare_work_db(refdb, work_db)

    from standard import events

    register_all()
    actor = events.Actor(name="p0-s05-t04", type="system")
    entity_ids: list[int] = []
    event_ids: list[int] = []
    try:
        with (
            psycopg.connect(refdb.app_url("stdref")) as ref,
            psycopg.connect(work_db.app_url()) as work,
        ):
            entity_ids = events.allocate_entity_ids(ref, 2)
            ref.commit()
            failing = events.record(
                work,
                actor,
                ACTION_FAIL,
                "entity",
                str(entity_ids[0]),
                payload={"entity_id": entity_ids[0], "entity_type": "skill"},
            )
            later = events.record(
                work,
                actor,
                ACTION_CREATE,
                "entity",
                str(entity_ids[1]),
                payload={"entity_id": entity_ids[1], "entity_type": "skill"},
            )
            work.commit()
            event_ids = [failing, later]
            assert failing < later, "event IDs must follow the record() order"

            # The plan does not say whether apply_pending raises after a handler error or returns
            # a report; the outcome is checked in the database either way.
            raised: Exception | None = None
            try:
                events.apply_pending(ref, work)
            except Exception as exc:
                raised = exc

        outbox = _outbox(work_db, event_ids)
        save_sql(
            "T04_outbox",
            "outbox_state rows (applied, attempts, error set)",
            [(e, outbox[e][0], outbox[e][1], outbox[e][2] is not None) for e in event_ids],
        )
        applied, attempts, last_error = outbox[failing]
        assert applied is False, "the failing event's applied_at must stay NULL"
        assert attempts == 1, f"attempts = {attempts}, want 1 (apply_pending raised: {raised!r})"
        assert last_error is not None and FAIL_MESSAGE in last_error, (
            f"last_error must hold the handler's message, got {last_error!r}"
        )
        assert outbox[later][0] is False, "an event after the failing one was applied"
        assert _ref_counts(refdb, [entity_ids[1]], [later]) == (0, 0), (
            "an event after the failing one reached stdref"
        )
        assert handler_calls(refdb, [later]) == {later: 0}, "the later event's handler ran"
        assert _ref_counts(refdb, [], [failing])[1] == 0, "the failing event is in applied_event"
    finally:
        cleanup_ref(refdb, entity_ids, event_ids)


# --------------------------------------------------------------------------- T05


def test_P0_S05_T05_event_ids_unique_and_time_ordered(request: pytest.FixtureRequest) -> None:
    work_db: WorkDb = request.getfixturevalue("work_db")
    actions = _actions(work_db, False) + _actions(work_db, True)

    from standard import events

    conns = [psycopg.connect(work_db.app_url()) for _ in range(3)]
    try:
        with psycopg.connect(work_db.admin_url(), autocommit=True) as check:

            @given(
                steps=st.lists(
                    st.tuples(st.integers(0, 2), st.sampled_from(actions), st.booleans()),
                    min_size=1,
                    max_size=20,
                )
            )
            def interleaving(steps: list[tuple[int, str, bool]]) -> None:
                made: dict[int, list[int]] = {0: [], 1: [], 2: []}
                for n, (c, action, commit) in enumerate(steps):
                    actor = events.Actor(name=f"p0-s05-t05-conn{c}", type="agent")
                    made[c].append(events.record(conns[c], actor, action, "run", f"t05-{n}"))
                    if commit:
                        conns[c].commit()
                for conn in conns:
                    conn.commit()

                ids = [e for c in made for e in made[c]]
                assert len(set(ids)) == len(ids), f"duplicate event IDs: {sorted(ids)}"
                at = dict(
                    check.execute(
                        "SELECT event_id, at FROM work.decision_event WHERE event_id = ANY(%s)",
                        [ids],
                    ).fetchall()
                )
                assert set(at) == set(ids), "record() returned IDs that are not in decision_event"
                for c, mine in made.items():
                    times = [at[e] for e in mine]
                    assert times == sorted(times), f"connection {c}: `at` decreases: {times}"

            interleaving()
    finally:
        for conn in conns:
            conn.close()
