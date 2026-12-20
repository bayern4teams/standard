"""`std bindings confirm-batch` (P3-S12, OPS-UX-2026-12-19, decision row #302).

One typed challenge for a whole manifest: the command prints the full table (id,
db.schema.table.column, entity_type, format) and the SHA-256 of the manifest file BEFORE the
single challenge `confirm batch <sha256 first 12> <count>`. The owner-only gate is the unchanged
`require_owner` (02 §4): human, `--actor-type human`, a real terminal.

Every item is validated BEFORE the challenge (missing binding, unknown entity type, unknown
format, duplicate id): the problems print one line each and nothing is confirmed, so a forged or
stale manifest is refused before a single keystroke. Application runs through
`confirm.apply_confirmed` — the same code path, event and SQL as the single `confirm` — inside
ONE transaction: the connection commits on success and rolls every item back on any failure
(ALL-OR-NOTHING).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import psycopg

from standard.bindings.confirm import (
    BindingError,
    _check_type,
    _format,
    apply_confirmed,
    echo,
    get_binding,
    render_field,
    typed,
)
from standard.config import Settings
from standard.vocab import require_owner

ITEM_KEYS = {"binding_id", "entity_type", "format"}
TABLE_HEAD = "binding_id\tdb.schema.table.column\tentity_type\tformat"


class BatchItemError(Exception):
    """One problem item of a manifest; the message is its one line."""


def _parse_items(data: object) -> list[dict[str, Any]]:
    if not isinstance(data, list) or not data:
        raise BindingError(
            "the manifest must be a non-empty JSON array of objects. Fix: write "
            '[{"binding_id": N, "entity_type": T, "format": F}, ...]'
        )
    items: list[dict[str, Any]] = []
    for i, item in enumerate(data):
        if not isinstance(item, dict) or set(item) != ITEM_KEYS:
            found = sorted(item) if isinstance(item, dict) else type(item).__name__
            raise BindingError(
                f"item {i} must hold exactly {', '.join(sorted(ITEM_KEYS))}. "
                f"Fix: correct the manifest (found {found})"
            )
        if not isinstance(item["binding_id"], int) or isinstance(item["binding_id"], bool):
            raise BindingError(f"item {i}: binding_id must be an integer. Fix: correct it")
        items.append(item)
    return items


def _validate(settings: Settings, items: list[dict[str, Any]]) -> list[str]:
    """Every problem of the manifest as one line each (empty = it parses and the types and
    formats are known). Checked before the challenge: the owner never types for a manifest
    that cannot work."""
    problems: list[str] = []
    seen: set[int] = set()
    for i, item in enumerate(items):
        bid = int(item["binding_id"])
        if bid in seen:
            problems.append(f"item {i} (binding {bid}): duplicate binding_id")
            continue
        seen.add(bid)
        try:
            _format(str(item["format"]))
        except BindingError as exc:
            problems.append(f"item {i} (binding {bid}): {exc}")
        try:
            _check_type(settings, str(item["entity_type"]))
        except BindingError as exc:
            problems.append(f"item {i} (binding {bid}): {exc}")
    return problems


def challenge_batch(data: bytes, count: int) -> str:
    """The ONE batch phrase — `typed()` and the web endpoint share it."""
    return f"confirm batch {hashlib.sha256(data).hexdigest()[:12]} {count}"


def confirm_batch(
    settings: Settings,
    file: Path,
    actor: str | None,
    actor_type: str | None,
    web: str | None = None,
) -> str:
    """Owner-only: confirm every item of the manifest with ONE typed challenge,
    all-or-nothing. `web` is the P3-S13 console echo (see `confirm.confirm`)."""
    if web is None:
        require_owner(actor_type)
    if not actor:
        raise BindingError("std bindings confirm-batch needs --actor NAME. Fix: pass your name")
    try:
        data = file.read_bytes()
    except OSError as exc:
        raise BindingError(
            f"cannot read {file} ({exc.strerror}). Fix: pass the manifest with --file"
        ) from exc
    try:
        items = _parse_items(json.loads(data))
    except ValueError as exc:
        raise BindingError(f"{file} is not valid JSON ({exc}). Fix: write a JSON array") from exc
    problems = _validate(settings, items)

    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        rows: list[dict[str, Any]] = []
        for i, item in enumerate(items):
            bid = int(item["binding_id"])
            try:
                rows.append(get_binding(work, bid))
            except BindingError as exc:
                problems.append(f"item {i} (binding {bid}): {exc}")
        if problems:
            for problem in problems:
                print(f"problem: {problem}")
            raise BindingError(
                f"batch aborted: {len(problems)} problem item(s), nothing was confirmed. "
                "Fix: correct the manifest (a fresh `std bindings list --status suggested` "
                "shows the live IDs and types)"
            )

        print(TABLE_HEAD)
        for item, row in zip(items, rows, strict=True):
            column = render_field(
                f"{row['db_name']}.{row['schema_name']}.{row['table_name']}.{row['column_name']}"
            )
            print(f"{row['binding_id']}\t{column}\t{item['entity_type']}\t{item['format']}")
        sha = hashlib.sha256(data).hexdigest()
        print(f"manifest {file.name} sha256 {sha}")
        expected = f"confirm batch {sha[:12]} {len(items)}"
        if web is None:
            typed(expected)
        else:
            echo(expected, web)

        for item, row in zip(items, rows, strict=True):
            value_format, delimiter = _format(str(item["format"]))
            apply_confirmed(
                work,
                settings,
                row,
                str(item["entity_type"]),
                value_format,
                delimiter,
                actor,
                via="web" if web is not None else None,
            )
    return f"{len(items)} bindings confirmed (manifest sha256 {sha[:12]})"
