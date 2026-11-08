"""`std profile run`: aggregates of every text-like column of an input database, read-only
(10-phase-0.md P0-S16, design.md D2, D12).

Each column is streamed once as `(value, count)` pairs of its distinct values; `ColumnStats`
folds them into the counts and shares of `work.profile_column`. No value is stored, and the
stream never holds more than one block (the language sample, 2,000 values, is the exception).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable
from functools import cache
from itertools import groupby
from typing import Any

import clickhouse_connect
import psycopg
from clickhouse_connect.driver.client import Client
from clickhouse_connect.driver.exceptions import DatabaseError as ChDatabaseError
from psycopg import sql
from psycopg.types.json import Jsonb

from standard.bindings.heuristics import NOT_SUSPECTED, name_entity_types, suspect_invalid
from standard.config import Settings, SourceDbSettings
from standard.db.ident import ch_ident, pg_ident
from standard.norm import is_blank
from standard.profile.discover import Column, discover_ch, discover_pg

DELIMITERS = (",", ";", "|")
MAX_HIST_LENGTH = 10_000  # the histogram has one bucket per length 0..10,000 and one for longer
SAMPLE_SIZE = 2_000  # distinct non-blank values for the language detection, in md5 order
PG_EXACT_BELOW = 10_000_000  # PostgreSQL: an exact count(*) when reltuples is below this
PG_ITERSIZE = 10_000

PG_RELTUPLES = (
    "SELECT c.reltuples::bigint FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = %s AND c.relname = %s"
)
CH_ROWS = (
    "SELECT sum(rows) FROM system.parts "
    "WHERE database = {db:String} AND table = {t:String} AND active"
)
CH_STREAM = "SELECT toString({c}), count() FROM {db}.{t} GROUP BY 1"
INSERT_COLUMN = (
    "INSERT INTO work.profile_column (run_id, schema_name, table_name, column_name, data_type, "
    "row_count, row_count_exact, distinct_count, null_count, blank_count, json_array_share, "
    "delimiter_candidates, languages, suspect_invalid_share, length_p50, length_p95, length_max) "
    "VALUES (%(run_id)s, %(schema)s, %(table)s, %(column)s, %(data_type)s, %(row_count)s, "
    "%(row_count_exact)s, %(distinct_count)s, %(null_count)s, %(blank_count)s, "
    "%(json_array_share)s, %(delimiter_candidates)s, %(languages)s, %(suspect_invalid_share)s, "
    "%(length_p50)s, %(length_p95)s, %(length_max)s)"
)


class ProfileError(Exception):
    """A profile run that cannot start. The message says how to fix it (J11)."""


def is_json_array(value: str) -> bool:
    """The stripped form starts with `[`, ends with `]` and `json.loads` gives a list."""
    s = value.strip()
    if not (s.startswith("[") and s.endswith("]")):
        return False
    try:
        return isinstance(json.loads(s), list)
    except (ValueError, RecursionError):
        return False


def percentile(hist: list[int], total: int, p: float, longest: int) -> int | None:
    """Nearest-rank percentile from the length histogram. A rank in the bucket of lengths over
    10,000 gives `longest`."""
    if total == 0:
        return None
    rank, seen = max(1, math.ceil(p * total)), 0
    for length, n in enumerate(hist):
        seen += n
        if seen >= rank:
            return length if length <= MAX_HIST_LENGTH else longest
    return longest  # unreachable: the histogram sums to total


@cache
def _detector() -> Any:
    from lingua import LanguageDetectorBuilder  # lazy: loading the models is slow

    return LanguageDetectorBuilder.from_all_languages().build()


def detect_languages(values: Iterable[str]) -> dict[str, int]:
    """ISO 639-1 code (lower case) -> number of values lingua assigns to it; undecided values are
    not counted."""
    detector = _detector()
    counts: Counter[str] = Counter()
    for value in values:
        language = detector.detect_language_of(value)
        if language is not None:
            counts[language.iso_code_639_1.name.lower()] += 1
    return dict(counts)


class ColumnStats:
    """The one-pass aggregates of one column (10-phase-0.md P0-S16 step 3)."""

    def __init__(self, suspect_types: list[str] | None = None) -> None:
        self.suspect_types = [t for t in suspect_types or [] if t not in NOT_SUSPECTED]
        self.distinct = self.nulls = self.blanks = 0
        self.json_arrays = self.suspects = self.longest = 0
        self.delimited = dict.fromkeys(DELIMITERS, 0)
        self.hist = [0] * (MAX_HIST_LENGTH + 2)
        # (md5 hex, value) of the smallest md5s; trimmed to SAMPLE_SIZE once it is twice as big.
        self._sample: list[tuple[str, str]] = []
        self._cut = ""

    def add(self, value: str | None, count: int) -> None:
        """One distinct value (None for NULL) and the number of rows that hold it."""
        if value is None:
            self.nulls += count
            return
        self.distinct += 1
        self.hist[min(len(value), MAX_HIST_LENGTH + 1)] += 1
        self.longest = max(self.longest, len(value))
        self.json_arrays += is_json_array(value)
        for d in DELIMITERS:
            self.delimited[d] += d in value
        self.suspects += any(suspect_invalid(value, t) for t in self.suspect_types)
        if is_blank(value):
            self.blanks += count
            return
        digest = hashlib.md5(value.encode("utf-8", "replace"), usedforsecurity=False).hexdigest()
        if self._cut and digest > self._cut:
            return
        self._sample.append((digest, value))
        if len(self._sample) >= 2 * SAMPLE_SIZE:
            self._sample = sorted(self._sample)[:SAMPLE_SIZE]
            self._cut = self._sample[-1][0]

    def sample(self) -> list[str]:
        return [v for _, v in sorted(self._sample)[:SAMPLE_SIZE]]

    def result(self) -> dict[str, Any]:
        """The profile_column values that the stream decides (the row counts come from outside)."""
        n = self.distinct

        def share(k: int) -> float:
            return k / n if n else 0.0

        return {
            "distinct_count": n,
            "null_count": self.nulls,
            "blank_count": self.blanks,
            "json_array_share": share(self.json_arrays),
            "delimiter_candidates": Jsonb({d: share(k) for d, k in self.delimited.items()}),
            "languages": Jsonb(detect_languages(self.sample())),
            "suspect_invalid_share": share(self.suspects),
            "length_p50": percentile(self.hist, n, 0.5, self.longest),
            "length_p95": percentile(self.hist, n, 0.95, self.longest),
            "length_max": self.longest if n else None,
        }


# --------------------------------------------------------------------------- PostgreSQL


def _pg_profile_table(conn: psycopg.Connection[Any], cols: list[Column]) -> list[dict[str, Any]]:
    schema, table = cols[0].schema, cols[0].table
    out = []
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        estimate = conn.execute(PG_RELTUPLES, [schema, table]).fetchone()
        row_count = estimate[0] if estimate else -1
        exact = row_count < PG_EXACT_BELOW
        if exact:
            count_query = sql.SQL("SELECT count(*) FROM {}").format(pg_ident(schema, table))
            row_count = conn.execute(count_query).fetchone()[0]  # type: ignore[index]
        for col in cols:
            stats = ColumnStats(name_entity_types(col.column, col.table))
            query = sql.SQL("SELECT {c}::text, count(*) FROM {t} GROUP BY 1").format(
                c=pg_ident(col.column), t=pg_ident(schema, table)
            )
            with conn.cursor(name="std_profile") as cur:
                cur.itersize = PG_ITERSIZE
                cur.execute(query)
                for value, n in cur:
                    stats.add(value, n)
            out.append(_row(col, row_count, exact, stats))
    return out


def _pg_profile(src: SourceDbSettings, schema: str | None) -> Iterable[list[dict[str, Any]] | str]:
    """Rows per table, or an error line for a table that failed."""
    with psycopg.connect(
        host=src.host,
        port=src.port,
        dbname=src.database,
        user=src.user,
        password=src.password.get_secret_value(),
        autocommit=True,
    ) as conn:
        for _, group in groupby(discover_pg(conn, schema), lambda c: (c.schema, c.table)):
            cols = list(group)
            try:
                yield _pg_profile_table(conn, cols)
            except psycopg.errors.InsufficientPrivilege:
                yield _denied(cols[0])
            except psycopg.Error as exc:
                yield _failed(cols[0], str(exc))


# --------------------------------------------------------------------------- ClickHouse


def _ch_profile_table(client: Client, cols: list[Column]) -> list[dict[str, Any]]:
    schema, table = cols[0].schema, cols[0].table
    total = client.query(
        CH_ROWS, parameters={"db": schema, "t": table}, settings={"readonly": 1}
    ).result_rows[0][0]
    out = []
    for col in cols:
        stats = ColumnStats(name_entity_types(col.column, col.table))
        # Names go in only through ch_ident (02 §6). No `parameters`, so `%` and `{` in a name
        # are not read as bind markers.
        query = CH_STREAM.format(c=ch_ident(col.column), db=ch_ident(schema), t=ch_ident(table))
        with client.query_row_block_stream(query, settings={"readonly": 1}) as stream:
            for block in stream:
                for value, n in block:
                    stats.add(value, n)
        out.append(_row(col, int(total or 0), True, stats))
    return out


def _ch_profile(src: SourceDbSettings, schema: str | None) -> Iterable[list[dict[str, Any]] | str]:
    client = clickhouse_connect.get_client(
        host=src.host,
        port=src.port,
        username=src.user,
        password=src.password.get_secret_value(),
        database=src.database,
        secure=src.secure,
    )
    try:
        columns = [c for c in discover_ch(client, src.database) if schema in (None, c.schema)]
        for _, group in groupby(columns, lambda c: (c.schema, c.table)):
            cols = list(group)
            try:
                yield _ch_profile_table(client, cols)
            except ChDatabaseError as exc:
                text = str(exc)
                yield _denied(cols[0]) if "ACCESS_DENIED" in text else _failed(cols[0], text)
    finally:
        client.close()


# --------------------------------------------------------------------------- the run


def _row(col: Column, row_count: int, exact: bool, stats: ColumnStats) -> dict[str, Any]:
    return {
        "schema": col.schema,
        "table": col.table,
        "column": col.column,
        "data_type": col.data_type,
        "row_count": row_count,
        "row_count_exact": exact,
        **stats.result(),
    }


def _denied(col: Column) -> str:
    return f"error: permission denied: {col.schema}.{col.table}"


def _failed(col: Column, message: str) -> str:
    # ponytail: any database error on one table is reported and skips only that table.
    lines = message.strip().splitlines()
    return f"error: {lines[0] if lines else 'failed'}: {col.schema}.{col.table}"


def run(settings: Settings, name: str, schema: str | None = None) -> str:
    """Profile the input database `SRC_<NAME>_*` into `work.profile_*`; returns a summary line.
    A table that cannot be read is listed in `work.profile_run.error` and the run goes on."""
    from standard.cli import redact  # lazy: cli imports this module

    src = settings.sources.get(name.lower())
    if src is None:
        known = ", ".join(sorted(settings.sources)) or "none"
        raise ProfileError(
            f"no input database '{name}' in .env (found: {known}). Fix: add the SRC_"
            f"{name.upper()}_* block to .env"
        )
    work = psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True)
    with work:
        db_id = work.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, %s, %s) "
            "ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind, "
            "env_prefix = EXCLUDED.env_prefix RETURNING db_id",
            [name.lower(), src.kind, f"SRC_{name.upper()}_"],
        ).fetchone()[0]  # type: ignore[index]
        run_id = work.execute(
            "INSERT INTO work.profile_run (db_id, status) VALUES (%s, 'running') RETURNING run_id",
            [db_id],
        ).fetchone()[0]  # type: ignore[index]
        errors: list[str] = []
        columns = tables = 0
        try:
            profiler = _pg_profile if src.kind == "postgres" else _ch_profile
            for result in profiler(src, schema):
                if isinstance(result, str):
                    errors.append(result)
                    continue
                tables += 1
                columns += len(result)
                with work.transaction():
                    for row in result:
                        work.execute(INSERT_COLUMN, {**row, "run_id": run_id})
        except Exception as exc:
            work.execute(
                "UPDATE work.profile_run SET status = 'failed', finished_at = now(), error = %s "
                "WHERE run_id = %s",
                [redact(f"{type(exc).__name__}: {exc}", settings), run_id],
            )
            raise
        work.execute(
            "UPDATE work.profile_run SET status = 'done', finished_at = now(), error = %s "
            "WHERE run_id = %s",
            [redact("\n".join(errors), settings) or None, run_id],
        )
    return (
        f"std profile run: {name.lower()}: {columns} columns in {tables} tables, "
        f"{len(errors)} tables with errors (run {run_id})"
    )
