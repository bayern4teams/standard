"""Shared helpers of the P1-S05 contract tests (20-phase-1.md P1-S05, the Tier-0 matcher).

Two kinds of data, both on the locked `refdb_loaded` fixture (03 §3, §9):

- the **seeded world** (`world_for`): every active release loaded by `std refdata load`, then
  `std refdata seed` (all entity types; idempotent, P0-S13-T07, and cached in the volume). The
  read-only tests T01-T05, T11 and T12 and the suspected-value test run on it.
- the **sandbox** (`sandbox`): a transaction on stdref and one on stdwork, both rolled back at the
  end, in which a test plants entities, names, redirects, rejections and policy versions with its
  own SQL. T06-T10 and the other rule tests use it, so the cached volume never changes. Planted
  entities take negative IDs, so `ref.entity_id_seq` is never touched.

Expected values come from the plan's text and from the test's own SQL over stdref (L2); nothing
here imports `standard.*`: a test imports the code under test inside its body (03 §2).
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
from psycopg.rows import dict_row
from support.cli import run_std
from support.containers import PgServer, write_env

Conn = psycopg.Connection[Any]

# 20-phase-1.md P1-S05 T01 and T02 (ground-truth-guide.md §6.3).
ESCO_SOFTWARE_DEVELOPER = (
    "http://data.europa.eu/esco/occupation/f2b15a0e-e65a-438a-affb-29b9d50b77d1"
)
ONET_SOFTWARE_DEVELOPERS = "15-1252.00"
GEONAMES_PARIS_FR = "2988507"
GEONAMES_PARIS_TX = "4717560"
MICROSOFT_LEI = "INR2EJN1ERAN0W5ZP974"
CODE_621 = "621"

# #121: the plan's thresholds, restated from 20-phase-1.md P1-S05 (the test's own copy).
SUSPECT_CHARS = 120
SUSPECT_TOKENS = 12
NOT_SUSPECTED = ("field_of_study", "skill")


@dataclass
class World:
    server: PgServer

    def ref(self, *, admin: bool = False) -> Conn:
        """A connection to stdref: as `std_app` (what the app runs as) or as `std_admin`."""
        url = self.server.admin_url("stdref") if admin else self.server.app_url("stdref")
        return psycopg.connect(url, autocommit=True)

    def work(self, *, admin: bool = False) -> Conn:
        url = self.server.admin_url("stdwork") if admin else self.server.app_url("stdwork")
        return psycopg.connect(url, autocommit=True)


_WORLDS: dict[int, World] = {}


def world_for(refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory) -> World:
    """Seed every entity type once per test session (idempotent; slow only on a new volume)."""
    if refdb_loaded.port not in _WORLDS:
        env = write_env(tmp_path_factory.mktemp("p1s05-world"), refdb=refdb_loaded)
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n"
            f"{(seeded.stdout + seeded.stderr)[-3000:]}"
        )
        _WORLDS[refdb_loaded.port] = World(refdb_loaded)
    return _WORLDS[refdb_loaded.port]


# --------------------------------------------------------------------------- oracle SQL (stdref)

# The trusted, global, current names of a type with this normalized text, resolved through the
# redirects, kept when the survivor is active. Written for the test; the matcher has its own.
ORACLE_SET_SQL = (
    "SELECT DISTINCT s.entity_id FROM ref.entity_name n "
    "JOIN ref.entity e ON e.entity_id = n.entity_id "
    "JOIN ref.entity s ON s.entity_id = public_api.resolve(e.entity_id) "
    "WHERE n.entity_type = %s AND n.norm_name = %s AND n.valid_to IS NULL AND n.trusted "
    "AND n.scope_binding_id IS NULL AND e.status IN ('active', 'merged') "
    "AND s.status = 'active' ORDER BY s.entity_id"
)
# The oracle for many (type, norm_name) pairs at once: pair index -> distinct entity count.
ORACLE_COUNTS_SQL = (
    "SELECT q.i, count(DISTINCT s.entity_id) FROM unnest(%s::text[], %s::text[]) "
    "WITH ORDINALITY AS q(t, v, i) "
    "JOIN ref.entity_name n ON n.entity_type = q.t AND n.norm_name = q.v "
    "AND n.valid_to IS NULL AND n.trusted AND n.scope_binding_id IS NULL "
    "JOIN ref.entity e ON e.entity_id = n.entity_id "
    "JOIN ref.entity s ON s.entity_id = public_api.resolve(e.entity_id) "
    "WHERE e.status IN ('active', 'merged') AND s.status = 'active' GROUP BY q.i"
)
ENTITY_OF_CONCEPT_SQL = (
    "SELECT m.entity_id FROM ref.entity_external_map m "
    "JOIN ref.external_concept c ON c.concept_id = m.concept_id "
    "JOIN ref.authority a ON a.authority_id = c.authority_id "
    "WHERE a.code = %s AND c.external_id = %s AND m.valid_to IS NULL AND m.match_type = 'exact'"
)
WITH_ATTRIBUTE_SQL = (
    "SELECT DISTINCT entity_id FROM ref.entity_attribute WHERE entity_id = ANY(%s) AND key = %s "
    "AND value = %s AND valid_to IS NULL ORDER BY entity_id"
)
NAME_TYPES_SQL = (
    "SELECT DISTINCT name_type FROM ref.entity_name WHERE entity_id = %s AND entity_type = %s "
    "AND norm_name = %s AND valid_to IS NULL AND trusted AND scope_binding_id IS NULL"
)


def oracle_set(ref: Conn, entity_type: str, norm_name: str) -> list[int]:
    return [r[0] for r in ref.execute(ORACLE_SET_SQL, [entity_type, norm_name]).fetchall()]


def entity_of(ref: Conn, authority: str, external_id: str) -> int:
    rows = ref.execute(ENTITY_OF_CONCEPT_SQL, [authority, external_id]).fetchall()
    assert len(rows) == 1, f"entities of {authority} {external_id}: {rows}"
    return int(rows[0][0])


def with_attribute(ref: Conn, entity_ids: list[int], key: str, value: str) -> list[int]:
    rows = ref.execute(WITH_ATTRIBUTE_SQL, [entity_ids, key, value]).fetchall()
    return [r[0] for r in rows]


def suspected(display_value: str, entity_type: str) -> bool:
    """The plan's rule (#121), restated: over 120 characters or over 12 tokens, not for the
    types in NOT_SUSPECTED."""
    import re

    if entity_type in NOT_SUSPECTED:
        return False
    return len(display_value) > SUSPECT_CHARS or len(re.findall(r"\w+", display_value)) > (
        SUSPECT_TOKENS
    )


# --------------------------------------------------------------------------- policy and binding


def binding(binding_id: int, entity_type: str) -> dict[str, Any]:
    """The binding as `decide` receives it: its ID and entity type (a row of work.source_binding
    has more columns; the matcher reads these two)."""
    return {"binding_id": binding_id, "entity_type": entity_type}


def policy_of(work: Conn, entity_type: str) -> dict[str, Any]:
    """The current row of work.match_policy for the type, as a dict."""
    with work.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM work.match_policy WHERE entity_type = %s", [entity_type])
        row = cur.fetchone()
    assert row is not None, f"no policy row for {entity_type}"
    return dict(row)


# --------------------------------------------------------------------------- sandbox


@dataclass
class Sandbox:
    ref: Conn
    work: Conn
    _ids: Iterator[int]

    def unique(self, prefix: str = "zz p1s05") -> str:
        """A lower-case ASCII name no loaded release has."""
        return f"{prefix} {uuid.uuid4().hex[:12]}"

    def entity(
        self,
        entity_type: str,
        names: list[tuple[str, ...]] | None = None,
        *,
        status: str = "active",
        version: int = 1,
        attributes: dict[str, str | list[str]] | None = None,
    ) -> int:
        """Plant an entity. `names` are (norm_name, name_type, trusted[, scope_binding_id]);
        the name text equals the normalized name."""
        entity_id = next(self._ids)
        self.ref.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
            "VALUES (%s, %s, %s, %s, 0)",
            [entity_id, entity_type, status, version],
        )
        for name in names or []:
            norm, name_type, trusted, *scope = name
            self.ref.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
                "source_kind, trusted, scope_binding_id) "
                "VALUES (%s, %s, %s, %s, %s, 'p1s05', %s, %s)",
                [
                    entity_id,
                    entity_type,
                    norm,
                    norm,
                    name_type,
                    trusted,
                    scope[0] if scope else None,
                ],
            )
        for key, value in (attributes or {}).items():
            for v in [value] if isinstance(value, str) else value:
                self.ref.execute(
                    "INSERT INTO ref.entity_attribute (entity_id, key, value) VALUES (%s, %s, %s)",
                    [entity_id, key, v],
                )
        return entity_id

    def merge(self, old: int, new: int) -> None:
        """Record that `old` is merged into `new`: status and redirect row."""
        self.ref.execute("UPDATE ref.entity SET status = 'merged' WHERE entity_id = %s", [old])
        self.ref.execute(
            "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) "
            "VALUES (%s, %s, 0)",
            [old, new],
        )

    def event_id(self) -> int:
        """An existing work.decision_event (a seed event of P1-S01) for the FK of a planted row."""
        row = self.work.execute("SELECT min(event_id) FROM work.decision_event").fetchone()
        assert row is not None and row[0] is not None, "stdwork has no decision_event"
        return int(row[0])

    def reject(
        self,
        norm_value: str,
        entity_type: str,
        entity_id: int,
        entity_version: int,
        *,
        binding_id: int | None = None,
        context_hash: str | None = None,
    ) -> None:
        self.work.execute(
            "INSERT INTO work.candidate_rejection (norm_value, entity_type, scope_binding_id, "
            "scope_context_hash, entity_id, entity_version, event_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            [
                norm_value,
                entity_type,
                binding_id,
                context_hash,
                entity_id,
                entity_version,
                self.event_id(),
            ],
        )

    def pause(self, entity_type: str) -> dict[str, Any]:
        """Append a policy version with tier0_paused = true (the table is append-only) and return
        the type's current policy row."""
        self.work.execute(
            "INSERT INTO work.match_policy_version (entity_type, version, error_target, "
            "audit_rate, enabled_tiers, tier0_paused, event_id) "
            "SELECT entity_type, version + 1, error_target, audit_rate, enabled_tiers, true, %s "
            "FROM work.match_policy WHERE entity_type = %s",
            [self.event_id(), entity_type],
        )
        return policy_of(self.work, entity_type)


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
