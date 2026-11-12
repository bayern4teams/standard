"""Shared helpers of the P1-S09 contract tests (20-phase-1.md P1-S09, PostgreSQL chunked write-back;
design.md D14, D15, #31, #119).

Every test drives the `std` CLI in a subprocess (03 §1.1): `std writeback apply --binding ID
[--chunk-rows N]` writes `<col>_std_id` and `<col>_std_status` into the source table. The test
plays the owner and the DBA with the locked helpers of P1-S04 and P1-S08 (`prepare`: profile,
suggest, context, confirmed binding, confirmed write mode, confirmed column action; `run_plan` and
`pg_run_script`: the DBA runs the plan's script as the server's admin), then plants the decision
units of the binding in stdwork with its own SQL (what `std run` would have written: P1-S02 and
P1-S06 are built and locked, and their matcher is not under test here) and reads the result with
its own SQL as the server's admin (D1).

The source is `public.t (id, skills, company_id, country, note)` and `public.company (id, website,
city)` in a fresh database of the session's `src_pg` (PostgreSQL 16.15). Mode W (the app user is
the server's admin, so it may also VACUUM) is the default; mode D uses a login role that holds
exactly the grants of the plan. Every test runs on the plain `refdb` (no reference names).

Expected values come from the plan's text and from the test's own calculation over its own data and
over stdwork (L2): `oracle` recomputes, for every (raw value, context), the status text and the ID
by the rules of the plan (the ID only for `resolved`; `unresolved` is written as `needs_review`).
Nothing here imports `standard.*` (03 §2). The readings of the plan the tests lock are in
evidence/P1-S09/progress.md.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import random
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from p1_s04_world import PG_NAME, as_user, make_env, noise, out, pg_logins, pg_run, pg_source
from p1_s08_world import pg_run_script, prepare, run_plan
from psycopg.rows import dict_row
from support.cli import run_std
from support.containers import SRC_PG_NAME, PgServer, WorkDb

COL = "skills"
ID_COL, STATUS_COL = COL + "_std_id", COL + "_std_status"
ENTITY_TYPE = "skill"
# The status text of a mapping state (20-phase-1.md P1-S09 step 2, #38): `unresolved` too is
# written as `needs_review`; the ID is set only for `resolved` (D13).
STATUS_OF_STATE = {
    "resolved": "resolved",
    "needs_review": "needs_review",
    "unresolved": "needs_review",
    "ambiguous": "ambiguous",
    "invalid": "invalid",
}
# The states of the planted values, in rotation (most values resolved, as in a real run).
STATE_CYCLE = (
    "resolved",
    "resolved",
    "resolved",
    "needs_review",
    "ambiguous",
    "unresolved",
    "invalid",
)
COUNTRIES = ("DE", "FR", "US", "GB", None)
# The context of P1-S03 (20-phase-1.md "Binding context"): three keys and a join.
CONTEXT: dict[str, object] = {
    "columns": {"country": 's."country"', "domain": 'j."website"', "city": 'j."city"'},
    "join": 'LEFT JOIN "public"."company" j ON j."id" = s."company_id"',
}
CRASH = "STD_TEST_CRASH_AFTER_CHUNK"
MAX_WAIT = "STD_AUTOVACUUM_MAX_WAIT_S"
EXIT_WAITING_VACUUM = 4  # step 7
FILLER = "x" * 60  # a realistic row width: the two new columns are a small part of it
HOSTILE_RAW = [
    'it\'s "quoted" 9001',
    "tab\there 9002",
    "back\\slash 9003",
    "ünï çödé 日本 9004",
]
NO_SESSIONS_S = 60.0


# --------------------------------------------------------------------------- small helpers


def canon(ctx: Mapping[str, Any]) -> str:
    """The canonical JSON of a context (20-phase-1.md P1-S02, "Context")."""
    return json.dumps(ctx, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def hash_json(canonical: str) -> str:
    """The context hash of a canonical context JSON: SHA-256 as hex."""
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def norm(raw: str) -> str:
    """The plan's norm_value for the spellings the fixture makes: case and padding folded."""
    return " ".join(raw.lower().split())


def connect(db: PgServer, **kw: Any) -> psycopg.Connection[Any]:
    return psycopg.connect(db.admin_url(db.database), **kw)


def scalar(db: PgServer, query: str, params: list[Any] | None = None) -> Any:
    with connect(db, autocommit=True) as conn:
        row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


def work_rows(work: WorkDb, query: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    with psycopg.connect(work.admin_url(), autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()  # type: ignore[arg-type]


def quiesce(db: PgServer) -> None:
    """Wait until no other session is connected to the source database. A backend writes its
    counters to the statistics when it ends, so `pg_stat_user_tables` is complete afterwards."""
    deadline = time.monotonic() + NO_SESSIONS_S
    while time.monotonic() < deadline:
        n = scalar(
            db,
            "SELECT count(*) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid() "
            "AND backend_type = 'client backend'",
            [db.database],
        )
        if n == 0:
            return
        time.sleep(0.2)
    raise AssertionError(f"sessions are still connected to {db.database} after {NO_SESSIONS_S} s")


def n_tup_upd(db: PgServer, table: str = "t") -> int:
    quiesce(db)
    return int(
        scalar(
            db,
            "SELECT n_tup_upd FROM pg_stat_user_tables WHERE relid = format('public.%%I', %s::text)"
            "::regclass",
            [table],
        )
    )


# --------------------------------------------------------------------------- the CLI


def apply(
    env: Path,
    binding_id: int,
    *,
    chunk_rows: int | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    args = ["writeback", "apply", "--binding", str(binding_id)]
    if chunk_rows is not None:
        args += ["--chunk-rows", str(chunk_rows)]
    return run_std(args, env, extra_env=extra_env)


def apply_ok(env: Path, binding_id: int, **kw: Any) -> str:
    r = apply(env, binding_id, **kw)
    assert r.returncode == 0, f"`std writeback apply` exited {r.returncode}:\n{out(r)}"
    return out(r)


# --------------------------------------------------------------------------- the source


def make_companies(rng: random.Random, n: int) -> dict[int, tuple[str | None, str | None]]:
    """`company (id, website, city)`: some websites and cities are NULL."""
    return {
        i: (
            None if rng.random() < 0.2 else f"{noise(rng, 1)[0].split()[0]}.example",
            None if rng.random() < 0.2 else noise(rng, 1)[0].split()[0],
        )
        for i in range(1, n + 1)
    }


def make_raws(rng: random.Random, values: int) -> list[str]:
    """Raw spellings: each base value in three spellings (case and padding), the hostile ones
    (quotes, tab, backslash, Unicode) and two blank spellings."""
    raws: list[str] = []
    for base in noise(rng, values):
        raws += [base, base.upper(), f"  {base} "]
    return raws + HOSTILE_RAW + ["", "   "]


def ctx_of_row(
    row: tuple[Any, ...],
    companies: Mapping[int, tuple[str | None, str | None]],
    context: bool,
) -> dict[str, str | None]:
    """The context of a source row `(id, skills, company_id, country, note)`: what the three
    expressions of `CONTEXT` give for it (`{}` for a binding without context)."""
    if not context:
        return {}
    site, city = companies.get(row[2], (None, None))
    return {"country": row[3], "domain": site, "city": city}


def load_source(
    db: PgServer,
    rng: random.Random,
    rows: int,
    values: int,
    companies: int,
    context: bool,
) -> dict[tuple[str, str], int]:
    """Create and fill `public.t` and `public.company`; returns the row count of every distinct
    (raw value, canonical context JSON): the test's own `GROUP BY` of what it loaded."""
    pg_run(
        db,
        [
            "CREATE TABLE public.company (id int PRIMARY KEY, website text, city text)",
            "CREATE TABLE public.t (id bigint PRIMARY KEY, skills text, company_id int, "
            "country text, note text)",
        ],
    )
    comp = make_companies(rng, companies)
    raws = make_raws(rng, values)
    ids = list(comp)
    groups: dict[tuple[str, str], int] = {}
    with connect(db, autocommit=True) as conn, conn.cursor() as cur:
        with cur.copy("COPY public.company (id, website, city) FROM STDIN") as cp:
            for cid, (site, city) in comp.items():
                cp.write_row((cid, site, city))
        with cur.copy("COPY public.t (id, skills, company_id, country, note) FROM STDIN") as cp:
            for i in range(1, rows + 1):
                raw = None if rng.random() < 0.01 else rng.choice(raws)
                cid: int | None = None
                if ids:
                    r = rng.random()
                    cid = None if r < 0.03 else (999_999 if r < 0.05 else rng.choice(ids))
                row = (i, raw, cid, rng.choice(COUNTRIES), FILLER)
                cp.write_row(row)
                if raw is not None:
                    key = (raw, canon(ctx_of_row(row, comp, context)))
                    groups[key] = groups.get(key, 0) + 1
    return groups


# --------------------------------------------------------------------------- stdwork planting


def new_event(work: WorkDb, binding_id: int) -> int:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        row = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p1-s09', 'system', 'mapping.auto_approve', 'binding', %s) RETURNING event_id",
            [str(binding_id)],
        ).fetchone()
    assert row is not None
    event_id: int = row[0]
    return event_id


def state_of(value_id: int, norm_value: str) -> str:
    return "invalid" if norm_value == "" else STATE_CYCLE[value_id % len(STATE_CYCLE)]


def entity_default(value_id: int) -> int:
    return 10_000 + value_id


MAPPING_SQL = (
    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier, "
    "ref_fingerprint, event_id, valid_from, valid_to) VALUES (%s, %s, %s, %s, 'tier0.alias', 0, "
    "'p1s09', %s, %s::timestamptz, %s::timestamptz)"
)


def mapping_rows(
    value_id: int, state: str, entity: int | None, event_id: int
) -> list[tuple[Any, ...]]:
    """The current mapping of a value; every fifth value has an older, closed mapping too (a
    different entity), so only the current one may be written."""
    match = "exact" if state == "resolved" else "none"
    rows: list[tuple[Any, ...]] = [
        (value_id, state, entity, match, event_id, "2026-01-02 00:00:00+00", None)
    ]
    if value_id % 5 == 0:
        rows.append(
            (
                value_id,
                "resolved",
                900_000 + value_id,
                "exact",
                event_id,
                "2026-01-01 00:00:00+00",
                "2026-01-02 00:00:00+00",
            )  # fmt: skip
        )
    return rows


def plant(
    work: WorkDb,
    binding_id: int,
    groups: Mapping[tuple[str, str], int],
    entity_of: Callable[[int], int] = entity_default,
) -> None:
    """The decision units of the binding as `std run` would have written them: one observed
    value per (norm value, context), one raw variant per (raw value, context), the current
    mapping of each value (and an older closed one for every fifth)."""
    event_id = new_event(work, binding_id)
    value_ids: dict[tuple[str, str], int] = {}
    observed: list[tuple[Any, ...]] = []
    variants: list[tuple[Any, ...]] = []
    mappings: list[tuple[Any, ...]] = []
    occurrences: dict[int, int] = {}
    for (raw, ctx_json), n in groups.items():
        key = (norm(raw), ctx_json)
        if key not in value_ids:
            value_ids[key] = len(value_ids) + 1
            observed.append(
                (value_ids[key], binding_id, key[0], ctx_json, hash_json(ctx_json), raw)
            )
        vid = value_ids[key]
        occurrences[vid] = occurrences.get(vid, 0) + n
        variants.append((binding_id, raw, hash_json(ctx_json), vid, n))
    for (norm_value, _), vid in value_ids.items():
        state = state_of(vid, norm_value)
        entity = entity_of(vid) if state == "resolved" else None
        mappings += mapping_rows(vid, state, entity, event_id)
    with psycopg.connect(work.admin_url(), autocommit=True) as conn, conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO work.observed_value (value_id, binding_id, norm_value, context, "
            "context_hash, display_value, occurrences) OVERRIDING SYSTEM VALUE "
            "VALUES (%s, %s, %s, %s::jsonb, %s, %s, 1)",
            observed,
        )
        cur.executemany(
            "INSERT INTO work.raw_variant (binding_id, raw_value, context_hash, value_id, "
            "occurrences) VALUES (%s, %s, %s, %s, %s)",
            variants,
        )
        cur.executemany(MAPPING_SQL, mappings)
        cur.executemany(
            "UPDATE work.observed_value SET occurrences = %s WHERE value_id = %s",
            [(n, vid) for vid, n in occurrences.items()],
        )


# --------------------------------------------------------------------------- the world


@dataclass
class World:
    db: PgServer
    env: Path
    work: WorkDb
    binding_id: int
    context: bool
    app: str | None = None  # the restricted app user of mode D
    groups: dict[tuple[str, str], int] = field(default_factory=dict)

    def batches(self) -> list[dict[str, Any]]:
        return work_rows(
            self.work,
            "SELECT * FROM work.write_batch WHERE binding_id = %s ORDER BY batch_id",
            [self.binding_id],
        )

    def history_keys(self, batch_id: int | None = None) -> list[dict[str, Any]]:
        return work_rows(
            self.work,
            "SELECT k.* FROM work.write_history_key k JOIN work.write_batch b USING (batch_id) "
            "WHERE b.binding_id = %s AND (%s::bigint IS NULL OR k.batch_id = %s) "
            "ORDER BY k.batch_id, k.raw_value",
            [self.binding_id, batch_id, batch_id],
        )

    def apply(self, **kw: Any) -> subprocess.CompletedProcess[str]:
        return apply(self.env, self.binding_id, **kw)

    def apply_ok(self, **kw: Any) -> str:
        return apply_ok(self.env, self.binding_id, **kw)


def open_source(
    stack: contextlib.ExitStack, src_pg: PgServer, mode: str
) -> tuple[PgServer, tuple[str, str] | None]:
    """A fresh source database. Mode D: also a login role that may only connect to it."""
    if mode == "D":
        [login] = stack.enter_context(pg_logins(src_pg, 1))
        return stack.enter_context(pg_source(src_pg, [login])), login
    return stack.enter_context(pg_source(src_pg)), None


def dba_script(
    w_env: Path, db: PgServer, work: WorkDb, binding_id: int, login: tuple[str, str] | None
) -> None:
    """`std writeback plan`, run by the DBA as the server's admin; then the source statistics
    are current (the plan's chunking reads `pg_class`). The app user is made the restricted one
    in mode D before the plan, as the owner would."""
    if login:
        as_user(w_env, SRC_PG_NAME, *login)
    script, _ = run_plan(w_env, PG_NAME, binding_id)
    pg_run_script(db, script)
    pg_run(db, ["ANALYZE public.t"])


@contextlib.contextmanager
def world(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    rng: random.Random,
    *,
    mode: str = "W",
    rows: int = 20_000,
    values: int = 100,
    companies: int = 0,
    context: bool = False,
    entity_of: Callable[[int], int] = entity_default,
) -> Iterator[World]:
    """`rows` source rows over about `3 * values` raw spellings (and `companies` companies when
    `context`), the confirmed binding of `t.skills` with the confirmed write mode and column
    action, the DBA's script run, the decision units planted. Nothing has been written yet."""
    with contextlib.ExitStack() as stack:
        db, login = open_source(stack, src_pg, mode)
        groups = load_source(db, rng, rows, values, companies, context)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(
            env, work_db, PG_NAME, "t", COL, mode, context=CONTEXT if context else None
        )
        dba_script(env, db, work_db, binding_id, login)
        plant(work_db, binding_id, groups, entity_of)
        yield World(db, env, work_db, binding_id, context, login[0] if login else None, groups)


# --------------------------------------------------------------------------- the oracle


def oracle(
    work: WorkDb, binding_id: int, survivor: Mapping[int, int] | None = None
) -> dict[tuple[str, str], tuple[int | None, str]]:
    """For every (raw value, canonical context) of the binding: the (ID, status) the plan says
    the row gets, from the raw variant, its observed value and the current mapping of stdwork."""
    survivor = survivor or {}
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        found = conn.execute(
            "SELECT rv.raw_value, ov.context, vm.state, vm.entity_id FROM work.raw_variant rv "
            "JOIN work.observed_value ov ON ov.value_id = rv.value_id "
            "JOIN work.value_mapping vm ON vm.value_id = ov.value_id AND vm.valid_to IS NULL "
            "WHERE rv.binding_id = %s",
            [binding_id],
        ).fetchall()
    return {
        (raw, canon(ctx)): (
            survivor.get(entity, entity) if state == "resolved" else None,
            STATUS_OF_STATE[state],
        )
        for raw, ctx, state, entity in found
    }


@dataclass
class Report:
    rows: int = 0
    written: int = 0  # rows that carry their expected non-NULL result
    unwritten: int = 0  # rows still (NULL, NULL) that have a mapping
    wrong: list[str] = field(default_factory=list)  # rows with a value other than the expected one
    wrong_count: int = 0


def compare(
    w: World,
    want: Mapping[tuple[str, str], tuple[int | None, str]],
    *,
    table_rows: int | None = None,
) -> Report:
    """Read every row of `public.t` with the test's own join to `company` and compare its two new
    columns with the oracle. A row with no value, or whose (value, context) is not in the oracle,
    must stay (NULL, NULL)."""
    rep = Report()
    query = (
        "SELECT t.id, t.skills, t.country, c.website, c.city, t.skills_std_id, t.skills_std_status "
        "FROM public.t t LEFT JOIN public.company c ON c.id = t.company_id ORDER BY t.id"
    )
    with connect(w.db) as conn, conn.cursor(name="p1s09_compare") as cur:
        cur.itersize = 20_000
        cur.execute(query)  # type: ignore[call-overload]
        for rid, raw, country, site, city, got_id, got_status in cur:
            ctx = {"country": country, "domain": site, "city": city} if w.context else {}
            expected = (None, None) if raw is None else want.get((raw, canon(ctx)), (None, None))
            got = (got_id, got_status)
            rep.rows += 1
            if got == expected:
                rep.written += expected != (None, None)
            elif got == (None, None):
                rep.unwritten += 1
            else:
                rep.wrong_count += 1
                if len(rep.wrong) < 5:
                    rep.wrong.append(
                        f"id {rid} value {raw!r} ctx {ctx}: got {got}, want {expected}"
                    )
    if table_rows is not None:
        assert rep.rows == table_rows, f"{rep.rows} rows read, {table_rows} in the table"
    return rep


def assert_all_written(rep: Report, want: Mapping[Any, Any], rows: int) -> None:
    """Every row of the table has the result of the oracle, and most rows have a mapping (so the
    check cannot pass on a table the write-back never touched)."""
    assert rep.rows == rows, f"{rep.rows} rows read, {rows} expected"
    assert rep.wrong_count == 0, f"{rep.wrong_count} rows are wrong, first: {rep.wrong}"
    assert rep.unwritten == 0, f"{rep.unwritten} rows that have a mapping are still (NULL, NULL)"
    assert rep.written > rows // 2, f"only {rep.written} of {rows} rows were written"
    assert want, "the oracle is empty: nothing was planted"


def expected_rows(w: World, want: Mapping[tuple[str, str], tuple[int | None, str]]) -> int:
    """The number of rows of the table that the write-back must change: rows with a value (they
    all have a mapping, hence a status)."""
    return sum(n for key, n in w.groups.items() if key in want)


def assert_unchanged_columns(w: World, rows: int) -> None:
    """The write-back changed no source value."""
    assert scalar(w.db, "SELECT count(*) FROM public.t") == rows
    assert scalar(w.db, "SELECT count(*) FROM public.t WHERE note <> %s", [FILLER]) == 0


def table_size(db: PgServer, table: str = "t") -> int:
    return int(
        scalar(db, "SELECT pg_relation_size(format('public.%%I', %s::text)::regclass)", [table])
    )


def relfilenode(db: PgServer, table: str = "t") -> int:
    return int(
        scalar(
            db,
            "SELECT relfilenode::bigint FROM pg_class "
            "WHERE oid = format('public.%%I', %s::text)::regclass",
            [table],
        )
    )
