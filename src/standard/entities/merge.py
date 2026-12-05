"""`std entity merge --from A --into B --reason R` (40-phase-3.md P3-S05; D33, #18): owner-only.

One `entity.merge` event (actor = the owner). The command checks the rules (also against
unapplied `entity.merge` events), asks the owner to type the confirmation, then records the event.
The event is applied through the outbox: `apply_merge` (stdref) writes the
redirect, marks A `merged`, raises `B.version` and moves A's external-map rows to B. It checks the
rules again, so an event that no longer holds stops the outbox instead of half-merging. After the
stdref commit, `move_mappings` (the work-side step, same stdwork transaction as the outbox mark)
moves every current `work.value_mapping` of A to B (old row closed, new one with method
`propagation` and the merge's event): a failed apply leaves the work side unchanged.

The rules are in `check`. `resolve(B) != A` needs no query of its own: B has no redirect, so
`resolve(B) = B`. Existing redirects X -> A stay; `public_api.resolve` follows the chain.
ponytail: needs_review and ambiguous mappings whose candidates name A are not changed (the plan
names only mappings with `entity_id = A`); the merge reads the mappings in one statement, so a
very large number of values is one long transaction. `merge_accepted` is the executor of the
accepted `std_merge_suggest` review items (decision 13 of 2026-11-18): one merge path, F5. The
GLEIF `MERGED` record only suggests (decision 14: `refdata/merge_suggest.py::gleif_merged`). The
command ends with `propagate` (P3-S07).
"""

from __future__ import annotations

from typing import Any

import psycopg

from standard import events, vocab
from standard.config import Settings
from standard.refdata import stage
from standard.writeback import propagate

ENTITIES_SQL = "SELECT entity_id, entity_type, status FROM ref.entity WHERE entity_id = ANY(%s)"
REDIRECTS_SQL = "SELECT old_entity_id FROM ref.entity_redirect WHERE old_entity_id = ANY(%s)"
REDIRECT_SQL = (
    "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) VALUES (%s, %s, %s)"
)
MERGED_SQL = "UPDATE ref.entity SET status = 'merged' WHERE entity_id = %s"
VERSION_SQL = "UPDATE ref.entity SET version = version + 1 WHERE entity_id = %s"
CLOSE_MAP_SQL = (
    "UPDATE ref.entity_external_map SET valid_to = now() WHERE entity_id = %s AND valid_to IS NULL "
    "RETURNING concept_id, match_type"
)
REOPEN_MAP_SQL = (
    "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, event_id) "
    "VALUES (%s, %s, %s, 'merge', %s)"
)
CLOSE_MAPPING_SQL = (
    "UPDATE work.value_mapping SET valid_to = now() WHERE entity_id = %s AND valid_to IS NULL "
    "RETURNING mapping_id"
)
REOPEN_MAPPING_SQL = (
    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier, "
    "candidates, reason, ref_fingerprint, event_id) "
    "SELECT value_id, state, %s, match_type, 'propagation', tier, candidates, reason, "
    "ref_fingerprint, %s FROM work.value_mapping WHERE mapping_id = ANY(%s)"
)


MOVED_SQL = "SELECT count(*) FROM work.value_mapping WHERE event_id = %s AND method = 'propagation'"

# The accepted `std_merge_suggest` items (decision 12): the reviewer's direction is the payload
# `into` of the newest `review.approve` of the suggestion = the survivor. The suggestion row is
# ordered by its CHECK (`entity_a < entity_b`), so the row order carries no direction.
ACCEPTED_SQL = (
    "SELECT DISTINCT ON (s.suggestion_id) s.suggestion_id, s.entity_a, s.entity_b, s.reason, "
    "(e.payload->>'into')::bigint FROM work.merge_suggestion s "
    "JOIN work.decision_event e ON e.subject_kind = 'merge_suggestion' "
    "AND e.subject_id = s.suggestion_id::text AND e.action = 'review.approve' "
    "AND jsonb_typeof(e.payload->'into') = 'number' "
    "WHERE s.status = 'accepted' ORDER BY s.suggestion_id, e.event_id DESC"
)
DONE_SQL = "SELECT 1 FROM ref.entity_redirect WHERE old_entity_id = %s AND new_entity_id = %s"


class MergeError(Exception):
    """A merge that cannot go on. The message says how to fix it (J11)."""


def check(ref: psycopg.Connection[Any], a: int, b: int) -> None:
    """The rules of the plan: same type, both `active`, B does not redirect (A neither: its
    redirect would be a second one)."""
    found = {r[0]: r[1:] for r in ref.execute(ENTITIES_SQL, [[a, b]]).fetchall()}
    if a == b:
        raise MergeError("cannot merge an entity into itself. Fix: pass two different entity IDs")
    for entity in (a, b):
        if entity not in found:
            raise MergeError(f"entity {entity} does not exist. Fix: check the ID in ref.entity")
        if found[entity][1] != "active":
            raise MergeError(
                f"entity {entity} is {found[entity][1]}, not active. Fix: merge only active "
                "entities; follow the redirect of a merged one to its survivor"
            )
    if found[a][0] != found[b][0]:
        raise MergeError(
            f"entity {a} is a {found[a][0]} and entity {b} a {found[b][0]}. "
            "Fix: merge entities of the same type"
        )
    redirecting = {r[0] for r in ref.execute(REDIRECTS_SQL, [[a, b]]).fetchall()}
    if redirecting:
        raise MergeError(
            f"entity {sorted(redirecting)[0]} already redirects to another entity. "
            "Fix: merge into the entity it redirects to (`public_api.resolve`)"
        )


def check_pending(work: psycopg.Connection[Any], a: int, b: int) -> None:
    """An unapplied `entity.merge` of A or B would make A or B merged once it is applied (a pending
    A -> B makes B -> A a cycle), and an unapplied `entity.split` of A or B would make it split:
    refuse now, before an event is recorded."""
    pending = events.pending_entity_events(work, [a, b], [])
    if pending:
        raise MergeError(
            f"{pending[0][1]} event {pending[0][0]} of entity {pending[0][2]} is not applied yet. "
            "Fix: run `std events apply`, then merge again (the rules are checked on the result)"
        )


def apply_merge(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """Handler of `entity.merge` (stdref side). Raises MergeError when the rules no longer hold,
    so the outbox stops there (events.py)."""
    a, b = payload["from"], payload["into"]
    check(ref, a, b)
    ref.execute(REDIRECT_SQL, [a, b, event_id])
    ref.execute(MERGED_SQL, [a])
    ref.execute(VERSION_SQL, [b])
    for concept_id, match_type in ref.execute(CLOSE_MAP_SQL, [a]).fetchall():
        ref.execute(REOPEN_MAP_SQL, [b, concept_id, match_type, event_id])


def move_mappings(work: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """Work-side step of `entity.merge`: runs after the stdref commit, so the mappings move to B
    exactly when A is merged. Idempotent: a second run finds no current mapping of A."""
    moved = [r[0] for r in work.execute(CLOSE_MAPPING_SQL, [payload["from"]]).fetchall()]
    work.execute(REOPEN_MAPPING_SQL, [payload["into"], event_id, moved])


def register() -> None:
    events.register_handler("entity.merge", apply_merge)
    events.register_work_handler("entity.merge", move_mappings)


def merge(
    settings: Settings,
    a: int,
    b: int,
    reason: str,
    actor: str,
    actor_type: str | None,
    confirm: bool = True,
) -> str:
    """The command. Returns the one-line summary; raises `vocab.OwnerOnlyError` (exit 3),
    `MergeError` or `stage.LoadError` (exit 1). `confirm=False` skips the typed confirmation:
    `merge_accepted` puts it once in front of the whole list (decision 13), so one accepted
    merge and one executed suggestion run through this one function (F5)."""
    vocab.require_owner(actor_type)
    stage.register()
    with (
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
    ):
        # one merge (or apply) at a time: the rules stay true
        events.take_applier_lock(work, settings)
        check(ref, a, b)
        check_pending(work, a, b)
        expected = f"merge entity {a} into {b}"
        if confirm:
            print(f"To merge entity {a} into {b}, type exactly: {expected}", flush=True)
            try:
                answer = input("> ")
            except EOFError:
                answer = ""
            if answer != expected:
                raise MergeError(
                    f"not merged: the confirmation was not {expected!r}. Fix: run it again"
                )
        event = events.record(
            work, events.Actor(actor, "human"), "entity.merge", "entity", str(a),
            reason=reason, payload={"from": a, "into": b},
        )  # fmt: skip
        work.commit()
        stage.apply_until_done(ref, work, f"merge {a} into {b}")
        row = work.execute(MOVED_SQL, [event]).fetchone()
        moved = row[0] if row else 0
        changed = propagate.of_event(work, event)
    written, _ = propagate.propagate(settings, changed)  # the merge stays when a write fails
    line = f"entity {a} merged into {b} (event {event}, {moved} mappings moved)"
    return f"{line}\n{written}" if written else line


def merge_accepted(settings: Settings, actor: str, actor_type: str | None) -> str:
    """`std entity merge --accepted` (decision 13 of 2026-11-18): perform every accepted
    `std_merge_suggest` review item through `merge` — the one merge path, so an executed item
    ends exactly where a typed `std entity merge --from A --into B` ends (F5). The survivor is
    the suggestion's target, the reviewer's `into` (decision 12). Open and rejected items are
    not touched. An item whose merged entity already redirects to its target was performed by
    an earlier run and is skipped (the status stays `accepted`; the plan names no marker). The
    owner confirms the whole list once, as the one-merge command confirms its one merge.
    ponytail: an accepted item that can no longer be merged for another reason (types differ,
    B redirects) fails the run with the `merge` message; the plan names no skip rule."""
    vocab.require_owner(actor_type)
    items: list[tuple[int, int, int, str]] = []
    notes: list[str] = []
    with (
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
    ):
        for sid, a, b, reason, into in work.execute(ACCEPTED_SQL).fetchall():
            if into not in (a, b):
                notes.append(f"suggestion {sid}: into {into} is neither entity {a} nor {b}")
                continue
            merged = b if into == a else a  # the survivor is the target (decision 12)
            if ref.execute(DONE_SQL, [merged, into]).fetchone():
                notes.append(f"suggestion {sid}: entity {merged} is already merged into {into}")
                continue
            items.append((int(sid), int(merged), int(into), str(reason)))
        if not items:
            return "nothing to perform" + "".join(f"; {n}" for n in notes)
        listed = ", ".join(f"{merged} into {into}" for _, merged, into, _ in items)
        expected = "merge accepted"
        print(f"To merge {listed}, type exactly: {expected}", flush=True)
        try:
            answer = input("> ")
        except EOFError:
            answer = ""
        if answer != expected:
            raise MergeError(
                f"not merged: the confirmation was not {expected!r}. Fix: run it again"
            )
    lines = [
        merge(
            settings,
            merged,
            into,
            f"accepted merge suggestion {sid} ({reason})",
            actor,
            actor_type,
            confirm=False,
        )  # fmt: skip
        for sid, merged, into, reason in items
    ]
    return "\n".join([*notes, *lines])
