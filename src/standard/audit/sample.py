"""`std audit draw|pull|report` (20-phase-1.md P1-S14; design.md D5, #68, #69, #118).

Draw: a random sample of the current tier-0 approvals of a type that were not audited yet, pushed
to the Argilla dataset `std_audit_<type>`. Pull: the reviewers' verdicts become `audit.result`
events and `work.audit_item` columns, and a pull that finds the status `paused` pauses tier 0
(`audit/pause.py`). Report: n, x, the bounds and the status of a type (`audit/stats.py`).
"""

from __future__ import annotations

import json
import os
import random
from decimal import Decimal
from math import ceil
from typing import Any

import psycopg

from standard import events
from standard.audit import AuditError, pause, stats
from standard.config import Settings
from standard.writeback import pg

LOCK_CLASS = 0x415544  # first key of the advisory lock of `draw` and `pull`, the type is the second
HASH_SQL = "SELECT hashtext(%s)"
POLICY_SQL = "SELECT audit_rate, error_target FROM work.match_policy WHERE entity_type = %s"
POPULATION_SQL = (
    "SELECT m.mapping_id, m.value_id, m.entity_id, v.display_value, v.context "
    "FROM work.value_mapping m JOIN work.observed_value v USING (value_id) "
    "JOIN work.source_binding b USING (binding_id) "
    "WHERE b.entity_type = %s AND m.valid_to IS NULL AND m.state = 'resolved' "
    "AND m.method LIKE 'tier0.%%' AND m.method <> 'tier0.blank' "
    "AND NOT EXISTS (SELECT 1 FROM work.audit_item a WHERE a.mapping_id = m.mapping_id) "
    "ORDER BY m.mapping_id"
)
NAMES_SQL = (
    "SELECT DISTINCT ON (entity_id) entity_id, name FROM ref.entity_name "
    "WHERE entity_id = ANY(%s) AND valid_to IS NULL ORDER BY entity_id, trusted DESC, name_id"
)
COUNT_SQL = "SELECT count(*) FROM work.audit_item WHERE entity_type = %s"
INSERT_ITEM_SQL = (
    "INSERT INTO work.audit_item (value_id, mapping_id, entity_type, draw_event) "
    "VALUES (%s, %s, %s, %s)"
)
OPEN_ITEMS_SQL = (
    "SELECT draw_event, value_id, audit_id FROM work.audit_item "
    "WHERE entity_type = %s AND verdict IS NULL"
)
SET_VERDICT_SQL = (
    "UPDATE work.audit_item SET verdict = %s, reviewer = %s, verdict_event = %s WHERE audit_id = %s"
)
FIGURES_SQL = (
    "SELECT count(*) FILTER (WHERE verdict <> 'unsure'), "
    "count(*) FILTER (WHERE verdict NOT IN ('correct', 'unsure')) "
    "FROM work.audit_item WHERE entity_type = %s"
)
UNSURE_SQL = (
    "SELECT value_id FROM work.audit_item WHERE entity_type = %s AND verdict = 'unsure' "
    "ORDER BY audit_id"
)


def _argilla(settings: Settings) -> Any:
    try:
        from standard.review.argilla_adapter import ArgillaAdapter
    except ImportError as exc:
        raise AuditError(
            "the Argilla client is not installed. Fix: run `uv sync --extra review`"
        ) from exc
    return ArgillaAdapter(
        settings.std_argilla_url,
        settings.std_argilla_api_key.get_secret_value(),
        settings.std_argilla_workspace,
    )


def _lock(work: psycopg.Connection[Any], entity_type: str, command: str) -> None:
    """One `draw` or `pull` at a time per type, held until `work` closes (S14-RT1, RT3). Two at once
    would count the same answers twice or draw past the audit rate."""
    key = work.execute(HASH_SQL, [entity_type]).fetchone()[0]  # type: ignore[index]
    if not work.execute(pg.LOCK_SQL, [LOCK_CLASS, key]).fetchone()[0]:  # type: ignore[index]
        raise AuditError(
            f"another `std audit draw` or `std audit pull` is running for type {entity_type!r}. "
            f"Fix: wait for it, then run `std audit {command}` again"
        )


def _own_key(answer: dict[str, Any]) -> tuple[int, int] | None:
    """(draw event, value ID) of the record an answer belongs to; None for a record that `draw` did
    not push (S14-RT4). A verdict belongs to the item of its draw, not to any item of the same
    value (S14-RT2)."""
    try:
        return int(answer["batch"]), int(answer["value_id"])
    except (TypeError, ValueError):
        return None


def draw(settings: Settings, entity_type: str) -> str:
    """Sample `ceil(audit_rate x approvals) - already audited` approvals, record them under one
    `audit.sample` event with the seed, and push them to Argilla."""
    with (
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
    ):
        policy = work.execute(POLICY_SQL, [entity_type]).fetchone()
        if policy is None:
            raise AuditError(
                f"no match policy for type {entity_type!r}. Fix: check --type, run `std db migrate`"
            )
        _lock(work, entity_type, "draw")
        population = work.execute(POPULATION_SQL, [entity_type]).fetchall()
        # The sample stays `audit_rate` of all approvals, audited or not, so a draw without new
        # approvals takes 0 items (T03). Exact arithmetic: 201 x 0.05 -> 11.
        audited = work.execute(COUNT_SQL, [entity_type]).fetchone()
        done = audited[0] if audited else 0
        size = min(
            len(population), max(0, ceil(Decimal(policy[0]) * (len(population) + done)) - done)
        )
        if size == 0:
            return (
                f"nothing to draw for {entity_type}: the audited share already meets the audit rate"
            )
        seed = int.from_bytes(os.urandom(8))
        # The plan fixes random.Random(seed) so that a draw can be replayed from the event; an
        # audit sample needs no cryptographic randomness (C5: S311 is not a risk here, plan P1-S14).
        rng = random.Random(seed)  # noqa: S311
        sample = sorted(rng.sample(population, size))  # rows start with mapping_id
        event = events.record(
            work,
            events.Actor("std audit draw", "rule"),
            "audit.sample",
            "audit",
            entity_type,
            evidence={"seed": seed, "population": len(population), "size": size},
        )
        for mapping_id, value_id, *_ in sample:
            work.execute(INSERT_ITEM_SQL, [value_id, mapping_id, entity_type, event])
        names: dict[int, str] = dict(
            ref.execute(NAMES_SQL, [list({row[2] for row in sample})]).fetchall()
        )
        # ponytail: pushed before the commit, so a failed push leaves no item; a failed commit after
        # a good push leaves records in Argilla that `pull` ignores. Upgrade: a push status column.
        _argilla(settings).push_audit(
            entity_type,
            [
                {
                    "value_id": value_id,
                    "batch": event,
                    "value": display_value,
                    "context": json.dumps(context, sort_keys=True, ensure_ascii=False),
                    "approved_entity": f"{entity_id}: {names.get(entity_id, '?')}",
                }
                for _, value_id, entity_id, display_value, context in sample
            ],
        )
    return f"drew {size} of {len(population)} tier-0 approvals of {entity_type} (seed {seed})"


def figures(work: psycopg.Connection[Any], entity_type: str) -> dict[str, Any]:
    """n, x, both bounds, the target and the status of a type over its audited items."""
    n, x = work.execute(FIGURES_SQL, [entity_type]).fetchone() or (0, 0)
    row = work.execute(POLICY_SQL, [entity_type]).fetchone()
    if row is None:
        raise AuditError(f"no match policy for type {entity_type!r}. Fix: check --type")
    target = float(row[1])
    return {
        "n": n,
        "x": x,
        "lower": stats.clopper_pearson_lower(x, n),
        "upper": stats.clopper_pearson_upper(x, n),
        "target": target,
        "status": stats.status(x, n, target),
    }


def pull(settings: Settings) -> str:
    """Write the verdicts of every type that has audit items; pause a type whose status is
    `paused`. A second pull writes nothing again: an item keeps its first verdict."""
    done: list[str] = []
    failed: list[str] = []
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        types = [r[0] for r in work.execute("SELECT DISTINCT entity_type FROM work.audit_item")]
        if types:
            argilla = _argilla(settings)
        for entity_type in sorted(types):
            _lock(work, entity_type, "pull")
            open_items = {
                (draw_event, value_id): audit_id
                for draw_event, value_id, audit_id in work.execute(OPEN_ITEMS_SQL, [entity_type])
            }
            # ponytail: the first submitted response of a record counts; a later change or a second
            # reviewer is ignored. Upgrade: an `audit.result` per response and a rule for conflicts.
            try:
                answers = sorted(
                    argilla.pull(f"std_audit_{entity_type}"), key=lambda a: a["inserted_at"]
                )
            except LookupError:  # S14-RT5: the other types are still pulled
                failed.append(
                    f"{entity_type}: no Argilla dataset std_audit_{entity_type} in workspace "
                    f"{settings.std_argilla_workspace!r}. Fix: restore it in Argilla (its items "
                    "are still open here) or check STD_ARGILLA_WORKSPACE, then run `std audit pull`"
                )
                continue
            written = foreign = 0
            for a in answers:
                key = _own_key(a)
                if key is None:
                    foreign += 1
                    continue
                audit_id = open_items.pop(key, None)
                if audit_id is None:
                    continue
                verdict = a["values"]["verdict"]
                event = events.record(
                    work,
                    events.Actor(a["username"], "human"),
                    "audit.result",
                    "audit",
                    str(audit_id),
                    evidence={"verdict": verdict},
                    payload={"audit_id": audit_id, "value_id": key[1]},
                )
                work.execute(SET_VERDICT_SQL, [verdict, a["username"], event, audit_id])
                written += 1
            note = f"{entity_type}: {written} new verdicts"
            if foreign:
                note += f", {foreign} responses of foreign records skipped"
            if written:
                fig = figures(work, entity_type)
                if fig["status"] == "paused" and not pause.is_paused(work, entity_type):
                    path = pause.pause(work, entity_type, fig)
                    note += f", tier 0 paused (report {path})"
            work.commit()
            done.append(note)
    if failed:  # the types before and after it are committed; the exit code is non-zero
        raise AuditError("; ".join([*done, *failed]))
    return "; ".join(done) or "no audit items. Fix: run `std audit draw --type TYPE` first"


def report(settings: Settings, entity_type: str) -> str:
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        fig = figures(work, entity_type)
        unsure = [r[0] for r in work.execute(UNSURE_SQL, [entity_type])]
    return "\n".join(
        [
            f"audit of {entity_type}",
            f"n (audited, without unsure): {fig['n']}",
            f"x (errors): {fig['x']}",
            f"lower bound (95%, one-sided): {fig['lower']:.6f}",
            f"upper bound (95%, one-sided): {fig['upper']:.6f}",
            f"target: {fig['target']}",
            f"status: {fig['status']}",
            f"unsure (not counted): {len(unsure)}"
            + (f", value IDs {', '.join(map(str, unsure))}" if unsure else ""),
        ]
    )
