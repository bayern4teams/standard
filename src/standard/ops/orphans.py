"""`std ops orphan-check` (40-phase-3.md P3-S08; D20a, D33): the nightly check of the references
that no foreign key guards, because stdref and stdwork are two databases.

It lists, for each check, how many referenced IDs do not exist and up to 100 of them. The IDs are
never deleted or reused (D33), so a correct system reports 0. The one write besides the event
`ops.orphan_check` is the documented repair of the crash window (P0-S05): an event in
`ref.applied_event` whose `work.outbox_state.applied_at` is empty gets it filled.

The plan names no payload format (owner item): the payload is `{check name: {"count": n, "ids":
[...]}}`, with `ids` the missing IDs (at most 100, lowest first) and `count` all of them.
ponytail: the referenced IDs of one check are read into a Python set and tested with one array
query, fine to a few million IDs; stream and batch them beyond that.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg import sql

from standard import events
from standard.config import Settings
from standard.db.ident import pg_ident

ACTOR = events.Actor("std ops orphan-check", "system")
ACTION = "ops.orphan_check"
LIST_CAP = 100  # plan: "counts plus up to 100 IDs each"

# stdwork -> stdref (plan item 1): (check name, table, column); every one must be an entity_id.
WORK_ENTITY_REFS = (
    ("value_mapping.entity_id", "value_mapping", "entity_id"),
    ("suggestion.entity_id", "suggestion", "entity_id"),
    ("candidate_rejection.entity_id", "candidate_rejection", "entity_id"),
    ("merge_suggestion.entity_a", "merge_suggestion", "entity_a"),
    ("merge_suggestion.entity_b", "merge_suggestion", "entity_b"),
    ("relation_suggestion.subject_id", "relation_suggestion", "subject_id"),
    ("relation_suggestion.object_id", "relation_suggestion", "object_id"),
    ("release_impact_item.entity_id", "release_impact_item", "entity_id"),
)
# `audit_item` has no entity of its own: its mapping's entity_id is the value_mapping check.
CANDIDATE_NAME_SQL = (
    "SELECT DISTINCT (c ->> 'name_id')::bigint FROM work.value_mapping m, "
    "jsonb_array_elements(m.candidates) c WHERE jsonb_typeof(m.candidates) = 'array' "
    "AND c ->> 'name_id' IS NOT NULL"
)
# stdref -> stdwork (plan item 2): (check name, table, column, extra filter). A name or relation
# of a release is not made by a decision event, so only rows without `source_release_id` count.
REF_EVENT_REFS = (
    ("entity.created_event_id", "entity", "created_event_id", ""),
    ("entity_name.event_id", "entity_name", "event_id", " AND source_release_id IS NULL"),
    ("entity_relation.event_id", "entity_relation", "event_id", " AND source_release_id IS NULL"),
    ("entity_external_map.event_id", "entity_external_map", "event_id", ""),
    ("entity_redirect.event_id", "entity_redirect", "event_id", ""),
    ("entity_split.event_id", "entity_split", "event_id", ""),
    ("applied_event.event_id", "applied_event", "event_id", ""),
)

UNAPPLIED_SQL = "SELECT event_id FROM work.outbox_state WHERE applied_at IS NULL ORDER BY event_id"
APPLIED_IN_REF_SQL = "SELECT event_id FROM ref.applied_event WHERE event_id = ANY(%s)"
REPAIR_SQL = "UPDATE work.outbox_state SET applied_at = now() WHERE event_id = ANY(%s)"
OLD_UNAPPLIED_SQL = (  # `outbox_state` rows exist only for actions with `applies_to_ref`
    "SELECT o.event_id FROM work.outbox_state o JOIN work.decision_event e USING (event_id) "
    "WHERE o.applied_at IS NULL AND e.at < now() - interval '1 hour' ORDER BY o.event_id"
)
ENTITY_EXIST_SQL = "SELECT entity_id FROM ref.entity WHERE entity_id = ANY(%s)"
NAME_EXIST_SQL = "SELECT name_id FROM ref.entity_name WHERE name_id = ANY(%s)"
EVENT_EXIST_SQL = "SELECT event_id FROM work.decision_event WHERE event_id = ANY(%s)"


def _column(conn: psycopg.Connection[Any], query: str | sql.SQL | sql.Composed) -> list[int]:
    return [int(r[0]) for r in conn.execute(query).fetchall()]


def _missing(wanted: list[int], conn: psycopg.Connection[Any], exist_sql: str) -> list[int]:
    """The IDs of `wanted` that the query finds in `conn`'s database nowhere, lowest first."""
    found = {int(r[0]) for r in conn.execute(exist_sql, [wanted]).fetchall()}
    return sorted(set(wanted) - found)


def _entry(ids: list[int]) -> dict[str, Any]:
    return {"count": len(ids), "ids": ids[:LIST_CAP]}


def check(settings: Settings) -> tuple[dict[str, dict[str, Any]], int]:
    """Run every check, repair the crash window, record the event. Returns (report, event ID)."""
    with (
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
    ):
        # One applier at a time, so that the repair cannot meet a live `std events apply`.
        events.take_applier_lock(work, settings)
        report: dict[str, dict[str, Any]] = {}
        for name, table, column in WORK_ENTITY_REFS:
            query = sql.SQL("SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL").format(
                c=pg_ident(column), t=pg_ident("work", table)
            )
            report[name] = _entry(_missing(_column(work, query), ref, ENTITY_EXIST_SQL))
        names = _column(work, CANDIDATE_NAME_SQL)
        report["candidates.name_id"] = _entry(_missing(names, ref, NAME_EXIST_SQL))
        for name, table, column, extra in REF_EVENT_REFS:
            query = sql.SQL("SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL").format(
                c=pg_ident(column), t=pg_ident("ref", table)
            ) + sql.SQL(extra)
            report[name] = _entry(_missing(_column(ref, query), work, EVENT_EXIST_SQL))

        # Outbox: repair the crash window first, so that a repaired event is not also "unapplied".
        unapplied = _column(work, UNAPPLIED_SQL)
        repaired = (
            [int(r[0]) for r in ref.execute(APPLIED_IN_REF_SQL, [unapplied]).fetchall()]
            if unapplied
            else []
        )
        if repaired:
            work.execute(REPAIR_SQL, [repaired])
        report["outbox.repaired"] = _entry(sorted(repaired))
        report["outbox.unapplied_over_1_hour"] = _entry(_column(work, OLD_UNAPPLIED_SQL))

        event_id = events.record(work, ACTOR, ACTION, "ops", "orphan-check", payload=report)
        work.commit()
    return report, event_id
