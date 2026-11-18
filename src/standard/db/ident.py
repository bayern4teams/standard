"""Identifier validation and quoting for PostgreSQL and ClickHouse (10-phase-0.md P0-S03).

The only place where a discovered (untrusted) name becomes SQL (02 §6 rule 1).
"""

from __future__ import annotations

from psycopg import sql

PG_MAX_BYTES = 63
CH_MAX_BYTES = 255


class IdentifierError(ValueError):
    """A name that cannot be used as an identifier."""


def pg_ident(*parts: str) -> sql.Composable:
    """`sql.Identifier(*parts)`. Raises on a NUL (PostgreSQL cuts the name there) and on a part
    over 63 UTF-8 bytes (PostgreSQL cuts it, #176), and on a `%` (psycopg placeholder, #240)."""
    for p in parts:
        if "\x00" in p:
            raise IdentifierError("NUL byte in PostgreSQL identifier: remove it from the name")
        if "%" in p:
            raise IdentifierError(
                "percent sign (%) in PostgreSQL identifier (psycopg reads it as a placeholder):"
                " rename the column or table"
            )
        if len(p.encode()) > PG_MAX_BYTES:
            raise IdentifierError(
                f"PostgreSQL identifier over {PG_MAX_BYTES} bytes (PostgreSQL cuts it silently):"
                " choose a shorter name or ask the owner how to name it"
            )
    return sql.Identifier(*parts)


def ch_ident(name: str) -> str:
    """Backtick-quoted ClickHouse name. It reads backslash escapes inside backticks (#178)."""
    if not name:
        raise IdentifierError("empty ClickHouse identifier: give the column or table a name")
    if "\x00" in name:
        raise IdentifierError("NUL byte in ClickHouse identifier: remove it from the name")
    if len(name.encode()) > CH_MAX_BYTES:
        raise IdentifierError(
            f"ClickHouse identifier over {CH_MAX_BYTES} bytes: choose a shorter name"
        )
    return "`" + name.replace("\\", "\\\\").replace("`", "``") + "`"


def std_column_names(col: str) -> tuple[str, str]:
    """`(<col>_std_id, <col>_std_status)` (#37); never truncated, too long raises."""
    names = (f"{col}_std_id", f"{col}_std_status")
    if any(len(n.encode()) > PG_MAX_BYTES for n in names):
        raise IdentifierError(
            f"column name too long for PostgreSQL ({PG_MAX_BYTES}-byte limit): "
            "ask the owner how to name it"
        )
    return names


def ch_str(value: str) -> str:
    """Single-quoted ClickHouse string literal (backslash and `'` escaped), for `DB '..'` and
    `dictGet('..')` text that a discovered name goes into."""
    if "\x00" in value:
        raise IdentifierError("NUL byte in ClickHouse string: remove it from the name")
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
