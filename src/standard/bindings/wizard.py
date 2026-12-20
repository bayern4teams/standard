"""`std bindings review` — the owner-only interactive wizard (P3-S12, row #302).

Walks pending suggestions one at a time: the binding line, the latest profile stats (distinct,
nulls and share, length p50/p95 — read from `work.profile_*`, never a live source query) and any
observed values already known. The owner answers per item:

    y                       confirm as proposed (needs a suggested entity_type)
    <entity_type> [format]  confirm with that type (format: the same vocabulary as `confirm`)
    r <reason>              reject with the reason (binding.reject event)
    <Enter>                 skip this item
    q                       quit — every decision already made stays applied

Each applied decision is one keystroke (the intent rule of the 2026-12-19 ruling: the wizard
replaces the per-item typed challenge ONLY inside this walk; single and batch keep theirs), and
commits on the spot through `confirm.apply_confirmed`/`apply_rejected` — the same events and SQL
as the single commands. The command itself is owner-only (`require_owner`: human + a real
terminal), and refuses any other input shape by reprompting the same item.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from standard.bindings.confirm import (
    LIST_SQL,
    BindingError,
    _check_type,
    _format,
    apply_confirmed,
    apply_rejected,
    render_field,
)
from standard.config import Settings
from standard.vocab import require_owner

HINT = "  [y=confirm as proposed | <entity_type> [format] | r <reason> | Enter=skip | q=quit]"

STATS_SQL = (
    "SELECT p.row_count, p.row_count_exact, p.distinct_count, p.null_count, p.length_p50, "
    "p.length_p95 FROM work.profile_column p "
    "JOIN work.profile_run r USING (run_id) JOIN work.source_db d USING (db_id) "
    "WHERE d.name = %s AND p.schema_name = %s AND p.table_name = %s AND p.column_name = %s "
    "AND r.status = 'done' ORDER BY r.run_id DESC LIMIT 1"
)
# The values are shown only from what the work database already holds (D-safety: a suggested
# binding has none until `std run` stored them; the wizard never queries the live source).
VALUES_SQL = (
    "SELECT display_value FROM work.observed_value WHERE binding_id = %s "
    "ORDER BY md5(display_value) LIMIT 5"
)


def _prompt() -> str:
    try:
        return input("> ")
    except EOFError:
        return "q"


def _show(work: psycopg.Connection[Any], row: dict[str, Any]) -> None:
    column = render_field(
        f"{row['db_name']}.{row['schema_name']}.{row['table_name']}.{row['column_name']}"
    )
    print(f"binding {row['binding_id']}  {column}  ({row['data_type']})")
    print(f"  suggested entity_type: {row['entity_type'] or 'none'}")
    stats = work.execute(
        STATS_SQL,
        [
            row["db_name"],
            row["schema_name"],
            row["table_name"],
            row["column_name"],
        ],
    ).fetchone()
    if stats is None:
        print("  profile: none — run `std profile run --db " + str(row["db_name"]) + "`")
    else:
        rows_, exact, distinct, nulls, p50, p95 = stats
        shown_rows = rows_ if rows_ is not None else "?"
        share = (nulls / rows_) if rows_ else 0.0
        exact_mark = "" if exact else "~"
        print(
            f"  profile: rows={exact_mark}{shown_rows} distinct={distinct} nulls={nulls}"
            f" null_share={share:.2f} p50={p50} p95={p95}"
        )
    values = [r[0] for r in work.execute(VALUES_SQL, [row["binding_id"]]).fetchall()]
    if values:
        print("  values: " + " | ".join(render_field(v) for v in values))
    else:
        print("  values: none stored yet (they appear after `std run`)")
    print(HINT)


def review(
    settings: Settings,
    db: str | None,
    status: str,
    actor: str | None,
    actor_type: str | None,
) -> str:
    """Owner-only: walk the `status` bindings one at a time and apply each keystroke on the
    spot. `q` stops the walk; decisions already made stay applied (each commits alone)."""
    require_owner(actor_type)
    if not actor:
        raise BindingError("std bindings review needs --actor NAME. Fix: pass your name")
    confirmed = rejected = skipped = 0
    quit_ = False
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        with work.cursor(row_factory=dict_row) as cur:
            all_rows = cur.execute(LIST_SQL, [status, status]).fetchall()
        rows = [r for r in all_rows if db is None or r["db_name"] == db]
        if not rows:
            return f"no '{status}' bindings to review"
        for row in rows:
            _show(work, row)
            while True:
                answer = _prompt().strip()
                if answer == "q":
                    quit_ = True
                    break
                if answer == "":
                    skipped += 1
                    break
                outcome = _apply(work, settings, row, answer, actor)
                if outcome == "applied":
                    if answer.startswith("r "):
                        rejected += 1
                    else:
                        confirmed += 1
                    break
                # "again": the keystroke was refused — the same item is asked again
            if quit_:
                break
        # each applied decision already committed in _apply, so a quit or a crash keeps
        # exactly the decisions it made; nothing else is left open to commit.
    walked = confirmed + rejected + skipped
    return (
        f"review: {confirmed} confirmed, {rejected} rejected, {skipped} skipped, "
        f"{len(rows) - walked} not walked"
    )


def _apply(
    work: psycopg.Connection[Any],
    settings: Settings,
    row: dict[str, Any],
    answer: str,
    actor: str,
) -> str:
    """One keystroke on the current item: 'applied' (and committed), 'skipped', or 'again'
    (the answer was refused — reprompt the same item)."""
    binding_id = int(row["binding_id"])
    if answer.startswith("r "):
        reason = answer[2:].strip()
        if not reason:
            print("  a reject needs a reason: r <reason>")
            return "again"
        apply_rejected(work, binding_id, reason, actor)
        work.commit()
        print(f"  binding {binding_id} rejected")
        return "applied"
    parts = answer.split(" ", 1)
    entity_type = str(row["entity_type"]) if answer == "y" else parts[0]
    if answer == "y" and not row["entity_type"]:
        print("  no suggested type: type one instead (see `std refdata status`)")
        return "again"
    fmt = parts[1] if len(parts) == 2 else _row_format(row)
    try:
        _check_type(settings, entity_type)
        value_format, delimiter = _format(fmt)
    except BindingError as exc:
        print(f"  {exc}")
        return "again"
    apply_confirmed(work, settings, row, entity_type, value_format, delimiter, actor)
    work.commit()
    print(f"  binding {binding_id} confirmed as {entity_type} ({fmt})")
    return "applied"


def _row_format(row: dict[str, Any]) -> str:
    """The item's stored format as a `confirm --format` word."""
    value_format = str(row["value_format"] or "atomic")
    if value_format == "delimited":
        return f"delimited:{row['delimiter'] or ','}"
    return value_format
