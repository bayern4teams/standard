"""The stdref side of the review decisions (30-phase-2.md P2-S07): the outbox handlers of
`alias.add`, `entity.propose`, `entity.approve` and `relation.add`.

Each handler uses only its payload (events.py). A repeated event is skipped by
`ref.applied_event`; the alias and the relation also check that the row is not there yet, because
two reviewers may add the same one in two events.
"""

from __future__ import annotations

from typing import Any

import psycopg

from standard import events
from standard.norm import translit_key

NAME_SQL = (
    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, lang, name_type, "
    "source_kind, trusted, scope_binding_id, event_id, translit_name) "
    "VALUES (%(entity_id)s, %(entity_type)s, %(name)s, %(norm_name)s, NULL, %(name_type)s, "
    "'review', true, %(scope)s::bigint, %(event)s, %(translit)s)"
)
HAS_NAME_SQL = (
    "SELECT 1 FROM ref.entity_name WHERE entity_id = %(entity_id)s AND norm_name = %(norm_name)s "
    "AND name_type = %(name_type)s AND trusted AND valid_to IS NULL "
    "AND scope_binding_id IS NOT DISTINCT FROM %(scope)s::bigint"
)
PROPOSE_SQL = (
    "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
    "VALUES (%s, %s, 'proposed', 1, %s)"
)
APPROVE_SQL = "UPDATE ref.entity SET status = 'active' WHERE entity_id = %s AND status = 'proposed'"
RELATION_SQL = (
    "INSERT INTO ref.entity_relation (subject_id, relation_type, object_id, match_type, "
    "source_code, event_id) VALUES (%s, %s, %s, %s, %s, %s)"
)
HAS_RELATION_SQL = (
    "SELECT 1 FROM ref.entity_relation WHERE subject_id = %s AND relation_type = %s "
    "AND object_id = %s AND valid_to IS NULL"
)


def _name(ref: psycopg.Connection[Any], event_id: int, p: dict[str, Any], name_type: str) -> None:
    params = {
        "entity_id": p["entity_id"],
        "entity_type": p["entity_type"],
        "name": p["name"],
        "norm_name": p["norm_name"],
        "name_type": name_type,
        "scope": p.get("scope_binding_id"),
        "event": event_id,
        "translit": translit_key(p["norm_name"]),
    }
    if not ref.execute(HAS_NAME_SQL, params).fetchone():
        ref.execute(NAME_SQL, params)


def add_alias(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """`alias.add`: a trusted name of an entity, global or scoped to one binding (#120)."""
    _name(ref, event_id, payload, "alias")


def propose_entity(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """`entity.propose`: a `proposed` entity with its one trusted `common` name."""
    ref.execute(PROPOSE_SQL, [payload["entity_id"], payload["entity_type"], event_id])
    _name(ref, event_id, payload, "common")


def approve_entity(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """`entity.approve`: the entity becomes `active`. Fails when it is not a proposed one, so the
    outbox stops there and the reviewer's later events wait (events.py)."""
    done = ref.execute(APPROVE_SQL, [payload["entity_id"]])
    if done.rowcount != 1:
        raise LookupError(
            f"entity {payload['entity_id']} is not a proposed entity. "
            "Fix: check that its `entity.propose` event was applied"
        )


def add_relation(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """`relation.add`: one current `ref.entity_relation` row."""
    key = [payload["subject_id"], payload["relation_type"], payload["object_id"]]
    if not ref.execute(HAS_RELATION_SQL, key).fetchone():
        ref.execute(
            RELATION_SQL,
            [*key, payload.get("match_type"), payload.get("source_code"), event_id],
        )


def register() -> None:
    events.register_handler("alias.add", add_alias)
    events.register_handler("entity.propose", propose_entity)
    events.register_handler("entity.approve", approve_entity)
    events.register_handler("relation.add", add_relation)
