"""Find the text-like columns of an input database (10-phase-0.md P0-S16 step 2, design.md D2).

Read-only: only catalog queries. The names it returns are untrusted; they become SQL only through
`standard.db.ident` (02 §6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import psycopg
from clickhouse_connect.driver.client import Client

PG_SYSTEM_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast")
PG_TEXT_TYPES = ("text", "character varying", "character", "json", "jsonb")
# udt_name of the arrays of those types (information_schema reports data_type 'ARRAY').
PG_TEXT_ARRAYS = {"_text": "text[]", "_varchar": "varchar[]", "_bpchar": "char[]",
                  "_json": "json[]", "_jsonb": "jsonb[]"}  # fmt: skip
PG_COLUMNS = (
    "SELECT table_schema, table_name, column_name, data_type, udt_name "
    "FROM information_schema.columns WHERE table_schema <> ALL(%s) "
    "AND (%s::text IS NULL OR table_schema = %s) "
    "ORDER BY table_schema, table_name, ordinal_position"
)
CH_COLUMNS = (
    "SELECT table, name, type FROM system.columns WHERE database = {db:String} "
    "ORDER BY table, position"
)
# String, FixedString(N) and one Array(...) of those, after removing Nullable(...) and
# LowCardinality(...) wrappers at every level (owner array ruling 2026-12-19: the real sources
# carry Array(LowCardinality(String)), the nested form the outer-only strip missed). Only ONE
# Array(...) level is entered: Array(Array(String)) stays not-text (P0-S16 T96).
_CH_WRAPPER = re.compile(r"^(?:Nullable|LowCardinality)\((.*)\)$")
_CH_ARRAY = re.compile(r"^Array\((.*)\)$")
_CH_TEXT = re.compile(r"^(?:String|FixedString\(\d+\))$")


@dataclass(frozen=True)
class Column:
    schema: str  # for ClickHouse: the database name (#228)
    table: str
    column: str
    data_type: str


def discover_pg(conn: psycopg.Connection[Any], schema: str | None = None) -> list[Column]:
    """Text-like columns of every schema but the system ones (or only of `schema`)."""
    rows = conn.execute(PG_COLUMNS, [list(PG_SYSTEM_SCHEMAS), schema, schema]).fetchall()
    found = []
    for s, t, c, data_type, udt in rows:
        if data_type in PG_TEXT_TYPES:
            found.append(Column(s, t, c, data_type))
        elif data_type == "ARRAY" and udt in PG_TEXT_ARRAYS:
            found.append(Column(s, t, c, PG_TEXT_ARRAYS[udt]))
    return found


def _unwrap(type_: str) -> str:
    while m := _CH_WRAPPER.match(type_):
        type_ = m[1]
    return type_


def is_ch_text(type_: str) -> bool:
    type_ = _unwrap(type_)
    m = _CH_ARRAY.match(type_)
    if m:
        type_ = _unwrap(m[1])
    return bool(_CH_TEXT.match(type_))


def discover_ch(client: Client, database: str) -> list[Column]:
    """Text-like columns of one database (its name is the `schema` of each column)."""
    rows = client.query(CH_COLUMNS, parameters={"db": database}, settings={"readonly": 1})
    return [Column(database, t, c, ty) for t, c, ty in rows.result_rows if is_ch_text(ty)]
