"""P0-S16 contract tests T01, T02, T06, T07: discovery and profile values (10-phase-0.md P0-S16).

T01 and T02 compare every count in `work.profile_column` with the test's own SQL on generated
fixture tables in PostgreSQL and ClickHouse. T06 (M) checks `json_array_share` and the delimiter
shares against the plan's definitions on Hypothesis-generated value lists. T07 profiles a column
twice, with the rows rewritten in another order between the runs, and compares `languages`.

Values and hostile names are drawn from the run seed (`STD_TEST_SEED`, printed in the pytest
header) through the `rng` fixture (03 §1.3, L6); Hypothesis prints its own blob (03 §7).
`standard.*` is never imported (03 §2): every test drives the `std` CLI.
"""

from __future__ import annotations

import json
import random
import uuid
from pathlib import Path
from typing import Any

import psycopg
from hypothesis import given, settings
from hypothesis import strategies as st
from p0_s16_profile import (
    CH_COUNTS,
    CH_NAME,
    DELIMITERS,
    PG_COUNTS,
    PG_NAME,
    ChCol,
    Key,
    PgCol,
    ch_client,
    ch_create,
    ch_database,
    ch_expected,
    ch_main_columns,
    ch_simple_columns,
    chq,
    count_problems,
    done_run,
    env_for,
    out,
    pg_create,
    pg_database,
    pg_expected,
    pg_main_columns,
    pg_simple_columns,
    pick,
    profile,
    profile_ok,
    source_dbs,
)
from support import gen
from support.containers import ChServer, PgServer, WorkDb
from support.evidence import save_json, save_sql

HOSTILE_KINDS = [
    "quote",
    "single",
    "backtick",
    "space",
    "semicolon",
    "comment",
    "unicode",
    "len63",
    "fixed",
]
PG_MAX_BYTES = 63  # PostgreSQL cuts longer names (P0-S03, #176), so no PG table can carry one
CH_TABLE_NAME_LIMIT = 210  # ClickHouse table names, file-name-escaped (P0-S03 T04, #177)


def _evidence_rows(expected: dict[Key, dict[str, int]]) -> list[list[int]]:
    """Counts only, numbered by column (B6: no names or values in evidence)."""
    return [[i, *want.values()] for i, (_, want) in enumerate(sorted(expected.items()))]


# --------------------------------------------------------------------------- T01


def test_P0_S16_T01_every_count_equals_own_sql_postgres(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, rng: random.Random, tmp_path: Path
) -> None:
    with pg_database(src_pg) as db:
        main, generated = pg_main_columns(rng)
        other_schema = f"other_{uuid.uuid4().hex[:6]}"
        tables = {
            ("public", "t_main"): main,
            (other_schema, "t_other"): pg_simple_columns(rng, rng.randint(50, 150)),
        }
        for (schema, table), cols in tables.items():
            pg_create(db, schema, table, cols, create_schema=schema != "public")
        expected = pg_expected(db, tables)
        # The oracle itself: the SQL counts of the generated column are the generator's numbers.
        assert expected[("public", "t_main", "val")] == generated, (
            f"the test's SQL counts {expected[('public', 't_main', 'val')]} differ from the "
            f"generated {generated} (STD_TEST_SEED={gen.SEED})"
        )

        profile_ok(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        _, got = done_run(work_db, PG_NAME)
        problems = count_problems(got, expected)
        assert not problems, "\n".join(problems)
        assert (PG_NAME, "postgres") in source_dbs(work_db), (
            f"work.source_db has {source_dbs(work_db)}, not ({PG_NAME!r}, 'postgres')"
        )
        save_sql("t01_postgres_counts", PG_COUNTS, _evidence_rows(expected))


def test_P0_S16_T01_every_count_equals_own_sql_clickhouse(
    refdb: PgServer, work_db: WorkDb, src_ch: ChServer, rng: random.Random, tmp_path: Path
) -> None:
    with ch_database(src_ch) as db:
        main, generated = ch_main_columns(rng)
        tables = {"t_main": main, "t_other": ch_simple_columns(rng, rng.randint(50, 150))}
        client = ch_client(db)
        try:
            for table, cols in tables.items():
                ch_create(client, db.database, table, cols)
            expected = ch_expected(client, db.database, tables)
        finally:
            client.close()
        assert expected[(db.database, "t_main", "val")] == generated, (
            f"the test's SQL counts {expected[(db.database, 't_main', 'val')]} differ from the "
            f"generated {generated} (STD_TEST_SEED={gen.SEED})"
        )

        profile_ok(env_for(tmp_path / "env", refdb, work_db, ch=db), CH_NAME)
        _, got = done_run(work_db, CH_NAME)
        problems = count_problems(got, expected)
        assert not problems, "\n".join(problems)
        assert (CH_NAME, "clickhouse") in source_dbs(work_db), (
            f"work.source_db has {source_dbs(work_db)}, not ({CH_NAME!r}, 'clickhouse')"
        )
        save_sql("t01_clickhouse_counts", CH_COUNTS, _evidence_rows(expected))


# --------------------------------------------------------------------------- T02


def _hostile(r: random.Random, kind: str, used: set[str], fits: Any) -> str:
    """A hostile_identifier of `kind` not used before, for which `fits(name)` holds."""
    for _ in range(1000):
        name = gen.hostile_identifier(r, kind)
        if name not in used and fits(name):
            used.add(name)
            return name
    raise AssertionError(f"no new {kind!r} identifier in 1000 draws (STD_TEST_SEED={gen.SEED})")


def _pg_fits(name: str) -> bool:
    return len(name.encode("utf-8")) <= PG_MAX_BYTES


def _ch_escaped_len(name: str) -> int:
    """ClickHouse's file-name-escaped length (as in P0-S03 T04)."""
    word = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
    return sum(1 if chr(b) in word else 3 for b in name.encode("utf-8"))


def test_P0_S16_T02_hostile_names_profiled_verbatim_postgres(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, rng: random.Random, tmp_path: Path
) -> None:
    used: set[str] = set()
    tables: dict[tuple[str, str], list[PgCol]] = {}
    for kind in HOSTILE_KINDS:
        schema = _hostile(rng, kind, used, _pg_fits)
        table = _hostile(rng, kind, used, _pg_fits)
        n = rng.randint(5, 30)
        pool = [gen.rand_name(rng) for _ in range(n)]
        tables[(schema, table)] = [
            PgCol(_hostile(rng, kind, used, _pg_fits), "text", pick(rng, pool, n, nulls=0.2), True),
            PgCol(
                _hostile(rng, rng.choice(HOSTILE_KINDS), used, _pg_fits),
                "varchar(200)",
                pick(rng, pool, n, blanks=0.2),
                True,
            ),
        ]
    with pg_database(src_pg) as db:
        for (schema, table), cols in tables.items():
            pg_create(db, schema, table, cols, create_schema=True)
        expected = pg_expected(db, tables)

        profile_ok(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        _, got = done_run(work_db, PG_NAME)
        # Verbatim: the keys (schema_name, table_name, column_name) are compared as exact text.
        problems = count_problems(got, expected)
        assert not problems, f"(STD_TEST_SEED={gen.SEED})\n" + "\n".join(problems)
        save_sql("t02_postgres_hostile", PG_COUNTS, _evidence_rows(expected))


def test_P0_S16_T02_hostile_names_profiled_verbatim_clickhouse(
    refdb: PgServer, work_db: WorkDb, src_ch: ChServer, rng: random.Random, tmp_path: Path
) -> None:
    def table_fits(name: str) -> bool:
        return _ch_escaped_len(name) <= CH_TABLE_NAME_LIMIT

    used: set[str] = set()
    tables: dict[str, list[ChCol]] = {}
    for kind in HOSTILE_KINDS:
        table = _hostile(rng, kind, used, table_fits)
        n = rng.randint(5, 30)
        pool = [gen.rand_name(rng) for _ in range(n)]
        tables[table] = [
            ChCol(
                _hostile(rng, kind, used, bool),
                "Nullable(String)",
                pick(rng, pool, n, nulls=0.2),
                True,
            ),
            ChCol(
                _hostile(rng, rng.choice(HOSTILE_KINDS), used, bool),
                "String",
                pick(rng, pool, n, blanks=0.2),
                True,
            ),
        ]
    with ch_database(src_ch) as db:
        client = ch_client(db)
        try:
            for table, cols in tables.items():
                ch_create(client, db.database, table, cols)
            expected = ch_expected(client, db.database, tables)
        finally:
            client.close()

        profile_ok(env_for(tmp_path / "env", refdb, work_db, ch=db), CH_NAME)
        _, got = done_run(work_db, CH_NAME)
        problems = count_problems(got, expected)
        assert not problems, f"(STD_TEST_SEED={gen.SEED})\n" + "\n".join(problems)
        save_sql("t02_clickhouse_hostile", CH_COUNTS, _evidence_rows(expected))


# --------------------------------------------------------------------------- T06

# Text without NUL (PostgreSQL text cannot hold it) and without lone surrogates (not UTF-8).
_TEXT = st.text(
    alphabet=st.characters(exclude_categories=("Cs",), exclude_characters="\x00"), max_size=20
)
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | _TEXT,
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(_TEXT, inner, max_size=3),
    max_leaves=6,
)
_PAD = st.sampled_from(["", " ", "\t", "\n", " ", "  "])
_VALUE = st.one_of(
    _TEXT,
    st.lists(_JSON, max_size=4).map(json.dumps),  # JSON arrays
    st.lists(_JSON, max_size=3).map(lambda v: json.dumps(v, ensure_ascii=False)),
    st.tuples(_PAD, st.lists(_JSON, max_size=3).map(json.dumps), _PAD).map("".join),  # padded
    _JSON.map(json.dumps),  # JSON that is mostly not an array
    _TEXT.map(lambda t: f"[{t}]"),  # bracketed text, mostly not JSON
    st.lists(_TEXT, min_size=2, max_size=4).flatmap(
        lambda parts: st.sampled_from(DELIMITERS).map(lambda d: d.join(parts))
    ),
)
VALUE_LISTS = st.lists(st.none() | _VALUE, min_size=1, max_size=40).filter(
    lambda vs: any(v is not None for v in vs)
)

SHARE_TOLERANCE = 1e-9  # the plan gives no rounding (progress.md question 6)


def is_json_array(value: str) -> bool:
    """The plan's rule: the stripped form starts with `[`, ends with `]`, and json.loads gives a
    list."""
    s = value.strip()
    if not (s.startswith("[") and s.endswith("]")):
        return False
    try:
        return isinstance(json.loads(s), list)
    except (ValueError, RecursionError):
        return False


def expected_shares(values: list[str | None]) -> tuple[float, dict[str, float]]:
    """Shares over the distinct non-NULL values (the profile_column comment; progress.md
    question 5)."""
    distinct = {v for v in values if v is not None}
    n = len(distinct)
    json_share = sum(is_json_array(v) for v in distinct) / n
    return json_share, {d: sum(d in v for v in distinct) / n for d in DELIMITERS}


T06_TABLE = "t06"
T06_COLUMN = "v"


def test_P0_S16_T06_json_array_and_delimiter_shares(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, tmp_path: Path
) -> None:
    # The Hypothesis test is an inner function of the fixtures, so a falsifying example prints
    # only the value list, never the server handles (they hold passwords, 02 §3.2).
    with pg_database(src_pg) as db:
        env = env_for(tmp_path / "env", refdb, work_db, pg=db)

        # DB-backed examples: one full std profile run per draw; deep's 5000 draws add no
        # mutant-kill coverage beyond ci's 200 (RT-ALL-02 note, lead decision 2026-12-07;
        # see evidence/P0-S04/progress.md)
        @settings(max_examples=200, deadline=None)
        @given(values=VALUE_LISTS)
        def check(values: list[str | None]) -> None:
            with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
                conn.execute("DROP TABLE IF EXISTS public.t06")
            pg_create(db, "public", T06_TABLE, [PgCol(T06_COLUMN, "text", values, True)])
            r = profile(env, PG_NAME)
            assert r.returncode == 0, (
                f"`std profile run --db {PG_NAME}` exited {r.returncode}:\n{out(r)}"
            )
            _, got = done_run(work_db, PG_NAME)
            row = got.get(("public", T06_TABLE, T06_COLUMN))
            assert row is not None, f"no profile_column row for public.{T06_TABLE}.{T06_COLUMN}"
            json_share, delimiter_shares = expected_shares(values)
            assert abs(float(row["json_array_share"]) - json_share) <= SHARE_TOLERANCE, (
                f"json_array_share {row['json_array_share']}, expected {json_share}"
            )
            got_delims = row["delimiter_candidates"]
            assert isinstance(got_delims, dict) and set(got_delims) == set(DELIMITERS), (
                f"delimiter_candidates {got_delims!r} must have exactly the keys {DELIMITERS}"
            )
            for d, share in delimiter_shares.items():
                assert abs(float(got_delims[d]) - share) <= SHARE_TOLERANCE, (
                    f"delimiter_candidates[{d!r}] {got_delims[d]}, expected {share}"
                )

        check()


# --------------------------------------------------------------------------- T07

T07_DISTINCT = 6000  # three times the 2,000-value sample, so a random sample would differ
SAMPLE_SIZE = 2000  # 10-phase-0.md P0-S16 step 3, languages


def _t07_values(r: random.Random) -> list[str | None]:
    values: list[str | None] = [f"{gen.rand_name(r)} {i}" for i in range(T07_DISTINCT)]
    values += pick(r, ["x"], 50, blanks=1.0) + [None] * 50
    r.shuffle(values)
    return values


def _languages(got: dict[Key, dict[str, Any]]) -> dict[Key, Any]:
    return {k: row["languages"] for k, row in got.items()}


def _check_languages(langs: dict[Key, Any]) -> None:
    """The shape of the column comment: lingua ISO 639-1 code -> count over the sample."""
    for key, value in langs.items():
        assert isinstance(value, dict) and value, f"{key}: languages {value!r} is empty"
        for code, count in value.items():
            assert len(code) == 2 and code.isascii() and code.islower(), (
                f"{key}: languages key {code!r} is not an ISO 639-1 code"
            )
            assert isinstance(count, int) and count > 0, f"{key}: count {count!r} for {code}"
        assert sum(value.values()) <= SAMPLE_SIZE, (
            f"{key}: languages counts sum to {sum(value.values())}, over the {SAMPLE_SIZE} sample"
        )


def test_P0_S16_T07_language_sample_deterministic_postgres(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, rng: random.Random, tmp_path: Path
) -> None:
    values = _t07_values(rng)
    with pg_database(src_pg) as db:
        pg_create(db, "public", "t07", [PgCol("v", "text", values, True)])
        env = env_for(tmp_path / "env", refdb, work_db, pg=db)
        profile_ok(env, PG_NAME)
        run1, got1 = done_run(work_db, PG_NAME)
        # The same values in another physical order: the sample rule (md5 order) must not care.
        rng.shuffle(values)
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("TRUNCATE public.t07")
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO public.t07 (v) VALUES (%s)", [(v,) for v in values])
        profile_ok(env, PG_NAME)
        run2, got2 = done_run(work_db, PG_NAME)
    assert run2["run_id"] != run1["run_id"], "the second profile run made no new profile_run row"
    langs1, langs2 = _languages(got1), _languages(got2)
    assert set(langs1) == {("public", "t07", "v")}, f"profiled columns {sorted(langs1)}"
    _check_languages(langs1)
    assert langs1 == langs2, f"languages differ between two runs:\n{langs1}\n{langs2}"
    save_json("t07_postgres_languages", {"runs": [run1["run_id"], run2["run_id"]], "equal": True})


def test_P0_S16_T07_language_sample_deterministic_clickhouse(
    refdb: PgServer, work_db: WorkDb, src_ch: ChServer, rng: random.Random, tmp_path: Path
) -> None:
    values = _t07_values(rng)
    with ch_database(src_ch) as db:
        client = ch_client(db)
        try:
            ch_create(client, db.database, "t07", [ChCol("v", "Nullable(String)", values, True)])
            env = env_for(tmp_path / "env", refdb, work_db, ch=db)
            profile_ok(env, CH_NAME)
            run1, got1 = done_run(work_db, CH_NAME)
            rng.shuffle(values)
            client.command(f"TRUNCATE TABLE {chq(db.database)}.{chq('t07')}")
            client.insert("t07", [[v] for v in values], column_names=["v"], database=db.database)
            profile_ok(env, CH_NAME)
            run2, got2 = done_run(work_db, CH_NAME)
        finally:
            client.close()
    assert run2["run_id"] != run1["run_id"], "the second profile run made no new profile_run row"
    langs1, langs2 = _languages(got1), _languages(got2)
    assert set(langs1) == {(db.database, "t07", "v")}, f"profiled columns {sorted(langs1)}"
    _check_languages(langs1)
    assert langs1 == langs2, f"languages differ between two runs:\n{langs1}\n{langs2}"
    save_json("t07_clickhouse_languages", {"runs": [run1["run_id"], run2["run_id"]], "equal": True})
