"""Shared helpers of the P1-S02 contract tests (20-phase-1.md P1-S02; design.md D9, D12, D15).

Fixture tables are generated per test from the run seed (`STD_TEST_SEED`, 03 §1.3) in a fresh
database of the session's `src_pg` (PostgreSQL 16.15) or `src_ch` (ClickHouse 26.8.2.7): random
value sets whose duplicates differ only in case and spacing, contexts with NULLs and empty strings,
blank values, JSON arrays (valid, invalid, nested), delimited cells and native arrays. The binding
is written into the test's own `work_db` with `std_admin`; the stream runs as `std_app`.

Expected values come from the test itself: the generator keeps, for every cell it writes, the parts
the plan says that cell must give (a JSON array gives its strings and integers, a delimited cell its
stripped non-empty parts, a native array its non-NULL elements); the contexts come from the test's
own SELECT of the fixture table; `context_hash` is the plan's formula spelled out here. Nothing
here imports `standard.*` except `norm_value`, inside the function that needs it (03 §2).

Questions the plan leaves open are listed in evidence/P1-S02/progress.md; each is named where used.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import random
import string
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import clickhouse_connect
import psycopg
from clickhouse_connect.driver.client import Client as ChClient
from psycopg import sql
from psycopg.rows import dict_row
from support import gen
from support.containers import ChServer, PgServer, WorkDb

DELIMS = (",", ";", "|")
COUNTRIES = ["de", "fr", "us", None, ""]  # NULL and '' differ in PostgreSQL, not in ClickHouse
BLANKS = ["", " ", "   ", "\t"]
WEBSITES = {i: (None if i % 4 == 0 else f"site{i}.example") for i in range(1, 11)}  # 11, 12: no row
Key = tuple[str, str]  # (norm_value, context_hash)


def ctx_hash(ctx: dict[str, Any]) -> str:
    """The plan's formula (P1-S02 "Context"), spelled out here."""
    text = json.dumps(ctx, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chq(name: str) -> str:
    return "`" + name.replace("\\", "\\\\").replace("`", "``") + "`"


# --------------------------------------------------------------------------- generated cases


@dataclass
class Entry:
    id: int
    cell: Any  # str | list[str | None] | None, as stored in the source
    country: str | None
    company_id: int | None
    parts: list[str] | None  # what the plan says the cell gives; None = 'unclear'; [] = nothing


@dataclass
class Case:
    fmt: str  # value_format
    delimiter: str | None
    join: bool  # the context also has `domain` from a joined table (PostgreSQL only)
    entries: list[Entry] = field(default_factory=list)

    @property
    def multi(self) -> bool:
        return self.fmt in ("json_array", "delimited")

    def context_spec(self, kind: str) -> dict[str, Any]:
        if kind == "postgres":
            spec: dict[str, Any] = {"columns": {"country": 's."country"'}}
            if self.join:
                spec["columns"]["domain"] = 'j."website"'
                spec["join"] = 'LEFT JOIN "public"."company" j ON j."id" = s."company_id"'
            return spec
        return {"columns": {"country": "s.`country`"}}


def _word(r: random.Random) -> str:
    return "".join(r.choice(string.ascii_lowercase) for _ in range(r.randint(2, 9)))


def _pool(r: random.Random, n: int) -> list[str]:
    """n bases that differ after normalization (the index is part of each)."""
    return [f"{_word(r) if r.random() < 0.6 else gen.rand_name(r)} {i}" for i in range(n)]


def _variant(r: random.Random, base: str, *, pad: bool) -> str:
    out = r.choice([base, base.upper(), base.replace(" ", "   "), base.title()])
    if pad and r.random() < 0.4:
        out = r.choice(["  ", " ", "\t"]) + out + r.choice(["  ", " "])
    return out


def _json_cell(r: random.Random, pool: list[str]) -> tuple[str, list[str] | None]:
    kind = r.choice(["str", "str", "str", "int", "mixed", "bad"])
    if kind == "str":
        parts = [_variant(r, r.choice(pool), pad=False) for _ in range(r.randint(1, 4))]
        return json.dumps(parts, ensure_ascii=r.random() < 0.5), parts
    if kind == "int":
        nums = [r.randint(-50, 100000) for _ in range(r.randint(1, 4))]
        return json.dumps(nums), [str(n) for n in nums]
    if kind == "mixed":
        s, n = _variant(r, r.choice(pool), pad=False), r.randint(0, 999)
        return json.dumps([s, n]), [s, str(n)]
    return r.choice(
        ["[Python", '[["a"]]', '{"a":1}', "[1.5]", "[null]", "[true]", '"abc"', "not json"]
    ), None


def _delimited_cell(r: random.Random, pool: list[str], delim: str) -> tuple[str, list[str]]:
    while True:
        raw = [_variant(r, r.choice(pool), pad=True) for _ in range(r.randint(1, 4))]
        raw += [r.choice(["", " ", "  "]) for _ in range(r.randint(0, 2))]
        r.shuffle(raw)
        parts = [p.strip() for p in raw if p.strip()]
        if parts:
            return delim.join(raw), parts


def make_case(r: random.Random, fmt: str, *, join: bool = False, rows: int | None = None) -> Case:
    delim = r.choice(DELIMS) if fmt == "delimited" else None
    case = Case(fmt, delim, join)
    pool = _pool(r, r.randint(60, 150))
    for i in range(1, (rows or r.randint(1500, 3000)) + 1):
        country = r.choice(COUNTRIES)
        company = r.randint(1, 12) if join else None
        cell: Any
        parts: list[str] | None
        if r.random() < 0.05:
            cell, parts = None, []
        elif fmt == "atomic":
            cell = r.choice(BLANKS) if r.random() < 0.08 else _variant(r, r.choice(pool), pad=True)
            parts = [cell]
        elif fmt == "json_array":
            cell, parts = _json_cell(r, pool)
        elif fmt == "delimited":
            assert delim is not None
            cell, parts = _delimited_cell(r, pool, delim)
        else:  # native_array: the elements are not stripped; NULL elements, empty arrays
            cell = [
                None if r.random() < 0.1 else _variant(r, r.choice(pool), pad=True)
                for _ in range(r.choice([0, 1, 1, 2, 3, 4]))
            ]
            parts = [x for x in cell if x is not None]
        case.entries.append(Entry(i, cell, country, company, parts))
    return case


def domain_of(e: Entry) -> str | None:
    return None if e.company_id is None else WEBSITES.get(e.company_id)


# --------------------------------------------------------------------------- source databases


@contextlib.contextmanager
def pg_database(src_pg: PgServer) -> Iterator[PgServer]:
    name = f"p1s02_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
    try:
        yield dataclasses.replace(src_pg, database=name)
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


def pg_load(db: PgServer, case: Case) -> None:
    vtype = sql.SQL("text[]" if case.fmt == "native_array" else "text")
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        conn.execute("CREATE TABLE public.company (id int PRIMARY KEY, website text)")
        conn.execute(
            sql.SQL(
                "CREATE TABLE public.t (id int PRIMARY KEY, v {}, country text, company_id int)"
            ).format(vtype)
        )
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO public.company VALUES (%s, %s)", list(WEBSITES.items()))
            cur.executemany(
                "INSERT INTO public.t VALUES (%s, %s, %s, %s)",
                [(e.id, e.cell, e.country, e.company_id) for e in case.entries],
            )


def pg_contexts(db: PgServer, case: Case) -> dict[int, dict[str, Any]]:
    """id -> context of the rows still in the table, from the test's own SELECT (PostgreSQL keeps
    NULL as JSON null)."""
    with psycopg.connect(db.admin_url(db.database)) as conn:
        rows = conn.execute(
            "SELECT t.id, t.country, c.website FROM public.t t "
            "LEFT JOIN public.company c ON c.id = t.company_id"
        ).fetchall()
    return {i: ({"country": c, "domain": w} if case.join else {"country": c}) for i, c, w in rows}


def pg_delete(db: PgServer, ids: list[int]) -> None:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        conn.execute("DELETE FROM public.t WHERE id = ANY(%s)", [ids])


def ch_client(srv: ChServer) -> ChClient:
    return clickhouse_connect.get_client(
        host=srv.host,
        port=srv.port,
        username=srv.user,
        password=srv.password,
        database=srv.database,
    )


@contextlib.contextmanager
def ch_database(src_ch: ChServer) -> Iterator[ChServer]:
    name = f"p1s02_{uuid.uuid4().hex[:12]}"
    client = ch_client(src_ch)
    try:
        client.command(f"CREATE DATABASE {chq(name)}")
        yield dataclasses.replace(src_ch, database=name)
    finally:
        client.command(f"DROP DATABASE IF EXISTS {chq(name)} SYNC")
        client.close()


def ch_load(db: ChServer, case: Case) -> None:
    vtype = "Array(Nullable(String))" if case.fmt == "native_array" else "Nullable(String)"
    client = ch_client(db)
    try:
        client.command(
            f"CREATE TABLE {chq(db.database)}.t (id UInt64, v {vtype}, country Nullable(String)) "
            "ENGINE = MergeTree ORDER BY id"
        )
        data = []
        for e in case.entries:
            cell = [] if e.cell is None and case.fmt == "native_array" else e.cell
            data.append([e.id, cell, e.country])
        client.insert("t", data, column_names=["id", "v", "country"], database=db.database)
    finally:
        client.close()


def ch_contexts(db: ChServer) -> dict[int, dict[str, Any]]:
    """id -> context of the rows still in the table. ClickHouse has one unit for NULL and ''
    (owner answer P1-Q2 (a)), so NULL is '' here."""
    client = ch_client(db)
    try:
        rows = client.query("SELECT id, country FROM t").result_rows
    finally:
        client.close()
    return {int(i): {"country": "" if c is None else c} for i, c in rows}


def ch_delete(db: ChServer, ids: list[int]) -> None:
    client = ch_client(db)
    try:
        client.command(
            f"ALTER TABLE {chq(db.database)}.t DELETE WHERE id IN ({','.join(map(str, ids))}) "
            "SETTINGS mutations_sync = 2"
        )
    finally:
        client.close()


# --------------------------------------------------------------------------- the binding


def make_binding(
    work_db: WorkDb, case: Case, kind: str, schema: str, context: dict[str, Any] | None = None
) -> int:
    """A confirmed binding of column `v` of `<schema>.t`, written with std_admin; `context` is
    the case's own context unless given."""
    data_type = {"postgres": "text", "clickhouse": "String"}[kind]
    if case.fmt == "native_array":
        data_type = "text[]" if kind == "postgres" else "Array(Nullable(String))"
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p1-s02', 'system', 'binding.confirm', 'binding', 'p1-s02') "
            "RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) "
            "VALUES ('p1s02', %s, 'SRC_P1S02_') RETURNING db_id",
            [kind],
        ).fetchone()
        assert ev is not None and db is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, value_format, delimiter, context, status, event_id) "
            "VALUES (%s, %s, 't', 'v', %s, 'skill', %s, %s, %s, 'confirmed', %s) "
            "RETURNING binding_id",
            [
                db[0],
                schema,
                data_type,
                case.fmt,
                case.delimiter,
                json.dumps(case.context_spec(kind) if context is None else context),
                ev[0],
            ],
        ).fetchone()
    assert row is not None
    return int(row[0])


# --------------------------------------------------------------------------- expected values


@dataclass
class Exp:
    values: Counter[Key] = field(default_factory=Counter)  # occurrences per (norm, hash)
    spellings: dict[Key, set[str]] = field(default_factory=dict)
    variants: Counter[Key] = field(default_factory=Counter)  # occurrences per (raw part, hash)
    cells: dict[Key, list[Any]] = field(
        default_factory=dict
    )  # (raw cell, hash) -> [status, norms, n]


def expected(case: Case, contexts: dict[int, dict[str, Any]]) -> Exp:
    """What the plan says the stream gives for the rows in `contexts` (the ids still in the
    source table)."""
    from standard.norm import norm_value  # inside the function: 03 §2

    exp = Exp()
    by_id = {e.id: e for e in case.entries}
    for i, ctx in contexts.items():
        e = by_id[i]
        if e.cell is None:
            continue
        h = ctx_hash(ctx)
        if case.multi:
            norms = [norm_value(p) for p in e.parts or []]
            cell = exp.cells.setdefault(
                (e.cell, h), ["unclear" if e.parts is None else "ok", norms, 0]
            )
            cell[2] += 1
        for p in e.parts or []:
            k = (norm_value(p), h)
            exp.values[k] += 1
            exp.spellings.setdefault(k, set()).add(p)
            exp.variants[(p, h)] += 1
    return exp


# --------------------------------------------------------------------------- reading the result


def _rows(work_db: WorkDb, query: str, binding_id: int) -> list[dict[str, Any]]:
    with psycopg.connect(work_db.admin_url(), row_factory=dict_row) as conn:
        return conn.execute(query, [binding_id]).fetchall()


def read_values(work_db: WorkDb, binding_id: int) -> dict[Key, dict[str, Any]]:
    rows = _rows(work_db, "SELECT * FROM work.observed_value WHERE binding_id = %s", binding_id)
    out = {(r["norm_value"], r["context_hash"]): r for r in rows}
    assert len(out) == len(rows), "observed_value has two rows for one (norm_value, context_hash)"
    return out


def read_variants(work_db: WorkDb, binding_id: int) -> dict[Key, dict[str, Any]]:
    rows = _rows(work_db, "SELECT * FROM work.raw_variant WHERE binding_id = %s", binding_id)
    return {(r["raw_value"], r["context_hash"]): r for r in rows}


def read_cells(work_db: WorkDb, binding_id: int) -> dict[Key, dict[str, Any]]:
    rows = _rows(work_db, "SELECT * FROM work.raw_cell WHERE binding_id = %s", binding_id)
    return {(r["raw_cell"], r["context_hash"]): r for r in rows}


def wait_until(check: Callable[[], bool], what: str, timeout_s: int = 120) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(1)
    raise AssertionError(f"timed out after {timeout_s} s waiting for {what}")


# --------------------------------------------------------------------------- one prepared case


@dataclass
class Run:
    kind: str
    case: Case
    binding_id: int
    work_db: WorkDb
    db: Any  # PgServer or ChServer handle of the fixture database

    def stream(self) -> None:
        """One run of the unit under test, as std_app on the work database."""
        from standard.values.stream import stream_binding  # inside the function: 03 §2

        with psycopg.connect(self.work_db.app_url(), autocommit=True) as work:
            if self.kind == "postgres":
                with psycopg.connect(self.db.admin_url(self.db.database)) as src:
                    stream_binding(work, src, self.binding_id)
            else:
                client = ch_client(self.db)
                try:
                    stream_binding(work, client, self.binding_id)
                finally:
                    client.close()

    def contexts(self) -> dict[int, dict[str, Any]]:
        return pg_contexts(self.db, self.case) if self.kind == "postgres" else ch_contexts(self.db)

    def delete(self, ids: list[int]) -> None:
        (pg_delete if self.kind == "postgres" else ch_delete)(self.db, ids)


@contextlib.contextmanager
def prepared(
    request: Any, kind: str, fmt: str, join: bool, rng: random.Random, work_db: WorkDb
) -> Iterator[Run]:
    """The fixture table in a fresh source database, and a confirmed binding for it."""
    case = make_case(rng, fmt, join=join)
    if kind == "postgres":
        with pg_database(request.getfixturevalue("src_pg")) as db:
            pg_load(db, case)
            yield Run(kind, case, make_binding(work_db, case, kind, "public"), work_db, db)
    else:
        with ch_database(request.getfixturevalue("src_ch")) as db:
            ch_load(db, case)
            yield Run(kind, case, make_binding(work_db, case, kind, db.database), work_db, db)
