"""`std bindings suggest --db NAME`: column-type detection over the latest profile run
(20-phase-1.md P1-S03; design.md D8, #27, #128).

For every profiled text-like column three signals are computed and stored in
`work.source_binding.detection`: the name heuristic (`bindings/heuristics.py`), the reference match
rate per entity type (one query per type against the tier-0 index of `ref.entity_name`) and,
if `STD_LLM_URL` is set, the vote of a model. The signals only order the suggestion: a human
confirms every binding (`bindings/confirm.py`), and nothing runs on an unconfirmed one.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import clickhouse_connect
import httpx
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from standard import events
from standard.bindings.confirm import render_field
from standard.bindings.heuristics import NAME_PATTERNS, name_entity_types
from standard.config import Settings, SourceDbSettings
from standard.db.ident import ch_ident, pg_ident
from standard.norm import is_blank, norm_value
from standard.values.split import split_cell

SAMPLE_SIZE = 1_000  # distinct non-blank values, in md5 order
VOTE_VALUES = 20  # sample values in the model prompt
PROMPT_FILE = Path(__file__).parent / "prompts" / "column_type_v1.txt"
JSON_ARRAY_SHARE = 0.9  # profile json_array_share from which a column is suggested as json_array
LLM_SEED = 0  # fixed seed of the model request (P2-S02 sends the same)

# Distinct values of a column in md5 order. The blank ones SQL can see are dropped here, the others
# in Python (`is_blank`).
PG_SAMPLE = (
    "SELECT v FROM (SELECT DISTINCT {c}::text AS v FROM {t} WHERE {c} IS NOT NULL) d "
    "WHERE btrim(v) <> '' ORDER BY md5(v) LIMIT {n}"
)
PG_SAMPLE_ARRAY = (
    "SELECT v FROM (SELECT DISTINCT u.e::text AS v FROM {t}, unnest({c}) AS u(e) "
    "WHERE u.e IS NOT NULL) d WHERE btrim(v) <> '' ORDER BY md5(v) LIMIT {n}"
)
CH_SAMPLE = (
    "SELECT v FROM (SELECT DISTINCT toString({c}) AS v FROM {t} WHERE {c} IS NOT NULL) "
    "WHERE trimBoth(v) != '' ORDER BY lower(hex(MD5(v))) LIMIT {n}"
)
CH_SAMPLE_ARRAY = (
    "SELECT v FROM (SELECT DISTINCT toString(e) AS v FROM {t} ARRAY JOIN {c} AS e "
    "WHERE e IS NOT NULL) WHERE trimBoth(v) != '' ORDER BY lower(hex(MD5(v))) LIMIT {n}"
)
# The plan: the share of sample values whose norm_value equals a current trusted name of the type.
# Only global names count: no binding exists yet to scope a name to (#120).
MATCH_SQL = (
    "SELECT count(*) FROM unnest(%s::text[]) AS v(norm) WHERE EXISTS (SELECT 1 FROM "
    "ref.entity_name n WHERE n.entity_type = %s AND n.norm_name = v.norm AND n.valid_to IS NULL "
    "AND n.trusted AND n.scope_binding_id IS NULL)"
)
# Unique indexes of a table with their columns in index order (the key columns only, no INCLUDE
# columns, no expressions, no partial indexes), primary key first, then by index age (#128).
ROW_KEY_SQL = (
    "SELECT i.indisprimary, array_agg(a.attname::text ORDER BY k.ord), bool_and(a.attnotnull) "
    "FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid "
    "JOIN pg_namespace n ON n.oid = c.relnamespace "
    "CROSS JOIN LATERAL unnest(i.indkey::int2[]) WITH ORDINALITY AS k(attnum, ord) "
    "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum "
    "WHERE n.nspname = %s AND c.relname = %s AND i.indisunique AND i.indisvalid "
    "AND i.indpred IS NULL AND i.indexprs IS NULL AND k.ord <= i.indnkeyatts "
    "GROUP BY i.indexrelid, i.indisprimary ORDER BY i.indisprimary DESC, i.indexrelid"
)
LATEST_RUN_SQL = (
    "SELECT d.db_id, (SELECT run_id FROM work.profile_run r WHERE r.db_id = d.db_id "
    "AND r.status = 'done' ORDER BY run_id DESC LIMIT 1) FROM work.source_db d WHERE d.name = %s"
)
PROFILE_COLUMNS_SQL = (
    "SELECT schema_name, table_name, column_name, data_type, json_array_share "
    "FROM work.profile_column WHERE run_id = %s ORDER BY schema_name, table_name, column_name"
)
EXISTING_SQL = (
    "SELECT status FROM work.source_binding WHERE db_id = %s AND schema_name = %s "
    "AND table_name = %s AND column_name = %s"
)
# A binding that is no longer `suggested` is the owner's decision: a new suggestion never
# overwrites it (the WHERE of the DO UPDATE).
UPSERT_SQL = (
    "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, data_type, "
    "entity_type, value_format, row_key, detection, status, event_id) "
    "VALUES (%(db)s, %(schema)s, %(table)s, %(column)s, %(data_type)s, %(entity_type)s, "
    "%(value_format)s, %(row_key)s, %(detection)s, 'suggested', %(event)s) "
    "ON CONFLICT (db_id, schema_name, table_name, column_name) DO UPDATE SET "
    "data_type = EXCLUDED.data_type, entity_type = EXCLUDED.entity_type, "
    "value_format = EXCLUDED.value_format, row_key = EXCLUDED.row_key, "
    "detection = EXCLUDED.detection, event_id = EXCLUDED.event_id "
    "WHERE work.source_binding.status = 'suggested' RETURNING binding_id"
)
SYSTEM = events.Actor("std", "system")


class DetectError(Exception):
    """A suggestion that cannot start. The message says how to fix it (J11)."""


@dataclass(frozen=True)
class ColumnInfo:
    schema: str
    table: str
    column: str
    data_type: str
    json_array_share: float

    @property
    def is_array(self) -> bool:
        return self.data_type.endswith("[]") or self.data_type.startswith("Array(")


def suggest_format(col: ColumnInfo) -> str:
    """`native_array` for array columns, `json_array` for a profile share of at least 0.9, else
    `atomic`. `delimited` is never suggested (D9): the owner confirms it with a delimiter."""
    if col.is_array:
        return "native_array"
    return "json_array" if col.json_array_share >= JSON_ARRAY_SHARE else "atomic"


# --------------------------------------------------------------------------- the sample


def _pg_sample(conn: psycopg.Connection[Any], col: ColumnInfo, fmt: str) -> list[str]:
    template = PG_SAMPLE_ARRAY if fmt == "native_array" else PG_SAMPLE
    query = sql.SQL(template).format(
        c=pg_ident(col.column),
        t=pg_ident(col.schema, col.table),
        n=sql.Literal(SAMPLE_SIZE),
    )
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        return [r[0] for r in conn.execute(query).fetchall()]


def _ch_sample(client: Any, col: ColumnInfo, fmt: str) -> list[str]:
    template = CH_SAMPLE_ARRAY if fmt == "native_array" else CH_SAMPLE
    # Names go in only through ch_ident (02 §6); the stream call keeps `%` and `{` out of bind
    # parsing, as in the profile.
    query = template.format(
        c=ch_ident(col.column),
        t=f"{ch_ident(col.schema)}.{ch_ident(col.table)}",
        n=SAMPLE_SIZE,
    )
    with client.query_row_block_stream(query, settings={"readonly": 1}) as stream:
        return [v for block in stream for (v,) in block]


def values_of(cells: list[str], fmt: str) -> list[str]:
    """The values to match: the cells, or for `json_array` the elements of the cells that parse
    (an unclear cell gives none). ponytail: the elements of the sampled cells, not a sample of all
    elements; a column of huge arrays is judged by its first 1,000 cells."""
    if fmt != "json_array":
        return [v for v in cells if not is_blank(v)]
    parts = (split_cell(c, "json_array") or [] for c in cells)
    return [p for ps in parts for p in ps if not is_blank(p)]


def match_rates(
    ref: psycopg.Connection[Any], types: list[str], values: list[str]
) -> dict[str, float]:
    """Entity type -> share of the values whose `norm_value` is a trusted current name of it."""
    norms = [norm_value(v) for v in values]
    if not norms:
        return dict.fromkeys(types, 0.0)
    return {t: ref.execute(MATCH_SQL, [norms, t]).fetchone()[0] / len(norms) for t in types}  # type: ignore[index]


# --------------------------------------------------------------------------- the model vote


def prompt_text() -> tuple[str, str]:
    """The prompt template and its SHA-256."""
    data = PROMPT_FILE.read_bytes()
    return data.decode("utf-8"), hashlib.sha256(data).hexdigest()


def model_vote(
    settings: Settings, col: ColumnInfo, values: list[str], types: list[str]
) -> dict[str, Any] | str:
    """`"not configured"` without `STD_LLM_URL`; else the vote `{model, prompt_sha256, entity_type,
    confidence}` or, when the call fails, `{model, prompt_sha256, error}`. It never raises: a model
    failure never blocks a suggestion (plan). ponytail: one request, no retries (P2-S02's client
    retries and queues); the request uses the OpenAI-style `json_schema` response format."""
    from standard.cli import redact  # lazy: cli imports this module

    if not settings.std_llm_url:
        return "not configured"
    template, sha = prompt_text()
    result: dict[str, Any] = {"model": settings.std_llm_model, "prompt_sha256": sha}
    enum = [*types, "none"]
    try:
        if not settings.std_llm_model:
            raise DetectError("STD_LLM_MODEL is not set. Fix: set it in .env")
        prompt = template.format(
            types=", ".join(types),
            column=html.escape(col.column),
            table=html.escape(col.table),
            values="\n".join(html.escape(v) for v in values[:VOTE_VALUES]),
        )
        schema = {
            "type": "object",
            "properties": {
                "entity_type": {"type": "string", "enum": enum},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": ["entity_type", "confidence"],
            "additionalProperties": False,
        }
        headers = {"Authorization": f"Bearer {settings.std_gpu_api_key.get_secret_value()}"}
        response = httpx.post(
            settings.std_llm_url.rstrip("/") + "/chat/completions",
            headers=headers,
            timeout=httpx.Timeout(
                settings.std_gpu_read_timeout_s, connect=settings.std_gpu_connect_timeout_s
            ),
            json={
                "model": settings.std_llm_model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
                "seed": LLM_SEED,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "column_type", "strict": True, "schema": schema},
                },
            },
        )
        response.raise_for_status()
        answer = json.loads(response.json()["choices"][0]["message"]["content"])
        confidence = answer["confidence"]
        # red team round 1, RT[5]: bool is a subclass of int and `0 <= True <= 1` holds; the
        # schema says number, so a boolean is refused like any other wrong type.
        if (
            answer["entity_type"] not in enum
            or isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= confidence <= 1
        ):
            raise DetectError(f"the answer is outside the schema: {answer}")
        result |= {"entity_type": answer["entity_type"], "confidence": confidence}
    except Exception as exc:  # ponytail: any failure is recorded, none blocks the suggestion
        result["error"] = redact(f"{type(exc).__name__}: {exc}", settings)
    return result


# --------------------------------------------------------------------------- the suggestion


def choose(
    types: list[str], rates: dict[str, float], heuristic: dict[str, int], vote: dict[str, Any] | str
) -> str:
    """The type with the highest match rate; ties go to the name heuristic, then to the model
    vote. `none` when every rate is 0 and no signal points anywhere."""
    voted = vote.get("entity_type") if isinstance(vote, dict) else None

    def rank(t: str) -> tuple[float, int, int]:
        return rates[t], heuristic[t], int(t == voted)

    best = max(types, key=rank)  # the first of equals, in the order of `types`
    return best if rank(best) > (0, 0, 0) else "none"


def row_key(conn: psycopg.Connection[Any], col: ColumnInfo) -> list[str] | None:
    """The primary key, else the first unique index whose columns are all NOT NULL, else None."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        for primary, names, all_not_null in conn.execute(ROW_KEY_SQL, [col.schema, col.table]):
            if primary or all_not_null:
                return list(names)
    return None


def detect(
    settings: Settings,
    col: ColumnInfo,
    cells_of: Callable[[ColumnInfo, str], list[str]],
    ref: psycopg.Connection[Any],
    types: list[str],
) -> tuple[str, str, dict[str, Any]]:
    """(suggested type or 'none', value_format, detection JSON) of one column."""
    fmt = suggest_format(col)
    values = values_of(cells_of(col, fmt), fmt)
    hits = set(name_entity_types(col.column, col.table))
    heuristic = {t: int(t in hits) for t in types}
    rates = match_rates(ref, types, values)
    vote = model_vote(settings, col, values, types)
    suggested = choose(types, rates, heuristic, vote)
    detection = {
        "name_heuristic": heuristic,
        "match_rates": rates,
        "sample_size": len(values),
        "model_vote": vote,
        "suggested": suggested,
    }
    return suggested, fmt, detection


def _order(types: list[str]) -> list[str]:
    """Types in the plan's table order, then the rest alphabetically: the order breaks full ties."""
    known = [t for t in NAME_PATTERNS if t in types]
    return known + sorted(t for t in types if t not in known)


def run(settings: Settings, name: str) -> str:
    """Suggest a binding for every profiled column of `SRC_<NAME>_*`; returns the summary line.
    A binding the owner already confirmed or rejected is left alone."""
    src = settings.sources.get(name.lower())
    if src is None:
        known = ", ".join(sorted(settings.sources)) or "none"
        raise DetectError(
            f"no input database '{name}' in .env (found: {known}). Fix: add the SRC_"
            f"{name.upper()}_* block to .env"
        )
    done = kept = 0
    none: list[str] = []
    with (
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
    ):
        found = work.execute(LATEST_RUN_SQL, [name.lower()]).fetchone()
        if found is None or found[1] is None:
            raise DetectError(
                f"no finished profile run for '{name}'. "
                f"Fix: run `std profile run --db {name}` first"
            )
        db_id, run_id = found
        columns = [ColumnInfo(*r) for r in work.execute(PROFILE_COLUMNS_SQL, [run_id]).fetchall()]
        types = _order([r[0] for r in ref.execute("SELECT code FROM ref.entity_type")])
        work.commit()
        with _open(src) as (cells_of, key_of):
            for col in columns:
                status = work.execute(
                    EXISTING_SQL, [db_id, col.schema, col.table, col.column]
                ).fetchone()
                if status is not None and status[0] != "suggested":
                    kept += 1
                    continue
                suggested, fmt, detection = detect(settings, col, cells_of, ref, types)
                detection["profile_run_id"] = run_id
                event = events.record(
                    work,
                    SYSTEM,
                    "binding.suggest",
                    "source_column",
                    f"{name.lower()}.{col.schema}.{col.table}.{col.column}",
                    evidence={"profile_run_id": run_id},
                    payload={"entity_type": suggested, "value_format": fmt},
                )
                work.execute(
                    UPSERT_SQL,
                    {
                        "db": db_id,
                        "schema": col.schema,
                        "table": col.table,
                        "column": col.column,
                        "data_type": col.data_type,
                        "entity_type": None if suggested == "none" else suggested,
                        "value_format": fmt,
                        "row_key": key_of(col),
                        "detection": Jsonb(detection),
                        "event": event,
                    },
                )
                work.commit()
                done += 1
                if suggested == "none":
                    none.append(f"{col.schema}.{col.table}.{col.column}")
    lines = [f"std bindings suggest: {name.lower()}: {done} suggested, {kept} already decided"]
    # RT[2c]: the names come from the source database and may hold control characters.
    lines += [f"no type found: {render_field(c)}" for c in none]
    return "\n".join(lines)


@contextlib.contextmanager
def _open(
    src: SourceDbSettings,
) -> Iterator[
    tuple[Callable[[ColumnInfo, str], list[str]], Callable[[ColumnInfo], list[str] | None]]
]:
    """The input database, read-only: a sampler of a column's cells and the row key of its table.
    ClickHouse tables get no row key: writes go through ALIAS columns (D14)."""
    if src.kind == "postgres":
        with psycopg.connect(
            host=src.host,
            port=src.port,
            dbname=src.database,
            user=src.user,
            password=src.password.get_secret_value(),
            autocommit=True,
        ) as conn:
            yield (lambda col, fmt: _pg_sample(conn, col, fmt)), (lambda col: row_key(conn, col))
        return
    client = clickhouse_connect.get_client(
        host=src.host,
        port=src.port,
        username=src.user,
        password=src.password.get_secret_value(),
        database=src.database,
        secure=src.secure,
    )
    try:
        yield (lambda col, fmt: _ch_sample(client, col, fmt)), (lambda col: None)
    finally:
        client.close()
