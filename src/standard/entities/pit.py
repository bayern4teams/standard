"""`std entity at --binding B --value V [--context JSON] --date D` (40-phase-3.md P3-S07; D33, #19).

The state of one observed value at a date, read from the append-only history:

- `mapping`: the `work.value_mapping` row valid at D (`valid_from <= D < valid_to`).
- `entity`: `as_written` is the entity the run or a reviewer wrote for the value: the latest mapping
  row at D that is not a `propagation` row (those only follow a merge or a split), so a merged
  entity is still named as it was written. `survivor` follows the `ref.entity_redirect` rows with
  `at <= D` from there; `redirects` lists them.
- `names`: the names of both entities valid at D that this binding may see (global or scoped to it).
- `events`: the events involved: those of the mapping rows and of the redirects.

ponytail: the answer is as exact as the history. A value never seen by `std run` is an error; the
names are not capped (a skill has some tens).
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from standard.config import Settings
from standard.norm import norm_value
from standard.values.stream import context_hash

VALUE_SQL = (
    "SELECT value_id FROM work.observed_value WHERE binding_id = %s "
    "AND work.text_sha256(norm_value) = work.text_sha256(%s) AND norm_value = %s "
    "AND context_hash = %s"
)
MAPPINGS_SQL = (
    "SELECT mapping_id, state, entity_id, match_type, method, event_id, valid_from, valid_to "
    "FROM work.value_mapping WHERE value_id = %s AND valid_from <= %s "
    "ORDER BY valid_from, mapping_id"
)
EVENTS_SQL = (
    "SELECT event_id, action, actor, actor_type, at FROM work.decision_event "
    "WHERE event_id = ANY(%s) ORDER BY event_id"
)
REDIRECT_SQL = (
    "SELECT old_entity_id, new_entity_id, event_id, at FROM ref.entity_redirect "
    "WHERE old_entity_id = %s AND at <= %s"
)
NAMES_SQL = (
    "SELECT name_id, entity_id, name, name_type, valid_from, valid_to FROM ref.entity_name "
    "WHERE entity_id = ANY(%s) AND valid_from <= %s AND (valid_to IS NULL OR %s < valid_to) "
    "AND (scope_binding_id IS NULL OR scope_binding_id = %s) ORDER BY entity_id, name_id"
)


class PitError(Exception):
    """A question that cannot be answered. The message says how to fix it (J11)."""


def at(
    settings: Settings, binding_id: int, value: str, context: dict[str, Any], when: datetime
) -> dict[str, Any]:
    """The answer as a JSON-ready dict (the command prints it, the tests call the command)."""
    if when.tzinfo is None or when.utcoffset() is None:
        # Owner decision 2026-11-18 item (10): a --date without an explicit offset is rejected,
        # before any DB work, with the one-line error the CLI prints for a PitError.
        raise PitError(
            f"--date {when.isoformat()} has no offset. Fix: pass an explicit UTC offset or Z, "
            "e.g. 2026-11-18T10:00+01:00"
        )
    with (
        psycopg.connect(settings.std_work_url.get_secret_value(), row_factory=dict_row) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value(), row_factory=dict_row) as ref,
    ):
        norm = norm_value(value)
        found = work.execute(VALUE_SQL, [binding_id, norm, norm, context_hash(context)]).fetchone()
        if found is None:
            raise PitError(
                f"binding {binding_id} has no value {norm!r} with this context. Fix: check the "
                "binding and the spelling, pass --context as the binding's context JSON, and run "
                f"`std run --binding {binding_id}` if the value is new"
            )
        history = work.execute(MAPPINGS_SQL, [found["value_id"], when]).fetchall()
        valid = [m for m in history if m["valid_to"] is None or when < m["valid_to"]]
        written = [m for m in history if m["method"] != "propagation"][-1:]
        entity = written[0]["entity_id"] if written else None
        redirects, survivor = [], entity
        while survivor is not None and (
            r := ref.execute(REDIRECT_SQL, [survivor, when]).fetchone()
        ):
            redirects.append(r)
            survivor = r["new_entity_id"]
        names = (
            ref.execute(
                NAMES_SQL, [[e for e in (entity, survivor) if e], when, when, binding_id]
            ).fetchall()
            if entity is not None
            else []
        )
        event_ids = {m["event_id"] for m in (*valid, *written)} | {r["event_id"] for r in redirects}
        involved = work.execute(EVENTS_SQL, [sorted(event_ids)]).fetchall()
    return {
        "binding_id": binding_id,
        "value": norm,
        "date": when.isoformat(),
        "mapping": valid[-1] if valid else None,
        "entity": {"as_written": entity, "survivor": survivor, "redirects": redirects},
        "names": names,
        "events": involved,
    }


def to_json(answer: dict[str, Any]) -> str:
    return json.dumps(answer, indent=2, default=str)
