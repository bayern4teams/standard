"""Shared helpers of the P1-S12 contract tests (20-phase-1.md P1-S12, ClickHouse map refresh;
design.md D14, D15, #40, #117, #126).

Every test drives the `std` CLI in a subprocess (03 §1.1): `std writeback apply --binding ID`
writes the map `std.map_<binding>` for a ClickHouse binding, swaps it in and reloads the
dictionaries, and the source table's ALIAS columns `<col>_std_id` and `<col>_std_status` then show
the result. The test plays the owner and the DBA with the locked helpers of P1-S04 and P1-S08
(`ch_case`: profile, suggest, context, confirmed binding, confirmed write mode D, confirmed column
action, `std writeback plan` run as the restricted app user; `ChCase.run_script`: the DBA runs the
plan's script as the server's admin), then plants the decision units of the binding in stdwork
with its own SQL (what `std run` would have written: P1-S06 is built and locked, and its matcher
is not under test here) and reads the ALIAS columns, `system.parts`, `system.dictionaries` and
`std.map_<binding>` with its own SQL as the server's admin (D1). The apply runs as the restricted
app user of the plan (`SELECT, INSERT, CREATE TABLE, DROP TABLE ON std.*` and `SYSTEM RELOAD
DICTIONARY`), never as the admin.

The source is `<fresh database>.t (id, skills, ...)` in the session's `src_ch` (ClickHouse
26.8.2.7).
Every test runs on the plain `refdb` (no reference names).

Expected values come from the plan's text and from the test's own calculation over its own data and
over stdwork (L2): the planting pieces and `oracle` of the P1-S09 tests recompute, for every
(raw value, context), the status text and the ID by the rules of the plan (the ID only for
`resolved`; `unresolved` is written as `needs_review`). ClickHouse shows no ID as NULL in an
atomic column and as `0` inside an array (D15). Nothing here imports `standard.*` (03 §2). The
readings of the plan the tests lock are in evidence/P1-S12/progress.md.
"""

from __future__ import annotations

import contextlib
import dataclasses
import random
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import new_name
from p1_s08_world import ChCase, ch_case, run_apply
from p1_s09_world import (
    STATE_CYCLE,
    canon,
    entity_default,
    hash_json,
    make_raws,
    mapping_rows,
    new_event,
    norm,
    work_rows,
)
from support.containers import ChServer, PgServer, WorkDb

COL = "skills"
ID_COL, STATUS_COL = COL + "_std_id", COL + "_std_status"
COUNTRIES = ("DE", "FR", "US", "GB", None)
FILLER = "x" * 40
NO_CONTEXT = canon({})
NO_CONTEXT_HASH = hash_json(NO_CONTEXT)

# The same-table context of the ClickHouse binding: the `country` column of the table itself.
SAME_TABLE_CONTEXT: dict[str, object] = {"columns": {"country": "s.`country`"}}

State = Callable[[int, str], str]


# --------------------------------------------------------------------------- the world


@dataclass(repr=False)
class ChWorld:
    """A ClickHouse source with the confirmed binding of `t.skills`, planned as the app user."""

    case: ChCase
    env: Path
    work: WorkDb
    db: ChServer
    plan_script: str = ""
    groups: dict[tuple[str, str], int] = field(default_factory=dict)

    @property
    def binding_id(self) -> int:
        return self.case.binding_id

    @property
    def admin(self) -> ChClient:
        return self.case.admin

    def apply(self) -> tuple[int, str]:
        """`std writeback apply --binding ID` as the app user: (exit code, output)."""
        return run_apply(self.env, self.binding_id)

    def apply_ok(self) -> str:
        code, printed = self.apply()
        assert code == 0, f"`std writeback apply` exited {code}:\n{printed[-2000:]}"
        return printed

    def table(self, name: str = "t") -> str:
        return f"`{self.db.database}`.`{name}`"

    def sql(self, *words: str) -> str:
        """One statement of the test's own names (quoted by the caller), joined by blanks."""
        return " ".join(words)

    def count(self, table: str, *where: str) -> int:
        """`SELECT count() FROM <table> [WHERE ...]`; `table` is `t` or a full name `std.x`."""
        name = table if "." in table else self.table(table)
        return int(self.scalar(self.sql("SELECT count() FROM", name, *where)))

    def scalar(self, query: str, parameters: dict[str, Any] | None = None) -> Any:
        return self.admin.query(query, parameters=parameters).result_rows[0][0]

    def rows(self, query: str, parameters: dict[str, Any] | None = None) -> list[tuple[Any, ...]]:
        return [tuple(r) for r in self.admin.query(query, parameters=parameters).result_rows]

    def batches(self) -> list[dict[str, Any]]:
        """`work.write_batch` of the binding (20-phase-1.md P1-S09), oldest first."""
        return work_rows(
            self.work,
            "SELECT * FROM work.write_batch WHERE binding_id = %s ORDER BY batch_id",
            [self.binding_id],
        )

    def history_keys(self, batch_id: int) -> list[dict[str, Any]]:
        return work_rows(
            self.work,
            "SELECT * FROM work.write_history_key WHERE batch_id = %s ORDER BY raw_value",
            [batch_id],
        )


@contextlib.contextmanager
def ch_world(
    refdb: PgServer,
    src_ch: ChServer,
    work_db: WorkDb,
    tmp_path: Path,
    *,
    build: Callable[[ChClient, str], None],
    fmt: str = "atomic",
    context: dict[str, object] | None = None,
    table: str = "t",
    database: str = "",
    dba: bool = True,
) -> Iterator[ChWorld]:
    """A fresh ClickHouse database that `build(client, database)` fills, the confirmed binding of
    `table.skills` in write mode D, its plan (run as the app user) and, when `dba`, the plan's
    script run by the DBA. Nothing of stdwork is planted and nothing is applied yet.
    The database name is `new_name()`: short, so that no random Unicode name can exceed
    ClickHouse's limit for the encoded table path (the trap of P1-S08 T05)."""
    database = database or new_name()
    with ch_case(
        refdb, src_ch, work_db, tmp_path,
        database=database, build=lambda c: build(c, database), table=table, column=COL,
        fmt=fmt, context=context,
    ) as case:  # fmt: skip
        if dba:
            case.run_script()
        env = tmp_path / "env" / ".env"  # `make_env` of P1-S04 writes it there
        db = dataclasses.replace(src_ch, database=database)
        yield ChWorld(case, env, work_db, db, case.script)


# --------------------------------------------------------------------------- the source


def atomic_rows(
    rng: random.Random, rows: int, values: int, *, context: bool
) -> tuple[list[list[object]], dict[tuple[str, str], int]]:
    """Rows `[id, skills, country, note]` over about `3 * values` raw spellings (case and padding
    variants, hostile spellings, blanks, some NULL), and the row count of every distinct (raw
    value, canonical context JSON): the test's own `GROUP BY` of what it loaded. The context is
    `{"country": <the row's country>}` (NULL is `null`) or `{}`."""
    raws = make_raws(rng, values)
    data: list[list[object]] = []
    groups: dict[tuple[str, str], int] = {}
    for i in range(1, rows + 1):
        raw = None if rng.random() < 0.01 else rng.choice(raws)
        country = rng.choice(COUNTRIES)
        data.append([i, raw, country, FILLER])
        if raw is not None:
            key = (raw, canon({"country": country} if context else {}))
            groups[key] = groups.get(key, 0) + 1
    return data, groups


def create_atomic_table(client: ChClient, database: str, data: Sequence[Sequence[object]]) -> None:
    client.command(
        f"CREATE TABLE `{database}`.t (id UInt64, skills Nullable(String), "
        "country Nullable(String), note String) ENGINE = MergeTree ORDER BY id"
    )
    client.insert("t", data, column_names=["id", "skills", "country", "note"], database=database)


# --------------------------------------------------------------------------- stdwork planting


def cycle_state(value_id: int, norm_value: str) -> str:
    """The state of a planted value: the rotation of P1-S09 (most values resolved), `invalid` for
    a blank one."""
    return "invalid" if norm_value == "" else STATE_CYCLE[value_id % len(STATE_CYCLE)]


def plant(
    work: WorkDb,
    binding_id: int,
    groups: Mapping[tuple[str, str], int],
    *,
    state_of: State = cycle_state,
    entity_of: Callable[[int], int] = entity_default,
    variants: bool = True,
) -> dict[tuple[str, str], int]:
    """The decision units of the binding as `std run` would have written them: one observed value
    per (norm value, context), one raw variant per (raw value, context) when `variants`, the
    current mapping of each value (and an older closed one for every fifth). Returns the value ID
    of every (norm value, context JSON)."""
    event_id = new_event(work, binding_id)
    value_ids: dict[tuple[str, str], int] = {}
    observed: list[tuple[Any, ...]] = []
    raw_variants: list[tuple[Any, ...]] = []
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
        raw_variants.append((binding_id, raw, hash_json(ctx_json), vid, n))
    for (norm_value, _), vid in value_ids.items():
        state = state_of(vid, norm_value)
        mappings += mapping_rows(
            vid, state, entity_of(vid) if state == "resolved" else None, event_id
        )
    with psycopg.connect(work.admin_url(), autocommit=True) as conn, conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO work.observed_value (value_id, binding_id, norm_value, context, "
            "context_hash, display_value, occurrences) OVERRIDING SYSTEM VALUE "
            "VALUES (%s, %s, %s, %s::jsonb, %s, %s, 1)",
            observed,
        )
        if variants:
            cur.executemany(
                "INSERT INTO work.raw_variant (binding_id, raw_value, context_hash, value_id, "
                "occurrences) VALUES (%s, %s, %s, %s, %s)",
                raw_variants,
            )
        cur.executemany(
            "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
            "tier, ref_fingerprint, event_id, valid_from, valid_to) VALUES (%s, %s, %s, %s, "
            "'tier0.alias', 0, 'p1s12', %s, %s::timestamptz, %s::timestamptz)",
            mappings,
        )
        cur.executemany(
            "UPDATE work.observed_value SET occurrences = %s WHERE value_id = %s",
            [(n, vid) for vid, n in occurrences.items()],
        )
    return value_ids


def remap(work: WorkDb, binding_id: int) -> int:
    """A later decision for the binding: every current mapping of an even value ID is closed; a
    `resolved` one gets a new entity (`+ 500000`), any other becomes `resolved` as entity
    `700000 + value ID`. Returns the number of values changed."""
    event_id = new_event(work, binding_id)
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        current = conn.execute(
            "SELECT vm.mapping_id, vm.value_id, vm.state, vm.entity_id FROM work.value_mapping vm "
            "JOIN work.observed_value ov USING (value_id) WHERE ov.binding_id = %s "
            "AND vm.valid_to IS NULL AND vm.value_id %% 2 = 0 ORDER BY vm.value_id",
            [binding_id],
        ).fetchall()
        for mapping_id, value_id, state, entity in current:
            conn.execute(
                "UPDATE work.value_mapping SET valid_to = '2026-02-01 00:00:00+00' "
                "WHERE mapping_id = %s",
                [mapping_id],
            )
            conn.execute(
                "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
                "tier, ref_fingerprint, event_id, valid_from) VALUES (%s, 'resolved', %s, 'exact', "
                "'review', 0, 'p1s12', %s, '2026-02-01 00:00:00+00')",
                [
                    value_id,
                    entity + 500_000 if state == "resolved" else 700_000 + value_id,
                    event_id,
                ],
            )
    return len(current)


# --------------------------------------------------------------------------- reading the result


@dataclass
class Report:
    rows: int = 0
    written: int = 0  # rows that carry their expected non-NULL result
    unwritten: int = 0  # rows still (NULL, NULL) that have a mapping
    wrong: list[str] = field(default_factory=list)  # rows with a value other than the expected one
    wrong_count: int = 0


def compare_atomic(
    got: list[tuple[Any, ...]],
    want: Mapping[tuple[str, str], tuple[int | None, str]],
    ctx_of: Callable[[tuple[Any, ...]], Mapping[str, Any]],
) -> Report:
    """`got` rows are `(id, skills, ..., skills_std_id, skills_std_status)`. A row with no value,
    or whose (value, context) is not in the oracle, must show (NULL, NULL)."""
    rep = Report()
    for row in got:
        raw, got_id, got_status = row[1], row[-2], row[-1]
        expected = (
            (None, None) if raw is None else want.get((raw, canon(ctx_of(row))), (None, None))
        )
        rep.rows += 1
        if (got_id, got_status) == expected:
            rep.written += expected != (None, None)
        elif (got_id, got_status) == (None, None):
            rep.unwritten += 1
        else:
            rep.wrong_count += 1
            if len(rep.wrong) < 5:
                rep.wrong.append(
                    f"id {row[0]} value {raw!r} ctx {dict(ctx_of(row))}: "
                    f"got {(got_id, got_status)}, want {expected}"
                )
    return rep


def assert_all_written(rep: Report, want: Mapping[Any, Any], rows: int) -> None:
    """Every row of the table has the result of the oracle, and most rows have a mapping (so the
    check cannot pass on a table the apply never touched)."""
    assert want, "the oracle is empty: nothing was planted"
    assert rep.rows == rows, f"{rep.rows} rows read, {rows} expected"
    assert rep.wrong_count == 0, f"{rep.wrong_count} rows are wrong, first: {rep.wrong}"
    assert rep.unwritten == 0, f"{rep.unwritten} rows that have a mapping show (NULL, NULL)"
    assert rep.written > rows // 2, f"only {rep.written} of {rows} rows show a result"


def read_atomic(w: ChWorld, extra: str = "country", table: str = "t") -> list[tuple[Any, ...]]:
    """`id, skills, <extra>, skills_std_id, skills_std_status` of every row, by name."""
    columns = ", ".join(["id", "skills", *([extra] if extra else []), ID_COL, STATUS_COL])
    return w.rows(w.sql("SELECT", columns, "FROM", w.table(table), "ORDER BY id"))


def map_content(w: ChWorld, ctx_cols: tuple[str, ...] = ()) -> list[tuple[Any, ...]]:
    """The rows of `std.map_<binding>`, sorted: (raw_value, <context keys>, entity_id, status)."""
    cols = ", ".join(["raw_value", *ctx_cols, "entity_id", "status"])
    return w.rows(w.sql("SELECT", cols, f"FROM std.map_{w.binding_id} ORDER BY", cols))


def dictionary_state(w: ChWorld, name: str = "") -> tuple[str, int, str]:
    """(status, element_count, last_exception) of `std.dict_<binding>` in `system.dictionaries`."""
    rows = w.rows(
        "SELECT status, element_count, last_exception FROM system.dictionaries "
        "WHERE database = 'std' AND name = {n:String}",
        {"n": name or f"dict_{w.binding_id}"},
    )
    assert len(rows) == 1, f"system.dictionaries has {len(rows)} rows for {name or 'dict'}"
    status, count, exception = rows[0]
    return status, int(count), exception


def assert_dictionary_loaded(w: ChWorld, elements: int) -> None:
    status, count, exception = dictionary_state(w)
    assert (status, exception) == ("LOADED", ""), f"dictionary {status!r}: {exception[:300]}"
    assert count == elements, f"element_count {count}, the map has {elements} rows"


def parts(w: ChWorld, table: str = "t") -> list[tuple[str, int, int]]:
    """(name, rows, bytes_on_disk) of the active parts of the source table, sorted."""
    return [
        (r[0], int(r[1]), int(r[2]))
        for r in w.rows(
            "SELECT name, rows, bytes_on_disk FROM system.parts "
            "WHERE database = {d:String} AND table = {t:String} AND active ORDER BY name",
            {"d": w.db.database, "t": table},
        )
    ]


def exception_names(text: str) -> list[str]:
    """The ClickHouse error names (`ACCESS_DENIED`, ...) in the text of an exception."""
    return re.findall(r"\(([A-Z][A-Z_]{3,})\)", text)
