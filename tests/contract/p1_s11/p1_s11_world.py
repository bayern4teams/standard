"""Shared helpers of the P1-S11 contract tests (20-phase-1.md P1-S11, in-place correction; design.md
D16, D17, #33, #35, #42 to #45, #128).

Every test drives the `std` CLI in a subprocess (03 §1.1): `std writeback apply --binding ID
[--chunk-rows N]` of a binding whose column action is confirmed with `--in-place` also replaces the
source value by the name of its entity, for the values whose mapping is `resolved` with
`match_type = 'exact'`, and records one `work.write_history` row per changed row. The test plays
the owner and the DBA with the locked helpers of P1-S04, P1-S08 and P1-S09 (`prepare`-like steps,
the DBA's script run first, `dba_script`), plants the entities and their names in `stdref` and the
decision units of the binding in stdwork with its own SQL (what `std run` would have written:
P1-S06 and its matcher are not under test here), and reads the result with its own SQL as the
server's admin (D1).

The source is `public.t (id bigint PRIMARY KEY, skills text, note text)` in a fresh database of
the session's `src_pg`. Mode W (the app user is the server's admin) is the default; mode D uses a
login role that holds exactly the grants of the plan. Every test runs on the plain `refdb` (no
reference names: the names the test needs are planted and removed again).

Expected values come from the plan's text and from the test's own calculation over its own data
(L2). Nothing here imports `standard.*` (03 §2). The readings of the plan the tests lock are in
evidence/P1-S11/progress.md.
"""

from __future__ import annotations

import contextlib
import random
import re
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from p1_s04_world import (
    PG_NAME,
    action_confirm_args,
    action_text,
    make_env,
    out,
    owner_args,
    owner_run,
    pg_run,
    run_ok,
    writemode_confirm_args,
    writemode_text,
)
from p1_s08_world import binding_id_of
from p1_s09_world import (
    FILLER,
    MAPPING_SQL,
    STATUS_OF_STATE,
    apply,
    connect,
    dba_script,
    hash_json,
    new_event,
    norm,
    open_source,
    work_rows,
)
from support.containers import PgServer, WorkDb

COL = "skills"
SKIPPED = "inplace_skipped_no_unique_english"  # 20-phase-1.md P1-S11, "Replacement name"
EMPTY_CONTEXT = hash_json("{}")


# --------------------------------------------------------------------------- entities and names


@dataclass(frozen=True)
class Nm:
    """One row of `ref.entity_name` (10-phase-0.md P0-S04 and the trust table of P0-S09)."""

    name: str
    lang: str | None
    name_type: str
    source_kind: str
    trusted: bool = True
    closed: bool = False  # a former name: `valid_to` is set, so it is not current


def english(name: str, lang: str = "en-US") -> Nm:
    """A trusted `common` name in `lang`, as `esco_preferred` writes it (the trust table)."""
    return Nm(name, lang, "common", "esco_preferred")


@contextlib.contextmanager
def entities(
    refdb: PgServer, entity_type: str, name_sets: Sequence[Sequence[Nm]]
) -> Iterator[list[int]]:
    """One active entity of `entity_type` per name set in stdref, with its names, committed (the
    CLI is another process); the entity IDs. Removed again at the end."""
    ids: list[int] = []
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as conn:
        for names in name_sets:
            row = conn.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
            assert row is not None
            ids.append(int(row[0]))
            conn.execute(
                "INSERT INTO ref.entity (entity_id, entity_type, status, version, "
                "created_event_id) VALUES (%s, %s, 'active', 1, 0)",
                [ids[-1], entity_type],
            )
            for n in names:
                conn.execute(
                    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, lang, "
                    "name_type, source_kind, trusted, valid_from, valid_to) VALUES "
                    "(%s, %s, %s, %s, %s, %s, %s, %s, %s::timestamptz, %s::timestamptz)",
                    [
                        ids[-1],
                        entity_type,
                        n.name,
                        n.name.lower(),
                        n.lang,
                        n.name_type,
                        n.source_kind,
                        n.trusted,
                        "2020-01-01 00:00:00+00",
                        "2021-01-01 00:00:00+00" if n.closed else None,
                    ],
                )
    try:
        yield ids
    finally:
        with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as conn:
            conn.execute("DELETE FROM ref.entity_name WHERE entity_id = ANY(%s)", [ids])
            conn.execute("DELETE FROM ref.entity WHERE entity_id = ANY(%s)", [ids])


# --------------------------------------------------------------------------- the decision units


@dataclass
class Unit:
    """One decision unit of the binding: the raw spellings that share one normalized value and
    its current mapping (the match type only matters for `resolved`)."""

    raws: list[str]
    state: str
    match: str
    entity: int | None


def exact(raws: list[str], entity: int) -> Unit:
    return Unit(raws, "resolved", "exact", entity)


def spellings(base: str) -> list[str]:
    """Three raw spellings of one value (case and padding), the same `norm_value`."""
    assert norm(base.upper()) == norm(f"  {base} ") == norm(base)
    return [base, base.upper(), f"  {base} "]


def plant_units(
    work: WorkDb, binding_id: int, units: Sequence[Unit], counts: Mapping[str, int]
) -> None:
    """The decision units as `std run` would have written them: one observed value per unit, one
    raw variant per raw spelling, the current mapping. `counts` gives the rows of each raw."""
    event_id = new_event(work, binding_id)
    with psycopg.connect(work.admin_url(), autocommit=True) as conn, conn.cursor() as cur:
        for i, u in enumerate(units, 1):
            assert norm(u.raws[0]) != "", u
            occurrences = sum(counts[r] for r in u.raws)
            cur.execute(
                "INSERT INTO work.observed_value (value_id, binding_id, norm_value, context, "
                "context_hash, display_value, occurrences) OVERRIDING SYSTEM VALUE "
                "VALUES (%s, %s, %s, '{}'::jsonb, %s, %s, %s)",
                [i, binding_id, norm(u.raws[0]), EMPTY_CONTEXT, u.raws[0], occurrences],
            )
            for raw in u.raws:
                cur.execute(
                    "INSERT INTO work.raw_variant (binding_id, raw_value, context_hash, value_id, "
                    "occurrences) VALUES (%s, %s, %s, %s, %s)",
                    [binding_id, raw, EMPTY_CONTEXT, i, counts[raw]],
                )
            cur.execute(
                MAPPING_SQL,
                [i, u.state, u.entity, u.match, event_id, "2026-01-02 00:00:00+00", None],
            )


# --------------------------------------------------------------------------- the world


@dataclass
class World:
    db: PgServer
    env: Path
    work: WorkDb
    binding_id: int
    units: list[Unit]
    originals: dict[int, str | None]  # source row id -> the value it was loaded with
    login: tuple[str, str] | None = None
    printed: list[str] = field(default_factory=list)

    def apply(self, **kw: Any) -> subprocess.CompletedProcess[str]:
        r = apply(self.env, self.binding_id, **kw)
        self.printed.append((r.stdout or "") + (r.stderr or ""))
        return r

    def apply_ok(self, **kw: Any) -> str:
        r = self.apply(**kw)
        assert r.returncode == 0, f"`std writeback apply` exited {r.returncode}:\n{out(r)}"
        return out(r)

    def batches(self) -> list[dict[str, Any]]:
        return work_rows(
            self.work,
            "SELECT * FROM work.write_batch WHERE binding_id = %s ORDER BY batch_id",
            [self.binding_id],
        )

    def history(self) -> list[dict[str, Any]]:
        return work_rows(
            self.work,
            "SELECT h.*, b.kind, b.status AS batch_status FROM work.write_history h "
            "JOIN work.write_batch b USING (batch_id) WHERE b.binding_id = %s "
            "ORDER BY h.batch_id, h.row_key::text",
            [self.binding_id],
        )

    def skipped_reported(self) -> int | None:
        """The count `inplace_skipped_no_unique_english`: in the payload of a `writeback.apply`
        event (summed over its events), else in what the command printed. None if it is neither."""
        found: list[int] = []

        def walk(x: Any) -> None:
            if isinstance(x, dict):
                for k, v in x.items():
                    if k == SKIPPED and isinstance(v, int):
                        found.append(v)
                    else:
                        walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        for row in work_rows(
            self.work, "SELECT payload FROM work.decision_event WHERE action = 'writeback.apply'"
        ):
            walk(row["payload"])
        if found:
            return sum(found)
        hits = [int(m) for m in re.findall(SKIPPED + r"\W{1,4}(\d+)", "\n".join(self.printed))]
        return sum(hits) if hits else None


def source_rows(db: PgServer) -> dict[int, tuple[str | None, int | None, str | None, str]]:
    """Every row of `public.t`: id -> (skills, skills_std_id, skills_std_status, note)."""
    with connect(db, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT id, skills, skills_std_id, skills_std_status, note FROM public.t ORDER BY id"
        ).fetchall()
    return {r[0]: (r[1], r[2], r[3], r[4]) for r in rows}


def expected_rows(
    w: World, name_of: Mapping[int, str | None]
) -> dict[int, tuple[str | None, int | None, str | None]]:
    """What each row must be after `apply`, from the plan's rules and the test's own data: a row
    whose raw value belongs to a unit gets that unit's ID (only if `resolved`) and status text;
    its value becomes `name_of[entity]` only if the unit is `resolved` and `exact` and the
    entity has a chosen name; every other row stays as it was, with NULL ID and status."""
    unit_of = {raw: u for u in w.units for raw in u.raws}
    want: dict[int, tuple[str | None, int | None, str | None]] = {}
    for rid, raw in w.originals.items():
        u = unit_of.get(raw) if raw is not None else None
        if u is None:
            want[rid] = (raw, None, None)
            continue
        entity = u.entity if u.state == "resolved" else None
        value = raw
        if u.state == "resolved" and u.match == "exact" and name_of.get(u.entity or 0):
            value = name_of[u.entity or 0]
        want[rid] = (value, entity, STATUS_OF_STATE[u.state])
    return want


def assert_rows(w: World, want: Mapping[int, tuple[str | None, int | None, str | None]]) -> None:
    """Every row of the table has the expected value, ID and status; the other columns are as
    loaded (#33: no source column but the bound one changes)."""
    got = source_rows(w.db)
    assert got.keys() == want.keys(), f"{len(got)} rows, {len(want)} expected"
    wrong = [
        f"id {rid}: got {got[rid][:3]}, want {want[rid]} (loaded {w.originals[rid]!r})"
        for rid in sorted(want)
        if got[rid][:3] != want[rid]
    ]
    assert not wrong, f"{len(wrong)} of {len(want)} rows are wrong, first: {wrong[:5]}"
    assert all(g[3] == FILLER for g in got.values()), "a column other than the bound one changed"


# --------------------------------------------------------------------------- the source


def load_source(
    db: PgServer,
    rng: random.Random,
    units: Sequence[Unit],
    per_raw: int,
    *,
    extra: Sequence[str] = (),
    nulls: int = 0,
    keyed: bool = True,
) -> tuple[dict[int, str | None], dict[str, int]]:
    """Create and fill `public.t`: `per_raw` rows for every raw spelling of every unit, one row
    for every `extra` value (it has no unit), `nulls` NULL rows, in random order. Returns the
    value of every row id and the row count of every raw spelling (the test's own `GROUP BY`)."""
    pg_run(
        db,
        [
            f"CREATE TABLE public.t (id bigint {'PRIMARY KEY' if keyed else ''}, "
            f'"{COL}" text, note text)'
        ],
    )
    values: list[str | None] = [raw for u in units for raw in u.raws for _ in range(per_raw)]
    values += list(extra) + [None] * nulls
    rng.shuffle(values)
    originals = {i: v for i, v in enumerate(values, 1)}
    counts: dict[str, int] = {}
    for v in values:
        if v is not None:
            counts[v] = counts.get(v, 0) + 1
    with (
        connect(db, autocommit=True) as conn,
        conn.cursor() as cur,
        cur.copy("COPY public.t (id, skills, note) FROM STDIN") as cp,
    ):
        for rid, v in originals.items():
            cp.write_row((rid, v, FILLER))
    return originals, counts


AUDIT_SQL = [
    # Test-only: when the bound value of a row changes, record the time (clock_timestamp(), not
    # the transaction start) and count the changes of the row.
    "ALTER TABLE public.t ADD COLUMN changed_at timestamptz, "
    "ADD COLUMN n_changes int NOT NULL DEFAULT 0",
    "CREATE FUNCTION public.t_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    "NEW.changed_at := clock_timestamp(); NEW.n_changes := OLD.n_changes + 1; RETURN NEW; END $$",
    f'CREATE TRIGGER t_audit BEFORE UPDATE ON public.t FOR EACH ROW WHEN (OLD."{COL}" '
    f'IS DISTINCT FROM NEW."{COL}") EXECUTE FUNCTION public.t_audit()',
]


# --------------------------------------------------------------------------- the owner


def confirm_typed(env: Path, work: WorkDb, entity_type: str) -> int:
    """Confirm the suggested binding of `t.skills` as a column of `entity_type` (P1-S03, built
    and locked); returns its binding ID."""
    binding_id = binding_id_of(work, "t", COL)
    code, printed = owner_run(
        env,
        owner_args(
            "bindings",
            "confirm",
            "--binding",
            str(binding_id),
            "--type",
            entity_type,
            "--format",
            "atomic",
        ),  # fmt: skip
        f"confirm binding {binding_id} {entity_type} atomic",
    )
    assert code == 0, f"`std bindings confirm` exited {code}:\n{printed[-2000:]}"
    return binding_id


def prepare(env: Path, work: WorkDb, entity_type: str, mode: str, *, in_place: bool) -> int:
    """Everything the owner does before a plan (P1-S03 and P1-S04, built and locked): profile
    and suggest as the source server's admin, the confirmed binding of `t.skills` as a column of
    `entity_type`, the confirmed write mode, the suggested and confirmed column action (with
    `--in-place` when asked). Returns the binding ID."""
    run_ok(env, ["profile", "run", "--db", PG_NAME])
    run_ok(env, ["bindings", "suggest", "--db", PG_NAME])
    binding_id = confirm_typed(env, work, entity_type)
    code, printed = owner_run(
        env, writemode_confirm_args(PG_NAME, mode), writemode_text(PG_NAME, mode)
    )
    assert code == 0, f"`std writemode confirm` exited {code}:\n{printed[-2000:]}"
    run_ok(env, ["actions", "suggest", "--binding", str(binding_id)])
    code, printed = owner_run(
        env,
        action_confirm_args(binding_id, in_place=in_place),
        action_text(binding_id, in_place=in_place),
    )
    assert code == 0, f"`std actions confirm` exited {code}:\n{printed[-2000:]}"
    return binding_id


@contextlib.contextmanager
def world(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    rng: random.Random,
    units: Sequence[Unit],
    *,
    entity_type: str,
    per_raw: int = 1,
    extra: Sequence[str] = (),
    nulls: int = 0,
    mode: str = "W",
    in_place: bool = True,
    keyed: bool = True,
    audit: bool = False,
    plan: bool = True,
) -> Iterator[World]:
    """The source table over the raw spellings of `units`, the confirmed binding of `t.skills`
    with the confirmed write mode and column action, the DBA's script run (`plan`), the decision
    units planted. Nothing has been written yet."""
    with contextlib.ExitStack() as stack:
        db, login = open_source(stack, src_pg, mode)
        originals, counts = load_source(
            db, rng, units, per_raw, extra=extra, nulls=nulls, keyed=keyed
        )
        if audit:
            pg_run(db, AUDIT_SQL)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, entity_type, mode, in_place=in_place)
        if plan:
            dba_script(env, db, work_db, binding_id, login)
        plant_units(work_db, binding_id, units, counts)
        yield World(db, env, work_db, binding_id, list(units), originals, login)


def audit_rows(db: PgServer) -> dict[int, tuple[Any, int]]:
    """id -> (changed_at, n_changes) of every row (the test-only trigger of `AUDIT_SQL`)."""
    with connect(db, autocommit=True) as conn:
        rows = conn.execute("SELECT id, changed_at, n_changes FROM public.t").fetchall()
    return {r[0]: (r[1], r[2]) for r in rows}
