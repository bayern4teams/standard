"""`std entity split --entity A --into-new N --reason R` (40-phase-3.md P3-S06; D33, #18).

Owner-only.

One `entity.split` event (actor = the owner). The command checks the rules (also against
unapplied `entity.merge` and `entity.split` events of A), asks the owner for the names and the
concepts of each new entity, chosen from A's current ones, asks the typed confirmation, then
records the event. The event is applied through the outbox: `apply_split` (stdref) creates the
new entities (status `active`, A's type and subtype), writes `entity_split(A -> each new)`, moves
the chosen names and concept rows of A to the new entity (old row closed, new one with the split
event, so the unique index on current exact concept rows holds) and marks A `split`. A gets no
redirect: `resolve(A) = A`. After the stdref commit, `needs_review` (the work-side step, same
stdwork transaction as the outbox mark) closes every current `work.value_mapping` of A and opens a
`needs_review` row (method `propagation`, reason `entity_split`, with the split event, candidates
exactly the new entities; an empty `ref_fingerprint`, so no old suggestion of A is shown and the
`std run` leaves the row alone). No value is reassigned: the review of each value decides (D33,
#18).

The prompts are not in the plan (owner item of P3-S06): per new entity, one prompt for its names
(chosen names of A, separated by ` | `), one for its concepts (external IDs of A's concepts,
separated by spaces).
ponytail: a name or concept goes to at most one new entity; each new entity needs one name (its
concepts may be none); the names and concepts of A that nobody chose stay on A. `std review push`
is run by the owner afterwards (the split needs no Argilla). The trigger by an accepted release
impact and the write-back (P3-S07) are not part of this step.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from standard import events, vocab
from standard.config import Settings
from standard.refdata import stage

ENTITY_SQL = "SELECT entity_type, status FROM ref.entity WHERE entity_id = %s"
NAMES_SQL = (
    "SELECT name_id, name FROM ref.entity_name WHERE entity_id = %s AND valid_to IS NULL "
    "ORDER BY name_id"
)
CONCEPTS_SQL = (
    "SELECT c.external_id, m.concept_id FROM ref.entity_external_map m "
    "JOIN ref.external_concept c USING (concept_id) "
    "WHERE m.entity_id = %s AND m.valid_to IS NULL ORDER BY c.external_id"
)
NEW_ENTITY_SQL = (
    "INSERT INTO ref.entity (entity_id, entity_type, subtype, status, created_event_id) "
    "SELECT %s, entity_type, subtype, 'active', %s FROM ref.entity WHERE entity_id = %s"
)
LINK_SQL = (
    "INSERT INTO ref.entity_split (old_entity_id, new_entity_id, event_id) VALUES (%s, %s, %s)"
)
SPLIT_SQL = "UPDATE ref.entity SET status = 'split' WHERE entity_id = %s"
COPY_NAME_SQL = (
    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, lang, name_type, "
    "source_kind, trusted, scope_binding_id, scope_context, source_concept_id, source_release_id, "
    "event_id, translit_name) SELECT %s, entity_type, name, norm_name, lang, name_type, "
    "source_kind, trusted, scope_binding_id, scope_context, source_concept_id, source_release_id, "
    "%s, translit_name FROM ref.entity_name "
    "WHERE entity_id = %s AND valid_to IS NULL AND name_id = ANY(%s)"
)
CLOSE_NAME_SQL = (
    "UPDATE ref.entity_name SET valid_to = now() "
    "WHERE entity_id = %s AND valid_to IS NULL AND name_id = ANY(%s)"
)
CLOSE_MAP_SQL = (
    "UPDATE ref.entity_external_map SET valid_to = now() "
    "WHERE entity_id = %s AND valid_to IS NULL AND concept_id = ANY(%s) "
    "RETURNING concept_id, match_type"
)
REOPEN_MAP_SQL = (
    "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, event_id) "
    "VALUES (%s, %s, %s, 'split', %s)"
)
CLOSE_MAPPING_SQL = (
    "UPDATE work.value_mapping SET valid_to = now() WHERE entity_id = %s AND valid_to IS NULL "
    "RETURNING mapping_id"
)
REVIEW_MAPPING_SQL = (
    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier, "
    "candidates, reason, ref_fingerprint, event_id) "
    "SELECT value_id, 'needs_review', NULL, 'none', 'propagation', tier, %s, 'entity_split', "
    "'', %s FROM work.value_mapping WHERE mapping_id = ANY(%s)"
)
MOVED_SQL = "SELECT count(*) FROM work.value_mapping WHERE event_id = %s AND method = 'propagation'"


class SplitError(Exception):
    """A split that cannot go on. The message says how to fix it (J11)."""


def check(ref: psycopg.Connection[Any], a: int) -> None:
    """The rules: A exists and is `active` (a merged, split, deprecated, proposed or rejected
    entity has nothing to split)."""
    row = ref.execute(ENTITY_SQL, [a]).fetchone()
    if row is None:
        raise SplitError(f"entity {a} does not exist. Fix: check the ID in ref.entity")
    if row[1] != "active":
        raise SplitError(
            f"entity {a} is {row[1]}, not active. Fix: split only active entities; "
            "follow the redirect of a merged one to its survivor"
        )


def check_pending(work: psycopg.Connection[Any], a: int) -> None:
    """An unapplied `entity.split` of A, or `entity.merge` from or into A, would leave A split or
    merged, or a redirect to a split A, once applied: refuse now, before an event is recorded."""
    pending = events.pending_entity_events(work, [a], [a])
    if pending:
        raise SplitError(
            f"{pending[0][1]} event {pending[0][0]} of entity {pending[0][2]} is not applied yet. "
            "Fix: run `std events apply`, then split again (the rules are checked on the result)"
        )


def ask(ref: psycopg.Connection[Any], a: int, n: int) -> list[dict[str, Any]]:
    """The owner's choice: per new entity its names and concepts, as the ID lists of the payload."""
    names = ref.execute(NAMES_SQL, [a]).fetchall()
    concepts: dict[str, list[int]] = {}
    for external_id, concept_id in ref.execute(CONCEPTS_SQL, [a]).fetchall():
        concepts.setdefault(external_id, []).append(concept_id)
    print(f"Names of entity {a}: " + " | ".join(sorted({r[1] for r in names})))
    print(f"Concepts of entity {a}: " + " ".join(concepts))
    chosen: list[dict[str, Any]] = []
    taken_names: set[str] = set()
    taken_concepts: set[str] = set()
    for i in range(1, n + 1):
        try:
            said = input(f"Names of new entity {i} (separated by ' | ')\n> ")
            picked_concepts = input(f"Concepts of new entity {i} (separated by spaces)\n> ").split()
        except EOFError:
            raise SplitError(
                "not split: the input ended. Fix: run it again and answer every prompt"
            ) from None
        picked_names = [s.strip() for s in said.split("|") if s.strip()]
        if len(set(picked_names)) < len(picked_names) or len(set(picked_concepts)) < len(
            picked_concepts
        ):
            raise SplitError(
                f"new entity {i} names the same name or concept twice. Fix: type each one once"
            )
        if not picked_names:
            raise SplitError(f"new entity {i} has no name. Fix: choose at least one name of {a}")
        for name in picked_names:
            if name in taken_names or name not in {r[1] for r in names}:
                raise SplitError(
                    f"{name!r} is not a free name of entity {a}. Fix: choose each name of {a} "
                    "for one new entity at most"
                )
        for external_id in picked_concepts:
            if external_id in taken_concepts or len(concepts.get(external_id, [])) != 1:
                raise SplitError(
                    f"{external_id!r} is not a free concept of entity {a}. Fix: choose each "
                    f"concept of {a} for one new entity at most"
                )
        taken_names.update(picked_names)
        taken_concepts.update(picked_concepts)
        chosen.append(
            {
                "names": [r[0] for r in names if r[1] in picked_names],
                "concepts": [concepts[c][0] for c in picked_concepts],
            }
        )
    return chosen


def apply_split(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """Handler of `entity.split` (stdref side). Raises SplitError when the rules no longer hold or
    a chosen name or concept is no longer current on A, so the outbox stops there (events.py)."""
    a = payload["entity"]
    check(ref, a)
    for new in payload["new"]:
        e = new["entity_id"]
        ref.execute(NEW_ENTITY_SQL, [e, event_id, a])
        ref.execute(LINK_SQL, [a, e, event_id])
        copied = ref.execute(COPY_NAME_SQL, [e, event_id, a, new["names"]]).rowcount
        closed = ref.execute(CLOSE_MAP_SQL, [a, new["concepts"]]).fetchall()
        if copied != len(new["names"]) or len(closed) != len(new["concepts"]):
            raise SplitError(
                f"a name or concept chosen for entity {e} is no longer current on entity {a}. "
                "Fix: run the split again"
            )
        ref.execute(CLOSE_NAME_SQL, [a, new["names"]])
        for concept_id, match_type in closed:  # after the close: one current exact row per concept
            ref.execute(REOPEN_MAP_SQL, [e, concept_id, match_type, event_id])
    ref.execute(SPLIT_SQL, [a])


def needs_review(work: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """Work-side step of `entity.split`: runs after the stdref commit. Idempotent: a second run
    finds no current mapping of A."""
    moved = [r[0] for r in work.execute(CLOSE_MAPPING_SQL, [payload["entity"]]).fetchall()]
    candidates = [
        {"entity_id": n["entity_id"], "name_id": None, "reason": "entity_split"}
        for n in payload["new"]
    ]
    work.execute(REVIEW_MAPPING_SQL, [Jsonb(candidates), event_id, moved])


def register() -> None:
    events.register_handler("entity.split", apply_split)
    events.register_work_handler("entity.split", needs_review)


def split(
    settings: Settings, a: int, n: int, reason: str, actor: str, actor_type: str | None
) -> str:
    """The command. Returns the one-line summary; raises `vocab.OwnerOnlyError` (exit 3),
    `SplitError` or `stage.LoadError` (exit 1)."""
    vocab.require_owner(actor_type)
    stage.register()
    if n < 2:
        raise SplitError("--into-new must be at least 2. Fix: to rename an entity, add an alias")
    with (
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
    ):
        # one split (or apply) at a time: the rules stay true
        events.take_applier_lock(work, settings)
        check(ref, a)
        check_pending(work, a)
        chosen = ask(ref, a, n)
        expected = f"split entity {a} into {n}"
        print(f"To split entity {a} into {n} new entities, type exactly: {expected}", flush=True)
        try:
            answer = input("> ")
        except EOFError:
            answer = ""
        if answer != expected:
            raise SplitError(f"not split: the confirmation was not {expected!r}. Fix: run it again")
        ids = events.allocate_entity_ids(ref, n)
        ref.commit()
        new = [{"entity_id": e, **pick} for e, pick in zip(ids, chosen, strict=True)]
        event = events.record(
            work, events.Actor(actor, "human"), "entity.split", "entity", str(a),
            reason=reason, payload={"entity": a, "new": new},
        )  # fmt: skip
        work.commit()
        stage.apply_until_done(ref, work, f"split {a}")
        row = work.execute(MOVED_SQL, [event]).fetchone()
        moved = row[0] if row else 0
    return f"entity {a} split into {ids} (event {event}, {moved} mappings need review)"
