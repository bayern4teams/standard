"""Pause and resume of tier 0 (20-phase-1.md P1-S14; design.md D5, #127). Core module.

Both are a new row of the append-only `work.match_policy_version` with `tier0_paused` flipped, tied
to its own event (`audit.pause`, actor type rule; `audit.resume`, actor type human). `std run`
already sends would-be approvals to review while the current policy is paused (`match/tier0.py`).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import psycopg

from standard import events
from standard.audit import AuditError
from standard.bindings import confirm
from standard.config import Settings
from standard.vocab import require_owner

REPORT_DIR = Path("audit-reports")  # next to the .env of the run; git-ignored
PAUSED_SQL = "SELECT tier0_paused FROM work.match_policy WHERE entity_type = %s"
# The next version is the current row with three things set. It reads the table, not the view
# `work.match_policy`, whose column list is frozen when it is created: no column is named, so a
# column added later to the table alone is carried over. "Current" is the highest version (as in
# the view).
NEW_VERSION_SQL = (
    "INSERT INTO work.match_policy_version SELECT (jsonb_populate_record("
    "NULL::work.match_policy_version, to_jsonb(t) || jsonb_build_object("
    "'version', t.version + 1, 'tier0_paused', %s::boolean, 'event_id', %s::bigint))).* "
    "FROM work.match_policy_version t WHERE entity_type = %s ORDER BY t.version DESC LIMIT 1"
)
WRONG_SQL = (
    "SELECT a.value_id, m.entity_id, a.verdict FROM work.audit_item a "
    "JOIN work.value_mapping m USING (mapping_id) "
    "WHERE a.entity_type = %s AND a.verdict NOT IN ('correct', 'unsure') ORDER BY a.audit_id"
)


def is_paused(work: psycopg.Connection[Any], entity_type: str) -> bool:
    row = work.execute(PAUSED_SQL, [entity_type]).fetchone()
    return bool(row and row[0])


def pause(work: psycopg.Connection[Any], entity_type: str, figures: dict[str, Any]) -> Path:
    """Pause tier 0 for the type (the caller checked it is not paused) and write the report of the
    wrong approvals. `figures` are n, x, lower, upper, target. The caller commits."""
    evidence = {k: figures[k] for k in ("n", "x", "lower", "upper", "target")}
    event = events.record(
        work,
        events.Actor("std audit pull", "rule"),
        "audit.pause",
        "audit",
        entity_type,
        reason="the lower bound of the error rate is above the target",
        evidence=evidence,
    )
    work.execute(NEW_VERSION_SQL, [True, event, entity_type])
    lines = [
        f"# Audit pause of {entity_type}, {date.today().isoformat()}",
        "",
        f"n = {figures['n']}, x = {figures['x']}, lower bound {figures['lower']:.6f}, "
        f"target {figures['target']}. Tier 0 is paused until the owner runs "
        f"`std audit resume --type {entity_type}`.",
        "",
        "Wrong approvals:",
        "",
        "| value ID | entity ID | verdict |",
        "|---|---|---|",
        *(f"| {v} | {e} | {verdict} |" for v, e, verdict in work.execute(WRONG_SQL, [entity_type])),
    ]
    REPORT_DIR.mkdir(exist_ok=True)
    path = REPORT_DIR / f"{entity_type}-{date.today().isoformat()}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def resume(settings: Settings, entity_type: str, actor: str | None, actor_type: str | None) -> str:
    """Owner-only: lift the pause after the owner types `resume tier0 <type>`."""
    require_owner(actor_type)
    if not actor:
        raise AuditError("std audit resume needs --actor NAME. Fix: pass your name")
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        if not is_paused(work, entity_type):
            raise AuditError(
                f"tier 0 of {entity_type} is not paused. Fix: nothing to do, or check --type"
            )
        confirm.typed(f"resume tier0 {entity_type}")
        event = events.record(
            work,
            events.Actor(actor, "human"),
            "audit.resume",
            "audit",
            entity_type,
            reason="the owner resumed tier 0",
        )
        work.execute(NEW_VERSION_SQL, [False, event, entity_type])
    return f"tier 0 of {entity_type} resumed"
