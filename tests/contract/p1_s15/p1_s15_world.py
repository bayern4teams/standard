"""Shared helpers of the P1-S15 contract tests (20-phase-1.md P1-S15, phase-1 exit and read-only
acceptance; exit criteria X1.1, X1.2, X1.3; 03 §10).

The exit gate tests the three bindings of the phase together in ONE world per test (the plan's
"a fresh fixture with 3 bindings"):

- `b_atom`: PostgreSQL `public.t.skills` — an atomic text column (the world of P1-S09/P1-S10);
- `b_multi`: PostgreSQL `public.m.skills` — a JSON-array column, the write-back of P1-S09 T05;
- `b_ch`: ClickHouse `people.skills` with the chained context of P1-S12 T04 (the country of the
  row's company, read from another table through the dictionary `std.ctx_<b>_country`).

Everything is built with the locked helpers of the steps that made these abilities (F5): the
owner's confirmations run under a pseudo-terminal (`p1_s04_world`), the DDL plans are run by the
test as the source servers' admin (`p1_s08_world`), and the decision units are NOT planted — the
binding's mappings come from a real `std run` (`p1_s06_world`'s pattern), because X1.1 is exactly
about that command. Reference names are planted in `stdref` with the test's own SQL, as in P1-S06:
some values have one trusted entity (`resolved`), some two (`ambiguous`), some none
(`unresolved`), and there is one blank value (`invalid`).

Every test drives the `std` CLI in a subprocess (03 §1.1) and reads the sources and stdwork with
its own SQL as the servers' admin (D1). Expected values come from the plan's text and from the
test's own construction (L2). Nothing here imports `standard.*` (03 §2).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import random
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import (
    CH_NAME,
    PG_NAME,
    action_confirm_args,
    action_text,
    as_user,
    ch_client,
    confirm_binding,
    make_env,
    new_name,
    out,
    owner_run,
    pg_run,
    pg_source,
    pg_table_state,
    run_ok,
    writemode_confirm_args,
    writemode_text,
)
from p1_s06_world import spellings
from p1_s08_world import (
    DBA_PLACEHOLDERS,
    DICT_SECRET,
    binding_id_of,
    ch_database,
    ch_logins,
    pg_relfilenode,
    pg_run_script,
    run_plan,
    set_context,
    split_ch,
    std_database,
)
from p1_s09_world import make_raws
from psycopg.rows import dict_row
from support.cli import run_std
from support.containers import SRC_CH_NAME, ChServer, PgServer, WorkDb

PG_TABLES = ("t", "m")
CH_TABLE = "people"
ROWS_T, ROWS_M, ROWS_CH = 300, 80, 150
N_RESOLVED, N_AMBIGUOUS, N_UNRESOLVED = 8, 3, 6
COMPANIES = {1: "FR", 2: "US", 3: "FR", 4: "US"}


# --------------------------------------------------------------------------- the source values


def value_bases(prefix: str) -> dict[str, list[str]]:
    """The fixture's distinct values: `resolved + ambiguous + unresolved` bases under `prefix`
    (the same construction as the P1-S06 world, minus the bulk rows)."""
    return {
        "resolved": [f"{prefix} r{i}" for i in range(N_RESOLVED)],
        "ambiguous": [f"{prefix} a{i}" for i in range(N_AMBIGUOUS)],
        "unresolved": [f"{prefix} u{i}" for i in range(N_UNRESOLVED)],
    }


def all_bases(groups: dict[str, list[str]]) -> list[str]:
    return [*groups["resolved"], *groups["ambiguous"], *groups["unresolved"]]


def chained_context(database: str) -> dict[str, object]:
    """The P1-S12 T04 chained context of `people.skills`: the country of the person's company,
    read from the table `<database>.company` through the dictionary `std.ctx_<b>_country`."""
    return {
        "columns": {"country": "j.`country`"},
        "join": f"LEFT JOIN `{database}`.`company` j ON j.`id` = s.`company_id`",
        "ch_context_dicts": [
            {
                "name": "country",
                "table": f"{database}.company",
                "key": "id",
                "attr": "country",
                "source_key": "company_id",
            }
        ],
    }


def load_pg_tables(db: PgServer, rng: random.Random, bases: list[str]) -> int:
    """`public.t (id, skills, note)` with atomic cells and `public.m (id, skills, note)` with
    JSON-array cells (1 to 3 parts of spellings) over the bases: the fixture of the plan's X1.1
    sentence, small on purpose (the exit gate certifies behaviour, not scale). Returns the row
    counts of both tables."""
    pg_run(
        db,
        [
            "CREATE TABLE public.t (id bigint PRIMARY KEY, skills text, note text)",
            "CREATE TABLE public.m (id bigint PRIMARY KEY, skills text, note text)",
        ],
    )
    raws = make_raws(rng, 0)  # the hostile spellings of the locked P1-S09 fixture
    t_rows: list[tuple[Any, ...]] = []
    for i in range(1, ROWS_T + 1):
        r = rng.random()
        spell = rng.choice(spellings(rng.choice(bases), 4))
        raw = None if r < 0.02 else ("  " if r < 0.04 else spell)
        t_rows.append((i, raw, "x" * 30))
    m_rows: list[tuple[Any, ...]] = []
    for i in range(1, ROWS_M + 1):
        if rng.random() < 0.03:
            skills = None
        else:
            parts = [rng.choice(spellings(rng.choice(bases), 4)) for _ in range(rng.randint(1, 3))]
            skills = json.dumps(parts)
        m_rows.append((i, skills, "y" * 30))
    # the hostile spellings as plain atomic cells (they must not break the run or the apply)
    t_rows += [(ROWS_T + 1 + i, raw, "z") for i, raw in enumerate(raws)]
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn, conn.cursor() as cur:
        for table, rows in (("t", t_rows), ("m", m_rows)):
            with cur.copy(f"COPY public.{table} (id, skills, note) FROM STDIN") as cp:  # noqa: S608
                for row in rows:
                    cp.write_row(row)
    return len(t_rows) + len(m_rows)


def load_ch_tables(admin: ChClient, database: str, rng: random.Random, bases: list[str]) -> None:
    """`<db>.people (id, skills, company_id)` and `<db>.company (id, country)` of the P1-S12 T04
    chained-context fixture, over the same bases."""
    admin.command(
        f"CREATE TABLE `{database}`.people (id UInt64, skills Nullable(String), "
        "company_id UInt64) ENGINE = MergeTree ORDER BY id"
    )
    admin.command(
        f"CREATE TABLE `{database}`.company (id UInt64, country String) "
        "ENGINE = MergeTree ORDER BY id"
    )
    admin.insert(
        "people",
        [
            [i, rng.choice(spellings(rng.choice(bases), 4)), rng.choice(list(COMPANIES))]
            for i in range(1, ROWS_CH + 1)
        ],
        column_names=["id", "skills", "company_id"],
        database=database,
    )
    admin.insert(
        "company",
        [[c, country] for c, country in COMPANIES.items()],
        column_names=["id", "country"],
        database=database,
    )


# --------------------------------------------------------------------------- stdref names


def plant_skill(refdb: PgServer, names: list[str]) -> int:
    """One active `skill` entity with these trusted global names (the P1-S06 planting); returns
    its entity ID."""
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as conn:
        row = conn.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
        assert row is not None
        entity_id = int(row[0])
        conn.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id)"
            " VALUES (%s, 'skill', 'active', 1, 0)",
            [entity_id],
        )
        for n in names:
            conn.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type,"
                " source_kind, trusted) VALUES (%s, 'skill', %s, %s, 'alias', 'p1s15', true)",
                [entity_id, n, n],
            )
    return entity_id


def plant_names(refdb: PgServer, groups: dict[str, list[str]]) -> None:
    """One entity per `resolved` name, two entities per `ambiguous` name, none for `unresolved`
    (the state layout of the P1-S06 world)."""
    for norm in groups["resolved"]:
        plant_skill(refdb, [norm])
    for norm in groups["ambiguous"]:
        plant_skill(refdb, [norm])
        plant_skill(refdb, [norm])


# --------------------------------------------------------------------------- the world


@dataclass(repr=False)
class ExitWorld:
    """A fresh fixture with the three confirmed, planned bindings of the exit gate. Nothing has
    run and nothing has been written when the block starts."""

    env: Path
    work: WorkDb
    refdb: PgServer
    pg_db: PgServer
    ch_db: ChServer
    ch_admin: ChClient
    b_atom: int
    b_multi: int
    b_ch: int
    prefix: str

    @property
    def pg_bindings(self) -> list[tuple[int, str]]:
        return [(self.b_atom, "t"), (self.b_multi, "m")]

    def work_rows(self, query: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        with psycopg.connect(self.work.admin_url(), autocommit=True, row_factory=dict_row) as conn:
            return conn.execute(query, params).fetchall()  # type: ignore[arg-type]

    def pg_scalar(self, query: str, params: list[Any] | None = None) -> Any:
        with psycopg.connect(self.pg_db.admin_url(self.pg_db.database), autocommit=True) as conn:
            row = conn.execute(query, params).fetchone()
        assert row is not None
        return row[0]

    # ---- `std run` (X1.1)
    def run_ok(self, binding_id: int) -> dict[str, Any]:
        """`std run --binding ID` (which must exit 0); returns the new `work.run` row."""
        before = self.pg_run_work("SELECT coalesce(max(run_id), 0) FROM work.run")
        r = run_std(["run", "--binding", str(binding_id)], self.env)
        assert r.returncode == 0, f"`std run` exited {r.returncode}:\n{out(r)}"
        runs = self.work_rows(
            "SELECT * FROM work.run WHERE run_id > %s ORDER BY run_id", [before]
        )
        assert len(runs) == 1, f"`std run` wrote {len(runs)} work.run rows, not 1: {runs}"
        assert (runs[0]["status"], runs[0]["binding_id"]) == ("done", binding_id), runs[0]
        return runs[0]

    def pg_run_work(self, query: str, params: list[Any] | None = None) -> Any:
        with psycopg.connect(self.work.admin_url(), autocommit=True) as conn:
            row = conn.execute(query, params).fetchone()
        assert row is not None
        return row[0]

    # ---- `std writeback apply` (X1.2, X1.3)
    def apply_ok(self, binding_id: int) -> str:
        r = run_std(["writeback", "apply", "--binding", str(binding_id)], self.env)
        assert r.returncode == 0, f"`std writeback apply` exited {r.returncode}:\n{out(r)}"
        return out(r)

    def batches(self, binding_id: int) -> list[dict[str, Any]]:
        return self.work_rows(
            "SELECT * FROM work.write_batch WHERE binding_id = %s ORDER BY batch_id", [binding_id]
        )

    # ---- snapshots
    def pg_snapshot(self, table: str) -> tuple[list[tuple[Any, ...]], str]:
        """The P1-S10 T01 snapshot of one bound table: its (name, type) columns and the SHA-256
        of its rows sorted by their text (all columns)."""
        columns, rows = pg_table_state(self.pg_db, table)
        text = "\n".join(sorted(repr(row) for row in rows))
        return columns, hashlib.sha256(text.encode("utf-8")).hexdigest()

    def ch_state(self) -> list[tuple[Any, ...]]:
        """`id, skills, company_id, skills_std_id, skills_std_status` of every person: the P1-S10
        T01 reading for ClickHouse (the ALIAS columns show the dictionary's answer)."""
        return [
            tuple(r)
            for r in self.ch_admin.query(
                f"SELECT id, skills, company_id, skills_std_id, skills_std_status "  # noqa: S608
                f"FROM `{self.ch_db.database}`.`{CH_TABLE}` ORDER BY id"
            ).result_rows
        ]

    def ch_map(self) -> list[tuple[Any, ...]]:
        """All rows of `std.map_<b_ch>`, sorted (a stable snapshot of the map)."""
        return sorted(
            tuple(r)
            for r in self.ch_admin.query(
                f"SELECT * FROM std.map_{self.b_ch}"  # noqa: S608
            ).result_rows
        )

    def ch_parts(self) -> list[tuple[Any, ...]]:
        """(name, rows, bytes_on_disk) of the active parts of the source table (X1.3)."""
        return [
            tuple(r)
            for r in self.ch_admin.query(
                "SELECT name, rows, bytes_on_disk FROM system.parts "
                "WHERE database = {d:String} AND table = {t:String} AND active ORDER BY name",
                {"d": self.ch_db.database, "t": CH_TABLE},
            ).result_rows
        ]

    def pg_relfilenodes(self) -> dict[str, int]:
        return {t: pg_relfilenode(self.pg_db, "public", t) for t in PG_TABLES}


@contextlib.contextmanager
def exit_world(
    refdb: PgServer,
    src_pg: PgServer,
    src_ch: ChServer,
    work_db: WorkDb,
    tmp_path: Path,
    rng: random.Random,
) -> Iterator[ExitWorld]:
    """The fixture of the plan's T01/T02/T03 sentences: two PostgreSQL bindings (atomic,
    JSON-array) and one ClickHouse binding with the chained context, each confirmed by the owner
    (P1-S03/P1-S04, locked helpers), planned and with the plan's script run by the test as the
    servers' admin (P1-S08/P1-S09/P1-S12, locked helpers), over planted trusted names. The Click-
    House app user is the restricted one of the plan; the PostgreSQL app user is the server's
    admin (write mode W, as in the P1-S09 world)."""
    prefix = f"zz p1s15 {uuid.uuid4().hex[:10]}"
    bases = all_bases(value_bases(prefix))
    plant_names(refdb, value_bases(prefix))
    with contextlib.ExitStack() as stack:
        pg_db = stack.enter_context(pg_source(src_pg))
        load_pg_tables(pg_db, rng, bases)
        database = new_name()
        stack.enter_context(std_database(src_ch))
        [(app, password)] = stack.enter_context(ch_logins(src_ch, 1))
        ch_db = stack.enter_context(ch_database(src_ch, database))
        admin = stack.enter_context(_closing(ch_client(ch_db)))
        load_ch_tables(admin, database, rng, bases)
        admin.command(f"GRANT SELECT ON `{database}`.* TO `{app}`")
        env = make_env(tmp_path, refdb, work_db, src_pg=pg_db, src_ch=ch_db)

        # the owner's confirmations on the PostgreSQL source (both bindings, mode W)
        run_ok(env, ["profile", "run", "--db", PG_NAME])
        run_ok(env, ["bindings", "suggest", "--db", PG_NAME])
        b_atom = confirm_binding(env, work_db, "t", "skills", "atomic")
        b_multi = confirm_binding(env, work_db, "m", "skills", "json_array")
        code, printed = owner_writemode(env, PG_NAME, "W")
        assert code == 0, f"`std writemode confirm` exited {code}:\n{printed[-2000:]}"
        for bid, table, col in ((b_atom, "t", "skills"), (b_multi, "m", "skills")):
            assert binding_id_of(work_db, table, col) == bid
            run_ok(env, ["actions", "suggest", "--binding", str(bid)])
            code, printed = owner_action(env, bid)
            assert code == 0, f"`std actions confirm` exited {code}:\n{printed[-2000:]}"
            script, _ = run_plan(env, PG_NAME, bid)
            pg_run_script(pg_db, script)
        pg_run(pg_db, ["ANALYZE public.t", "ANALYZE public.m"])

        # the owner's confirmations on the ClickHouse source (chained context, mode D)
        run_ok(env, ["profile", "run", "--db", CH_NAME])
        run_ok(env, ["bindings", "suggest", "--db", CH_NAME])
        b_ch = binding_id_of(work_db, CH_TABLE, "skills")
        set_context(env, b_ch, chained_context(database))
        b_ch = confirm_binding(env, work_db, CH_TABLE, "skills", "atomic")
        code, printed = owner_writemode(env, CH_NAME, "D")
        assert code == 0, f"`std writemode confirm` exited {code}:\n{printed[-2000:]}"
        run_ok(env, ["actions", "suggest", "--binding", str(b_ch)])
        code, printed = owner_action(env, b_ch)
        assert code == 0, f"`std actions confirm` exited {code}:\n{printed[-2000:]}"
        as_user(env, SRC_CH_NAME, app, password)
        script, _ = run_plan(env, CH_NAME, b_ch)
        for placeholder in DBA_PLACEHOLDERS:
            script = script.replace(placeholder, DICT_SECRET)
        for statement in split_ch(script):
            admin.command(statement)
        for name in (f"std.dict_{b_ch}", f"std.ctx_{b_ch}_country"):
            admin.command(f"SYSTEM RELOAD DICTIONARY {name}")

        yield ExitWorld(
            env, work_db, refdb, pg_db, ch_db, admin, b_atom, b_multi, b_ch, prefix
        )


# --------------------------------------------------------------------------- the CLI parts


@contextlib.contextmanager
def _closing(client: ChClient) -> Iterator[ChClient]:
    try:
        yield client
    finally:
        client.close()


def owner_writemode(env: Path, name: str, mode: str) -> tuple[int, str]:
    return owner_run(env, writemode_confirm_args(name, mode), writemode_text(name, mode))


def owner_action(env: Path, binding_id: int) -> tuple[int, str]:
    return owner_run(
        env,
        action_confirm_args(binding_id, in_place=False),
        action_text(binding_id, in_place=False),
    )
