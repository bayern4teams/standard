"""Helpers of the P3-S08 contract tests (40-phase-3.md P3-S08, nightly orphan check; D20a, D33).

Scope (owner, 2026-11-15): the embedder, the reranker and the decision model are not available. No
test of this step needs one: the check reads rows and events, so none is blocked-owner and nothing
is skipped. No test needs a real source database (G-SRC) or the owner's databases: every world is a
fresh stdref and the test's own stdwork (`merge_world` of P3-S05: a seeded CIP release with values
and mappings; or `crash_world` below).

The plan names the command `std ops orphan-check` (cron nightly; scheduling is not tested), what it
checks, "counts plus up to 100 IDs each", the event `ops.orphan_check` "with the counts", and the
exit code ("non-zero if any orphan exists"). It names no JSON key, no payload key, no output
format, and no exit code other than "non-zero". The surface the tests use is the smallest one;
every choice is an owner item in evidence/P3-S08/progress.md:

- The report is read key-agnostic. `numbers(payload)` gives every integer in the payload of the
  `ops.orphan_check` event (an integer, or a string of digits only, at any depth), so the tests do
  not depend on a key name. A clean state is a payload whose numbers are all 0. An orphan is
  reported when its row ID or the missing ID appears in the payload or in the output; "exactly that
  ID" means that no other number but a count (0 or 1) appears in the payload.
- The orphans are planted with the test's own SQL as `std_admin`, with explicit large IDs (row IDs
  from 9,300,001, missing IDs from 9,000,001 and 9,200,001) so that no number can match by chance.
  A planted row has no foreign key to the other database (D20a), so the plant is possible.
- A command that is still the stub prints "not implemented in this version": `orphan_check` fails
  on that text first, so that every test fails for the missing behaviour and no exit-code
  assertion passes by the stub's own non-zero exit.

Nothing here imports `standard.*` (03 §2). Expected values come from the plan's text and the
planted input (L2).
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import fresh_stdref, load_first, write_cip_release
from contract.p3_s02.p3_s02_world import CIP
from contract.p3_s03.p3_s03_world import CIP_V1, cip_rows
from contract.p3_s04.p3_s04_world import rows
from contract.p3_s05.p3_s05_world import ENTITY_TYPE, MWorld
from support.cli import run_std
from support.containers import PgServer, WorkDb

ACTION = "ops.orphan_check"
STUB_TEXT = "not implemented"
CRASH_VAR = "STD_TEST_CRASH_AFTER_REF_COMMIT"  # P0-S05 T03: the plan's name for the crash hook
BAD_ENTITY = 9_000_001  # no entity has it
BAD_NAME = 9_100_001  # no name has it
BAD_EVENT = 9_200_001  # no event has it
ROW_ID = 9_300_001  # the explicit ID of a planted row
OLD_EVENT = 9_400_001  # a planted outbox event
REF_ENTITY = 9_500_001  # a planted entity (stdref side)


# --------------------------------------------------------------------------- the command


def orphan_check(env: Path) -> tuple[int, str]:
    """`std ops orphan-check`: (exit code, stdout). The unbuilt stub fails here, not later."""
    r = run_std(["ops", "orphan-check"], env)
    text = (r.stdout or "") + (r.stderr or "")
    assert STUB_TEXT not in text, f"`std ops orphan-check` is not built yet:\n{text[-1000:]}"
    return r.returncode, text


def check_events(work_url: str) -> list[tuple[int, Any]]:
    """(event_id, payload) of every `ops.orphan_check` event in ID order."""
    found = rows(
        work_url,
        "SELECT event_id, payload FROM work.decision_event WHERE action = %s ORDER BY event_id",
        (ACTION,),
    )
    return [(int(r[0]), r[1]) for r in found]


def numbers(value: Any) -> set[int]:
    """Every integer in a JSON value: an integer, or a string of digits only, at any depth, also as
    an object key (key-agnostic reading of a report whose keys the plan does not name)."""
    if isinstance(value, bool):
        return set()
    if isinstance(value, int):
        return {value}
    if isinstance(value, str):
        return {int(value)} if value.isdigit() else set()
    found: set[int] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            found |= numbers(key) | numbers(item)
    elif isinstance(value, list):
        for item in value:
            found |= numbers(item)
    return found


def text_numbers(text: str) -> set[int]:
    return {int(m) for m in re.findall(r"\d+", text)}


def one_new_event(work_url: str, before: list[tuple[int, Any]]) -> tuple[int, Any]:
    """The one `ops.orphan_check` event that a run made (plan: "the record is the event")."""
    after = check_events(work_url)
    new = after[len(before) :]
    assert after[: len(before)] == before and len(new) == 1, (
        f"events {ACTION} before: {[e for e, _ in before]}, after: {[e for e, _ in after]}; "
        "expected exactly one new event from the run"
    )
    return new[0]


def assert_clean(work_url: str, before: list[tuple[int, Any]], rc: int, text: str) -> None:
    """Exit 0 and one event whose counts are all 0 (and at least one count is there)."""
    assert rc == 0, f"the check of a clean state exited {rc}:\n{text[-1500:]}"
    event_id, payload = one_new_event(work_url, before)
    nums = numbers(payload)
    assert nums == {0}, (
        f"event {event_id} payload {json.dumps(payload, sort_keys=True)[:1500]}: expected counts "
        f"that are all 0 (numbers found: {sorted(nums)})"
    )


def assert_reported(
    work_url: str, before: list[tuple[int, Any]], rc: int, text: str, ids: set[int], what: str
) -> None:
    """Exit non-zero, one event, and exactly the planted orphan reported: one of `ids` (the row ID
    or the missing ID) is in the payload or the output, and no other number but 0 or 1 (counts)
    is in the payload."""
    assert rc != 0, f"the check exited 0 with {what}:\n{text[-1500:]}"
    event_id, payload = one_new_event(work_url, before)
    nums = numbers(payload)
    shown = json.dumps(payload, sort_keys=True)[:1500]
    assert (nums | text_numbers(text)) & ids, (
        f"{what}: neither the payload of event {event_id} ({shown}) nor the output names the "
        f"orphan (expected one of {sorted(ids)})"
    )
    stray = nums - ids - {0, 1}
    assert not stray, (
        f"{what}: the payload of event {event_id} ({shown}) holds numbers {sorted(stray)} that are "
        f"neither a count nor the planted orphan (expected counts 0 or 1 and one of {sorted(ids)})"
    )


# --------------------------------------------------------------------------- the worlds


@contextlib.contextmanager
def crash_world(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> Iterator[tuple[Path, str, str]]:
    """The crash window of P0-S05 T03, with real processes: CIP v1 loaded, then `std refdata seed`
    runs with the crash hook and dies after the stdref commit and before the stdwork update.
    Yields (.env path, admin URL of stdref, admin URL of stdwork)."""
    data_dir = tmp_path / "data"
    write_cip_release(data_dir, CIP_V1, cip_rows({}, {}, []))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, CIP, CIP_V1)
        crashed = run_std(["refdata", "seed"], env, extra_env={CRASH_VAR: "1"})
        assert crashed.returncode != 0, "`std refdata seed` with the crash hook exited 0"
        yield env, ref_url, work_db.admin_url()


def crash_window(ref_url: str, work_url: str) -> list[int]:
    """Events in `ref.applied_event` whose `work.outbox_state.applied_at` is NULL (the window)."""
    applied = {int(r[0]) for r in rows(ref_url, "SELECT event_id FROM ref.applied_event")}
    stuck = {
        int(r[0])
        for r in rows(work_url, "SELECT event_id FROM work.outbox_state WHERE applied_at IS NULL")
    }
    return sorted(applied & stuck)


# --------------------------------------------------------------------------- planting orphans


def _first(conn: psycopg.Connection[Any], query: str) -> int:
    row = conn.execute(query).fetchone()  # type: ignore[call-overload]
    assert row is not None and row[0] is not None, f"no row for {query}"
    return int(row[0])


def _value(conn: psycopg.Connection[Any], binding_id: int, tag: str) -> int:
    """A new observed value with no mapping, in an existing binding."""
    row = conn.execute(
        "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, display_value, "
        "occurrences) VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
        (binding_id, tag, tag),
    ).fetchone()
    assert row is not None
    return int(row[0])


def _work(w: MWorld) -> psycopg.Connection[Any]:
    return psycopg.connect(w.work_url, autocommit=True)


def plant_value_mapping(w: MWorld) -> set[int]:
    """A current `value_mapping` row (resolved) whose entity_id exists nowhere."""
    with _work(w) as c:
        ev = _first(c, "SELECT min(event_id) FROM work.decision_event")
        v = _value(c, _first(c, "SELECT min(binding_id) FROM work.source_binding"), "p3s08 vm")
        c.execute(
            "INSERT INTO work.value_mapping (mapping_id, value_id, state, entity_id, match_type, "
            "method, ref_fingerprint, event_id) OVERRIDING SYSTEM VALUE VALUES "
            "(%s, %s, 'resolved', %s, 'exact', 'review', 'p3s08', %s)",
            (ROW_ID, v, BAD_ENTITY, ev),
        )
    return {ROW_ID, BAD_ENTITY}


def plant_candidate_name(w: MWorld) -> set[int]:
    """A `value_mapping` row whose `candidates` name a `name_id` that exists nowhere (the entity of
    the candidate exists)."""
    cands = [{"entity_id": w.e["A"], "name_id": BAD_NAME, "reason": "exact_name"}]
    with _work(w) as c:
        ev = _first(c, "SELECT min(event_id) FROM work.decision_event")
        v = _value(c, _first(c, "SELECT min(binding_id) FROM work.source_binding"), "p3s08 cn")
        c.execute(
            "INSERT INTO work.value_mapping (mapping_id, value_id, state, match_type, method, "
            "candidates, ref_fingerprint, event_id) OVERRIDING SYSTEM VALUE VALUES "
            "(%s, %s, 'needs_review', 'none', 'tier0.alias', %s::jsonb, 'p3s08', %s)",
            (ROW_ID, v, json.dumps(cands), ev),
        )
    return {ROW_ID, BAD_NAME}


def plant_suggestion(w: MWorld) -> set[int]:
    """A `suggestion` row (tier 1) whose entity_id exists nowhere."""
    with _work(w) as c:
        ev = _first(c, "SELECT min(event_id) FROM work.decision_event")
        v = _value(c, _first(c, "SELECT min(binding_id) FROM work.source_binding"), "p3s08 sg")
        c.execute(
            "INSERT INTO work.model (model_key, role, family, served_name, licence, event_id) "
            "VALUES ('p3s08-model', 'embedder', 'p3s08', 'p3s08', 'test', %s)",
            (ev,),
        )
        c.execute(
            "INSERT INTO work.suggestion (suggestion_id, value_id, tier, model_key, entity_id, "
            "ref_fingerprint, event_id) OVERRIDING SYSTEM VALUE VALUES "
            "(%s, %s, 1, 'p3s08-model', %s, 'p3s08', %s)",
            (ROW_ID, v, BAD_ENTITY, ev),
        )
    return {ROW_ID, BAD_ENTITY}


def plant_candidate_rejection(w: MWorld) -> set[int]:
    with _work(w) as c:
        ev = _first(c, "SELECT min(event_id) FROM work.decision_event")
        c.execute(
            "INSERT INTO work.candidate_rejection (norm_value, entity_type, entity_id, "
            "entity_version, event_id) VALUES ('p3s08 cr', %s, %s, 1, %s)",
            (ENTITY_TYPE, BAD_ENTITY, ev),
        )
    return {BAD_ENTITY}


def plant_merge_suggestion(w: MWorld) -> set[int]:
    """A merge suggestion between an existing entity and one that exists nowhere (a < b)."""
    with _work(w) as c:
        ev = _first(c, "SELECT min(event_id) FROM work.decision_event")
        c.execute(
            "INSERT INTO work.merge_suggestion (suggestion_id, entity_a, entity_b, reason, "
            "evidence, event_id) OVERRIDING SYSTEM VALUE VALUES "
            "(%s, %s, %s, 'identical_trusted_name', '{}'::jsonb, %s)",
            (ROW_ID, w.e["A"], BAD_ENTITY, ev),
        )
    return {ROW_ID, BAD_ENTITY}


def plant_relation_suggestion(w: MWorld) -> set[int]:
    with _work(w) as c:
        ev = _first(c, "SELECT min(event_id) FROM work.decision_event")
        c.execute(
            "INSERT INTO work.relation_suggestion (suggestion_id, subject_id, object_id, "
            "relation_type, reason, evidence, event_id) OVERRIDING SYSTEM VALUE VALUES "
            "(%s, %s, %s, 'parent', 'statcan_cip_iscedf', '{}'::jsonb, %s)",
            (ROW_ID, w.e["A"], BAD_ENTITY, ev),
        )
    return {ROW_ID, BAD_ENTITY}


def plant_release_impact_item(w: MWorld) -> set[int]:
    with _work(w) as c:
        ev = _first(c, "SELECT min(event_id) FROM work.decision_event")
        c.execute(
            "INSERT INTO work.release_impact_item (release_id, external_id, change, entity_id, "
            "event_id) VALUES (1, 'p3s08', 'changed', %s, %s)",
            (BAD_ENTITY, ev),
        )
    return {BAD_ENTITY}


def _ref(w: MWorld) -> psycopg.Connection[Any]:
    return psycopg.connect(w.ref_url, autocommit=True)


def plant_entity_event(w: MWorld) -> set[int]:
    """A stdref entity whose `created_event_id` is in no `work.decision_event`."""
    with _ref(w) as c:
        c.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
            "VALUES (%s, %s, 'active', 1, %s)",
            (REF_ENTITY, ENTITY_TYPE, BAD_EVENT),
        )
    return {REF_ENTITY, BAD_EVENT}


def plant_name_event(w: MWorld) -> set[int]:
    """A stdref name (not from a release: no `source_release_id`) with an `event_id` that is in no
    `work.decision_event`."""
    with _ref(w) as c:
        c.execute(
            "INSERT INTO ref.entity_name (name_id, entity_id, entity_type, name, norm_name, "
            "name_type, source_kind, trusted, event_id) OVERRIDING SYSTEM VALUE VALUES "
            "(%s, %s, %s, 'p3s08 name', 'p3s08 name', 'alias', 'p3s08', false, %s)",
            (ROW_ID, w.e["A"], ENTITY_TYPE, BAD_EVENT),
        )
    return {ROW_ID, BAD_EVENT}


def plant_relation_event(w: MWorld) -> set[int]:
    """A stdref relation (not from a release) with an `event_id` that is in no event."""
    with _ref(w) as c:
        c.execute(
            "INSERT INTO ref.entity_relation (relation_id, subject_id, relation_type, object_id, "
            "event_id) OVERRIDING SYSTEM VALUE VALUES (%s, %s, 'crosswalk', %s, %s)",
            (ROW_ID, w.e["A"], w.e["B"], BAD_EVENT),
        )
    return {ROW_ID, BAD_EVENT}


def plant_outbox_event(work_url: str, age: str) -> int:
    """An event of an action with `applies_to_ref`, made `age` ago (an interval text), with an
    outbox row that is not applied and no row in `ref.applied_event`."""
    with psycopg.connect(work_url, autocommit=True) as c:
        action = c.execute(
            "SELECT code FROM work.action_type WHERE applies_to_ref ORDER BY code LIMIT 1"
        ).fetchone()
        assert action is not None, "no action type with applies_to_ref"
        c.execute(
            "INSERT INTO work.decision_event (event_id, at, actor, actor_type, action, "
            "subject_kind, subject_id) OVERRIDING SYSTEM VALUE VALUES "
            "(%s, now() - %s::interval, 'p3s08', 'system', %s, 'test', 'p3s08')",
            (OLD_EVENT, age, action[0]),
        )
        c.execute("INSERT INTO work.outbox_state (event_id) VALUES (%s)", (OLD_EVENT,))
    return OLD_EVENT
