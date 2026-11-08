"""A small generated world in the shared session `stdref` for the P0-S15 contract tests.

Rows are written as `std_admin` (setup, not the code under test) and removed again by `drop`, so
the session `stdref` is as the fixture left it (P0-S05's tests do the same). Every name, ID and
flag is drawn from the seeded generator; the expected view contents are computed by the tests from
these specs and the plan's rules (10-phase-0.md P0-S15: current rows only, no scoped aliases).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

import psycopg
from support.gen import rand_name

PUBLIC_VIEWS = (
    "entity",
    "entity_name",
    "entity_relation",
    "external_id",
    "redirect",
    "contract_version",
)

# The plan's view definitions, column by column (10-phase-0.md P0-S15).
VIEW_COLUMNS = {
    "entity": ["entity_id", "current_entity_id", "entity_type", "subtype", "status", "version"],
    "entity_name": ["entity_id", "name", "lang", "name_type", "trusted"],
    "entity_relation": ["subject_id", "relation_type", "object_id", "match_type"],
    "external_id": ["entity_id", "authority", "external_id", "match_type"],
    "redirect": ["old_entity_id", "current_entity_id"],
    "contract_version": ["major", "minor"],
}

NAME_TYPES = ("legal", "common", "short", "full", "former", "alias", "abbreviation", "code")
MATCH_TYPES = ("exact", "value_narrower", "value_broader", "related")


@dataclass
class NameSpec:
    entity_id: int
    name: str
    lang: str | None
    name_type: str
    trusted: bool
    scoped: bool  # scope_binding_id not null: internal, not public
    retired: bool  # valid_to not null: not current

    @property
    def public(self) -> bool:
        return not self.scoped and not self.retired

    def row(self, entity_id: int | None = None) -> tuple[Any, ...]:
        eid = self.entity_id if entity_id is None else entity_id
        return (eid, self.name, self.lang, self.name_type, self.trusted)


@dataclass
class World:
    entity_ids: list[int]
    names: list[NameSpec] = field(default_factory=list)
    # (subject, type, object, match_type, current)
    relations: list[tuple[int, str, int, str | None, bool]] = field(default_factory=list)
    # (entity, authority code, external_id, match_type, current)
    externals: list[tuple[int, str, str, str, bool]] = field(default_factory=list)
    concept_ids: list[int] = field(default_factory=list)


def new_entities(conn: psycopg.Connection[Any], n: int, status: str = "active") -> list[int]:
    ids = [
        r[0]
        for r in conn.execute(
            "SELECT nextval('ref.entity_id_seq') FROM generate_series(1, %s)", [n]
        )
    ]
    for eid in ids:
        conn.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, subtype, status, created_event_id) "
            "VALUES (%s, 'skill', %s, %s, 0)",
            [eid, f"s{eid}", status],
        )
    return ids


def add_name(
    conn: psycopg.Connection[Any],
    rng: random.Random,
    entity_id: int,
    *,
    scoped: bool = False,
    retired: bool = False,
) -> NameSpec:
    spec = NameSpec(
        entity_id,
        rand_name(rng),
        rng.choice([None, "en", "de", "el", "ja"]),
        rng.choice(NAME_TYPES),
        rng.random() < 0.5,
        scoped,
        retired,
    )
    conn.execute(
        "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, lang, name_type, "
        "source_kind, trusted, scope_binding_id, valid_from, valid_to) "
        "VALUES (%s, 'skill', %s, %s, %s, %s, 'p0_s15', %s, %s, "
        "now() - interval '2 days', CASE WHEN %s THEN now() - interval '1 day' END)",
        [
            entity_id,
            spec.name,
            spec.name.lower(),
            spec.lang,
            spec.name_type,
            spec.trusted,
            77 if scoped else None,
            retired,
        ],
    )
    return spec


def make_world(conn: psycopg.Connection[Any], rng: random.Random) -> World:
    """Two entities with current, scoped and retired names, relations and external IDs."""
    a, b = new_entities(conn, 2)
    w = World([a, b])
    for eid in (a, b):
        w.names += [add_name(conn, rng, eid) for _ in range(rng.randint(1, 3))]
        w.names.append(add_name(conn, rng, eid, scoped=True))
        w.names.append(add_name(conn, rng, eid, retired=True))
    for rtype, current in (("parent", True), ("crosswalk", False)):
        mt = rng.choice([*MATCH_TYPES, None])
        conn.execute(
            "INSERT INTO ref.entity_relation (subject_id, relation_type, object_id, match_type, "
            "event_id, valid_from, valid_to) VALUES (%s, %s, %s, %s, 0, now() - interval '2 days', "
            "CASE WHEN %s THEN NULL ELSE now() - interval '1 day' END)",
            [a, rtype, b, mt, current],
        )
        w.relations.append((a, rtype, b, mt, current))
    authorities = conn.execute("SELECT authority_id, code FROM ref.authority").fetchall()
    for current in (True, False):
        auth_id, code = rng.choice(authorities)
        ext = f"p0s15-{rng.randrange(10**9)}"
        (cid,) = conn.execute(
            "INSERT INTO ref.external_concept (authority_id, external_id, concept_type, status) "
            "VALUES (%s, %s, 'skill', 'active') RETURNING concept_id",
            [auth_id, ext],
        ).fetchone() or (None,)
        w.concept_ids.append(cid)
        mt = rng.choice(MATCH_TYPES)
        conn.execute(
            "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, "
            "event_id, valid_from, valid_to) VALUES (%s, %s, %s, 'seed', 0, "
            "now() - interval '2 days', CASE WHEN %s THEN NULL ELSE now() - interval '1 day' END)",
            [a, cid, mt, current],
        )
        w.externals.append((a, code, ext, mt, current))
    return w


def drop(conn: psycopg.Connection[Any], entity_ids: list[int], concept_ids: list[int]) -> None:
    """Remove every row of these entities (and the concepts), children first."""
    p = [entity_ids]
    conn.execute(
        "DELETE FROM ref.entity_redirect WHERE old_entity_id = ANY(%s) OR new_entity_id = ANY(%s)",
        [entity_ids, entity_ids],
    )
    conn.execute(
        "DELETE FROM ref.entity_relation WHERE subject_id = ANY(%s) OR object_id = ANY(%s)",
        [entity_ids, entity_ids],
    )
    conn.execute("DELETE FROM ref.entity_external_map WHERE entity_id = ANY(%s)", p)
    conn.execute("DELETE FROM ref.entity_name WHERE entity_id = ANY(%s)", p)
    conn.execute("DELETE FROM ref.entity WHERE entity_id = ANY(%s)", p)
    conn.execute("DELETE FROM ref.external_concept WHERE concept_id = ANY(%s)", [concept_ids])
