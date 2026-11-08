"""Shared helpers of the P0-S14 contract tests (10-phase-0.md P0-S14: merge suggestions).

The plan names no command for the suggestions. This suite drives `std refdata suggest` in a
subprocess (03 §1.1), like `std refdata seed`; the command name is the one constant `SUGGEST`
(open question, evidence/P0-S14/progress.md). Outcomes are read with the test's own SQL as
`std_admin` (D1). Nothing here imports `standard.*`.

Two kinds of data are used:

- the **full data** (`test_p0_s14_full.py`): `refdb_loaded`, seeded with the entity types the
  rules read (`technology`, `skill`, `field_of_study`);
- a **planted world** (`test_p0_s14_planted.py`): a fresh migrated stdref and stdwork whose
  concepts, entities and names are inserted with the test's own SQL. It fixes every case the rules
  distinguish (type, authority, trust, Wikidata links) without a full load. The planted
  `norm_name` is the lower-case ASCII name: for such names it equals `norm_value` (P0-S03).
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import out
from psycopg.types.json import Jsonb
from support.cli import run_std
from support.containers import WorkDb

SUGGEST = ["refdata", "suggest"]

MERGE_REASONS = ("wikidata_shared_item", "identical_trusted_name")
RELATION_REASONS = ("statcan_cip_iscedf", "name_similarity", "skill_technology_name")

MERGE_SQL = (
    "SELECT suggestion_id, entity_a, entity_b, reason, evidence, status, event_id "
    "FROM work.merge_suggestion ORDER BY suggestion_id"
)
RELATION_SQL = (
    "SELECT suggestion_id, subject_id, object_id, relation_type, reason, score, evidence, status, "
    "event_id FROM work.relation_suggestion ORDER BY suggestion_id"
)
EVENTS_SQL = (
    "SELECT event_id, payload FROM work.decision_event WHERE action = 'merge.suggest' "
    "ORDER BY event_id"
)


def suggest(env: Path) -> subprocess.CompletedProcess[str]:
    return run_std(SUGGEST, env)


def suggest_ok(env: Path) -> subprocess.CompletedProcess[str]:
    r = suggest(env)
    assert r.returncode == 0, f"`std {' '.join(SUGGEST)}` exited {r.returncode}:\n{out(r)[-3000:]}"
    return r


def work_rows(work: WorkDb, text: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        return conn.execute(text, params).fetchall()


def ref_rows(ref_url: str, text: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return conn.execute(text, params).fetchall()


def merge_rows(work: WorkDb) -> list[tuple[Any, ...]]:
    return work_rows(work, MERGE_SQL)


def relation_rows(work: WorkDb) -> list[tuple[Any, ...]]:
    return work_rows(work, RELATION_SQL)


def suggestion_counts(work: WorkDb) -> dict[str, int]:
    """Rows per reason in both suggestion tables (every reason of the plan present)."""
    counts = dict.fromkeys((*MERGE_REASONS, *RELATION_REASONS), 0)
    for reason, n in work_rows(
        work,
        "SELECT reason, count(*) FROM work.merge_suggestion GROUP BY reason "
        "UNION ALL SELECT reason, count(*) FROM work.relation_suggestion GROUP BY reason",
    ):
        counts[reason] = int(n)
    return counts


def suggest_events(work: WorkDb) -> list[tuple[int, dict[str, Any]]]:
    return [(int(e), p) for e, p in work_rows(work, EVENTS_SQL)]


def dump(obj: Any) -> str:
    return json.dumps(obj, default=str)[:2000]


# --------------------------------------------------------------------------- the planted world


@dataclass
class Planter:
    """Inserts concepts, entities, names and Wikidata items into a migrated stdref as
    `std_admin`. An entity is created the way the seed does: one seed concept, one `seed` map row
    (`via = 'seed'`), names with the trust of their kind."""

    ref_url: str = field(repr=False)  # holds the admin password: never in a traceback
    _conn: psycopg.Connection[Any] | None = field(default=None, repr=False)

    def __enter__(self) -> Planter:
        self._conn = psycopg.connect(self.ref_url, autocommit=True)
        return self

    def __exit__(self, *_exc: object) -> None:
        assert self._conn is not None
        self._conn.close()

    @property
    def conn(self) -> psycopg.Connection[Any]:
        assert self._conn is not None
        return self._conn

    def concept(self, authority: str, external_id: str, concept_type: str) -> int:
        row = self.conn.execute(
            "INSERT INTO ref.external_concept (authority_id, external_id, concept_type, status) "
            "SELECT authority_id, %s, %s, 'active' FROM ref.authority WHERE code = %s "
            "RETURNING concept_id",
            [external_id, concept_type, authority],
        ).fetchone()
        assert row is not None, f"authority {authority!r} does not exist"
        return int(row[0])

    def entity(
        self,
        entity_type: str,
        authority: str,
        external_id: str,
        concept_type: str,
        names: list[tuple[str, str, bool, str | None]],
        subtype: str | None = None,
    ) -> int:
        """A new entity seeded from a new concept of `authority`. `names` are
        (name, name_type, trusted, lang); the name is already lower-case ASCII."""
        cid = self.concept(authority, external_id, concept_type)
        row = self.conn.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
        assert row is not None
        eid = int(row[0])
        self.conn.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, subtype, status, seed_concept_id, "
            "created_event_id) VALUES (%s, %s, %s, 'active', %s, 0)",
            [eid, entity_type, subtype, cid],
        )
        self.map(cid, eid)
        for name, name_type, trusted, lang in names:
            assert name == name.lower() and name.isascii(), f"planted name {name!r}"
            self.conn.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, lang, "
                "name_type, source_kind, trusted, source_concept_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'planted', %s, %s)",
                [eid, entity_type, name, name, lang, name_type, trusted, cid],
            )
        return eid

    def map(self, concept_id: int, entity_id: int, via: str = "seed") -> None:
        self.conn.execute(
            "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, "
            "event_id) VALUES (%s, %s, 'exact', %s, 0)",
            [entity_id, concept_id, via],
        )

    def attached_concept(
        self, authority: str, external_id: str, concept_type: str, entity_id: int
    ) -> int:
        """A concept that attaches to an existing entity (a crosswalk chain, P0-S13)."""
        cid = self.concept(authority, external_id, concept_type)
        self.map(cid, entity_id, via="crosswalk:planted")
        return cid

    def wikidata_release(self, items: dict[str, dict[str, list[str]]]) -> None:
        """An active `wikidata` release with one concept per item: QID -> {attribute: [values]}
        (the shape `loaders/wikidata.py` stores)."""
        row = self.conn.execute(
            "INSERT INTO ref.authority_release (authority_id, version, retrieved_at, local_path, "
            "sha256, status) SELECT authority_id, 'planted', now(), '/planted', 'x', 'active' "
            "FROM ref.authority WHERE code = 'wikidata' RETURNING release_id"
        ).fetchone()
        assert row is not None
        release_id = int(row[0])
        for qid, attributes in items.items():
            cid = self.concept("wikidata", qid, "wikidata_item")
            content = {"attributes": attributes, "names": []}
            self.conn.execute(
                "INSERT INTO ref.external_concept_version (concept_id, release_id, content, "
                "content_hash) VALUES (%s, %s, %s, %s)",
                [cid, release_id, Jsonb(content), f"planted-{qid}"],
            )


def pair_set(rows: list[tuple[Any, ...]], reason: str) -> set[tuple[int, int]]:
    """(entity_a, entity_b) of the merge rows with `reason`."""
    return {(int(r[1]), int(r[2])) for r in rows if r[3] == reason}


def ordered(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def iter_pairs(ids: list[int]) -> Iterator[tuple[int, int]]:
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            yield ordered(a, b)
