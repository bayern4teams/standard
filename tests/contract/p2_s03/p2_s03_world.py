"""Shared helpers of the P2-S03 contract tests (30-phase-2.md P2-S03, tier 1 lexical retrieval).

The plan names the file `match/tier1.py`, the key `org_key(v)`, the migration column
`ref.entity_name.translit_name` and the output `work.candidate_set(stage='retrieved')`. It names no
function, signature or command. The surface the tests use is the smallest one that follows
`match/tier0.py` (pure functions over lookups, connections passed in, no state); each choice is a
question in progress.md:

- `org_key(value, forms) -> str` in `standard.match.tier1`, a pure function: `forms` are the legal
  forms (abbreviations, local and transliterated names, any spelling) and `value` the organization
  name. It returns the normalized value (`norm_value`) with ONE form removed as whole
  space-separated tokens, at the start or at the end of the name; a form may be several tokens.
- `legal_forms(ref, country) -> list[str]` in `standard.match.tier1`: the normalized forms of
  `ref.legal_form` (abbreviations, local name, transliterated name) of the active ELF release, for
  one country, or for all countries when `country` is None.
- `retrieve(ref, work, *, binding, norm_value, context, policy) -> list[dict]` in
  `standard.match.tier1`: the lexical candidates, at most 50, one per surviving entity (resolved
  through `public_api.resolve`, best name and score kept), ordered by score descending. Each dict
  is `{"entity_id", "name_id", "lexical"}`, the shape of the first keys of a
  `work.candidate_set.candidates` item. `binding` holds `binding_id` and `entity_type` (as for
  tier 0), `context` is the value's context dict (key `country` blocks), and `policy` needs only
  the key `trgm_threshold` (None: the statement is skipped). `retrieve` writes nothing.
- `save_retrieved(work, value_id, ref_fingerprint, candidates) -> None` in `standard.match.tier1`:
  stores the list in `work.candidate_set` with stage `retrieved`.

Expected values come from the plan's text, from the test's own SQL over stdref (pg_trgm's own
`similarity`, the entity attributes) and from the test's own calculation; nothing here imports
`standard.*` at module level (03 §2).

Two kinds of data, as in P1-S05 (`tests/contract/p1_s05/p1_s05_world.py`, copied here because a
test folder may not import another step's helper module):

- the **seeded world** (`world_for`) on the locked `refdb_loaded`: T01-T04.
- the **sandbox** (`sandbox`) on the locked `refdb`, which holds no reference data: a transaction on
  stdref and one on stdwork, both rolled back at the end, in which a test plants entities, names,
  rejections and legal forms with its own SQL (T05-T06 and the extra tests X). Planted entities
  take negative IDs, so `ref.entity_id_seq` is never touched.
"""

from __future__ import annotations

import contextlib
import itertools
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import psycopg
import pytest
from support.cli import run_std
from support.containers import PgServer, write_env

Conn = psycopg.Connection[Any]

MICROSOFT_LEI = "INR2EJN1ERAN0W5ZP974"  # 30-phase-2.md P2-S03 T02
GEONAMES_MOSCOW = "524901"  # geonameid of Moskva, Russia (T04)
GEONAMES_PARIS_FR = "2988507"  # as in P1-S05
B1, B2 = 7301, 7302  # binding IDs; stdwork has no row for them (no FK on the scope columns)
SEED = 20261115  # T01 and T05 sampling seed, printed by the tests (L6)
LIMIT = 50  # 30-phase-2.md P2-S03: up to 50 entities


@dataclass
class World:
    server: PgServer

    def ref(self) -> Conn:
        """A connection to stdref as `std_app`, what the app runs as."""
        return psycopg.connect(self.server.app_url("stdref"), autocommit=True)

    def work(self) -> Conn:
        return psycopg.connect(self.server.app_url("stdwork"), autocommit=True)


_WORLDS: dict[int, World] = {}


def world_for(refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory) -> World:
    """Seed every entity type once per test session (idempotent; slow only on a new volume)."""
    if refdb_loaded.port not in _WORLDS:
        env = write_env(tmp_path_factory.mktemp("p2s03-world"), refdb=refdb_loaded)
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n"
            f"{(seeded.stdout + seeded.stderr)[-3000:]}"
        )
        _WORLDS[refdb_loaded.port] = World(refdb_loaded)
    return _WORLDS[refdb_loaded.port]


# --------------------------------------------------------------------------- oracle SQL (stdref)

ENTITY_OF_CONCEPT_SQL = (
    "SELECT m.entity_id FROM ref.entity_external_map m "
    "JOIN ref.external_concept c ON c.concept_id = m.concept_id "
    "JOIN ref.authority a ON a.authority_id = c.authority_id "
    "WHERE a.code = %s AND c.external_id = %s AND m.valid_to IS NULL AND m.match_type = 'exact'"
)
COUNTRIES_SQL = (
    "SELECT entity_id, value FROM ref.entity_attribute "
    "WHERE entity_id = ANY(%s) AND key = 'country' AND valid_to IS NULL"
)


def entity_of(ref: Conn, authority: str, external_id: str) -> int:
    rows = ref.execute(ENTITY_OF_CONCEPT_SQL, [authority, external_id]).fetchall()
    assert len(rows) == 1, f"entities of {authority} {external_id}: {rows}"
    return int(rows[0][0])


def countries_of(ref: Conn, entity_ids: list[int]) -> dict[int, set[str]]:
    """The current `country` attribute values of each entity (empty set when it has none)."""
    out: dict[int, set[str]] = {e: set() for e in entity_ids}
    for eid, value in ref.execute(COUNTRIES_SQL, [entity_ids]).fetchall():
        out[eid].add(value)
    return out


def ids_of(candidates: list[dict[str, Any]]) -> list[int]:
    return [int(c["entity_id"]) for c in candidates]


def binding(binding_id: int, entity_type: str) -> dict[str, Any]:
    """The binding as tier 0 receives it: its ID and entity type."""
    return {"binding_id": binding_id, "entity_type": entity_type}


def retrieve(
    ref: Conn,
    work: Conn,
    entity_type: str,
    norm: str,
    *,
    context: dict[str, Any] | None = None,
    binding_id: int = B1,
    threshold: float | None = None,
) -> list[dict[str, Any]]:
    """`standard.match.tier1.retrieve` for a binding of the type (policy: only the threshold)."""
    from standard.match.tier1 import retrieve as tier1_retrieve

    return tier1_retrieve(
        ref,
        work,
        binding=binding(binding_id, entity_type),
        norm_value=norm,
        context=context or {},
        policy={"trgm_threshold": threshold},
    )


# --------------------------------------------------------------------------- sandbox


@dataclass
class Sandbox:
    ref: Conn
    work: Conn
    _ids: Iterator[int]

    def unique(self, prefix: str = "zz p2s03") -> str:
        """A lower-case ASCII name no loaded release has."""
        return f"{prefix} {uuid.uuid4().hex[:12]}"

    def entity(
        self,
        entity_type: str,
        names: list[tuple[Any, ...]] | None = None,
        *,
        attributes: dict[str, str] | None = None,
    ) -> int:
        """Plant an active entity. `names` are (norm_name, trusted[, scope_binding_id
        [, translit_name]]); the name text equals the normalized name, the type is `alias`.
        `translit_name` is written only when given, so a test that does not need the column of
        stdref/0009 does not depend on it."""
        entity_id = next(self._ids)
        self.ref.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
            "VALUES (%s, %s, 'active', 1, 0)",
            [entity_id, entity_type],
        )
        for norm, trusted, *rest in names or []:
            scope = rest[0] if rest else None
            self.ref.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
                "source_kind, trusted, scope_binding_id) "
                "VALUES (%s, %s, %s, %s, 'alias', 'p2s03', %s, %s)",
                [entity_id, entity_type, norm, norm, trusted, scope],
            )
            if len(rest) > 1:
                self.ref.execute(
                    "UPDATE ref.entity_name SET translit_name = %s "
                    "WHERE entity_id = %s AND norm_name = %s",
                    [rest[1], entity_id, norm],
                )
        for key, value in (attributes or {}).items():
            self.ref.execute(
                "INSERT INTO ref.entity_attribute (entity_id, key, value) VALUES (%s, %s, %s)",
                [entity_id, key, value],
            )
        return entity_id

    def name_id(self, entity_id: int, norm: str) -> int:
        row = self.ref.execute(
            "SELECT name_id FROM ref.entity_name WHERE entity_id = %s AND norm_name = %s",
            [entity_id, norm],
        ).fetchone()
        assert row is not None, f"planted name {norm!r} of {entity_id} missing"
        return int(row[0])

    def event_id(self) -> int:
        """An existing work.decision_event (a seed event of P1-S01) for the FK of a planted row."""
        row = self.work.execute("SELECT min(event_id) FROM work.decision_event").fetchone()
        assert row is not None and row[0] is not None, "stdwork has no decision_event"
        return int(row[0])

    def reject(
        self, norm_value: str, entity_type: str, entity_id: int, *, binding_id: int | None = None
    ) -> None:
        """#13: a rejection of the value for the entity at version 1, global or of one binding."""
        self.work.execute(
            "INSERT INTO work.candidate_rejection (norm_value, entity_type, scope_binding_id, "
            "scope_context_hash, entity_id, entity_version, event_id) "
            "VALUES (%s, %s, %s, NULL, %s, 1, %s)",
            [norm_value, entity_type, binding_id, entity_id, self.event_id()],
        )

    def value(self, entity_type: str, norm: str) -> int:
        """A source database, a binding of the type and one observed value; returns the value_id
        (the foreign key of work.candidate_set)."""
        db = self.work.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) "
            "RETURNING db_id",
            [self.unique("p2s03db"), "P2S03" + uuid.uuid4().hex[:8].upper()],
        ).fetchone()
        assert db is not None
        bnd = self.work.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, status, event_id) "
            "VALUES (%s, 'public', 't', 'c', 'text', %s, 'suggested', %s) RETURNING binding_id",
            [db[0], entity_type, self.event_id()],
        ).fetchone()
        assert bnd is not None
        val = self.work.execute(
            "INSERT INTO work.observed_value "
            "(binding_id, norm_value, context_hash, display_value, occurrences) "
            "VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
            [bnd[0], norm, norm],
        ).fetchone()
        assert val is not None
        return int(val[0])


@contextlib.contextmanager
def sandbox(server: PgServer) -> Iterator[Sandbox]:
    """Admin transactions on stdref and stdwork, rolled back at the end."""
    ids = itertools.count(-10_000_000, -1)
    ref = psycopg.connect(server.admin_url("stdref"))
    work = psycopg.connect(server.admin_url("stdwork"))
    try:
        yield Sandbox(ref, work, ids)
    finally:
        ref.rollback()
        work.rollback()
        ref.close()
        work.close()
