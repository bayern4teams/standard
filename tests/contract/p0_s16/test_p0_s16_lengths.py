"""P0-S16 contract test T08: length percentiles, the length histogram and `suspect_invalid_share`
on generated inputs (10-phase-0.md P0-S16 step 3, #236).

The plan's readings, as the tests take them (lead defaults of 2026-11-08 03:26, HANDOFF.md):

- Lengths are measured in characters (code points), over the distinct non-NULL values; a blank
  value is a distinct non-NULL value and counts, NULL rows do not. A value that occurs in many rows
  counts once, like every share of step 3.
- `length_p50` / `length_p95` are nearest-rank percentiles of the exact length histogram over
  lengths 0..10,000 (rank = ceil(p * N), the value at that rank of the sorted lengths). A rank
  that falls in the bucket of lengths over 10,000 reports the longest length of the column. A
  length of exactly 10,000 is inside the exact histogram and is reported as itself. `length_max`
  is the longest length.
- The histogram itself is not stored (`work.profile_column` has only p50, p95 and max), so it is
  checked through the percentiles of columns built around its edge: the exact 10,000 bucket, the
  over-10,000 bucket, the empty string (length 0), and duplicate lengths over distinct values.
- `suspect_invalid_share` is the share of distinct non-NULL values longer than 120 characters or
  with more than 12 tokens, and only on a column whose column name or table name matches an entity
  type of the name table of P1-S03 (20-phase-1.md); any other column has 0.

Expected values are the test's own calculation from the generated values (L2).
`standard.*` is never imported (03 §2).
"""

from __future__ import annotations

import random
import string
from pathlib import Path
from typing import Any

from p0_s16_profile import (
    CH_NAME,
    PG_NAME,
    ChCol,
    PgCol,
    ch_client,
    ch_create,
    ch_database,
    done_run,
    env_for,
    pg_create,
    pg_database,
    profile_ok,
)
from support import gen
from support.containers import ChServer, PgServer, WorkDb

MAX_EXACT = 10_000  # the histogram is exact for lengths 0..10,000 (step 3)
SHARE_TOLERANCE = 1e-9
# Non-blank characters of 1, 2 and 3 UTF-8 bytes and one of 4 bytes (1 character, 2 in UTF-16).
ALPHABET = string.ascii_lowercase + "éüßж日本😀"


# --------------------------------------------------------------------------- the test's own maths


def nearest_rank(sorted_lengths: list[int], p: int) -> int:
    """The nearest-rank percentile (p in percent, integer arithmetic): the value at rank
    ceil(p * N / 100) of the sorted list."""
    n = len(sorted_lengths)
    return sorted_lengths[-(-p * n // 100) - 1]


def expected_lengths(distinct: list[str]) -> dict[str, int]:
    """p50, p95 and max of the distinct values' character lengths; a percentile that falls over
    10,000 is the longest length."""
    lengths = sorted(len(v) for v in distinct)
    longest = lengths[-1]

    def pct(p: int) -> int:
        v = nearest_rank(lengths, p)
        return v if v <= MAX_EXACT else longest

    return {"length_p50": pct(50), "length_p95": pct(95), "length_max": longest}


def suspect(value: str) -> bool:
    """Step 3: longer than 120 characters or more than 12 tokens (the generated values hold only
    letters and single spaces, so a token is a blank-separated word)."""
    return len(value) > 120 or len(value.split()) > 12


# --------------------------------------------------------------------------- generated values


def text_of(r: random.Random, length: int, used: set[str]) -> str:
    """A fresh, non-blank string of exactly `length` characters (not in `used`)."""
    while True:
        s = "".join(r.choice(ALPHABET) for _ in range(length))
        if s not in used:
            used.add(s)
            return s


def rows_of(
    distinct: list[str], weight: dict[str, int], r: random.Random, nulls: int
) -> list[str | None]:
    """Every distinct value repeated `weight[v]` times, plus NULL rows, shuffled."""
    rows: list[str | None] = [v for v in distinct for _ in range(weight[v])]
    rows += [None] * nulls
    r.shuffle(rows)
    return rows


def pad(rows: list[str | None], n: int, r: random.Random) -> list[str | None]:
    """The column's rows plus NULL rows up to n (all columns of a table need the same count)."""
    out: list[str | None] = rows + [None] * (n - len(rows))
    r.shuffle(out)
    return out


def length_columns(
    r: random.Random,
) -> tuple[dict[str, list[str]], dict[str, list[str | None]]]:
    """Three columns, as {name: distinct values} and {name: rows}.

    `a`: lengths 1..m, two distinct values each, plus the empty string; the shorter half occurs in
    4 rows each (row-weighted percentiles would differ from the distinct ones); NULL rows.
    `over`: N = 100 distinct values, 90 ordinary lengths, 4 of exactly 10,000 and 6 over 10,000:
    ranks 95..100 are over 10,000, so p95 is the longest length.
    `edge`: N = 100, 90 ordinary lengths, 6 of exactly 10,000 and 4 over 10,000: rank 95 is a
    value of length exactly 10,000, so p95 is 10,000 and not the longest length.
    """
    used: set[str] = set()
    m = r.randint(30, 70)
    a = [""] + [text_of(r, length, used) for length in range(1, m + 1) for _ in range(2)]
    a_weight = {v: (4 if len(v) <= m // 2 else 1) for v in a}

    def long_column(at_edge: int, over: int) -> list[str]:
        ordinary = r.sample(range(1, 3000), 45)
        lengths = [ln for ln in ordinary for _ in range(2)]
        lengths += [MAX_EXACT] * at_edge
        lengths += r.sample(range(MAX_EXACT + 1, 30_000), over)
        return [text_of(r, ln, used) for ln in lengths]

    over = long_column(4, 6)
    edge = long_column(6, 4)
    distinct = {"a": a, "over": over, "edge": edge}
    rows = {
        "a": rows_of(a, a_weight, r, nulls=r.randint(5, 40)),
        "over": rows_of(over, dict.fromkeys(over, 1), r, nulls=r.randint(1, 5)),
        "edge": rows_of(edge, dict.fromkeys(edge, 1), r, nulls=r.randint(1, 5)),
    }
    return distinct, rows


def check_lengths(
    got: dict[tuple[str, str, str], dict[str, Any]],
    schema: str,
    table: str,
    distinct: dict[str, list[str]],
    rows: dict[str, list[str | None]],
) -> int:
    """Asserts every column's profile; returns how many columns it checked."""
    # The generator's own design, so a bad generator is not read as a bad profile.
    assert expected_lengths(distinct["over"])["length_p95"] == max(map(len, distinct["over"]))
    assert expected_lengths(distinct["edge"])["length_p95"] == MAX_EXACT
    assert max(map(len, distinct["edge"])) > MAX_EXACT
    weighted = sorted(len(v) for v in rows["a"] if v is not None)
    assert nearest_rank(weighted, 50) != expected_lengths(distinct["a"])["length_p50"], (
        "the generated `a` column must separate row-weighted from distinct-value percentiles"
    )

    problems: list[str] = []
    for column, values in distinct.items():
        row = got.get((schema, table, column))
        if row is None:
            problems.append(f"{column}: no profile_column row")
            continue
        for field, want in expected_lengths(values).items():
            if row[field] != want:
                problems.append(f"{column}: {field} {row[field]!r}, expected {want}")
    assert not problems, "\n".join(problems) + f"\n(STD_TEST_SEED={gen.SEED})"
    return len(distinct)


def test_P0_S16_T08_length_percentiles_and_histogram_postgres(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, rng: random.Random, tmp_path: Path
) -> None:
    distinct, rows = length_columns(rng)
    n = max(len(v) for v in rows.values())
    cols = [PgCol(name, "text", pad(v, n, rng), True) for name, v in rows.items()]
    with pg_database(src_pg) as db:
        pg_create(db, "public", "t_len", cols)
        profile_ok(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        _, got = done_run(work_db, PG_NAME)
    assert check_lengths(got, "public", "t_len", distinct, rows) == len(distinct)


def test_P0_S16_T08_length_percentiles_and_histogram_clickhouse(
    refdb: PgServer, work_db: WorkDb, src_ch: ChServer, rng: random.Random, tmp_path: Path
) -> None:
    distinct, rows = length_columns(rng)
    n = max(len(v) for v in rows.values())
    cols = [ChCol(name, "Nullable(String)", pad(v, n, rng), True) for name, v in rows.items()]
    with ch_database(src_ch) as db:
        client = ch_client(db)
        try:
            ch_create(client, db.database, "t_len", cols)
        finally:
            client.close()
        profile_ok(env_for(tmp_path / "env", refdb, work_db, ch=db), CH_NAME)
        _, got = done_run(work_db, CH_NAME)
        assert check_lengths(got, db.database, "t_len", distinct, rows) == len(distinct)


# --------------------------------------------------------------------------- suspect_invalid_share


def letters(r: random.Random, n: int) -> str:
    return "".join(r.choice(string.ascii_lowercase) for _ in range(n))


def words(r: random.Random, count: int, word_len: int) -> str:
    return " ".join(letters(r, word_len) for _ in range(count))


def suspect_pool(r: random.Random) -> tuple[list[str], list[str]]:
    """(ordinary values, suspect values), each distinct, around the thresholds of step 3:
    120 characters (not suspect) vs 121 (suspect), 12 tokens (not) vs 13 (suspect), a value over
    both limits, and blank values (ordinary: they are distinct non-NULL values)."""
    ordinary = [words(r, r.randint(1, 5), r.randint(3, 9)) for _ in range(r.randint(20, 60))]
    ordinary += [letters(r, 120) for _ in range(r.randint(1, 4))]  # 120 characters, 1 token
    ordinary += [words(r, 12, r.randint(1, 3)) for _ in range(r.randint(1, 4))]  # 12 tokens
    ordinary += ["", " ", "   "]
    flagged = [letters(r, 121) for _ in range(r.randint(1, 4))]  # over 120 characters
    flagged += [words(r, 13, r.randint(1, 3)) for _ in range(r.randint(1, 4))]  # 13 tokens
    flagged += [words(r, r.randint(14, 30), 8) for _ in range(r.randint(1, 4))]  # both
    ordinary, flagged = list(dict.fromkeys(ordinary)), list(dict.fromkeys(flagged))
    assert not any(map(suspect, ordinary)) and all(map(suspect, flagged))
    return ordinary, flagged


def suspect_rows(r: random.Random, ordinary: list[str], flagged: list[str]) -> list[str | None]:
    """Ordinary values in 3 rows each, flagged ones in 1 (the share of rows is far below the share
    of distinct values), plus NULL rows."""
    rows: list[str | None] = [v for v in ordinary for _ in range(3)]
    rows += flagged
    rows += [None] * r.randint(5, 30)
    r.shuffle(rows)
    return rows


# (table name, column name) -> does the name match an entity type of the P1-S03 table?
SUSPECT_COLUMNS: list[tuple[str, str, bool]] = [
    ("t_names", "job_title", True),  # column name: title, job
    ("t_other", "Company", True),  # column name, other case: company
    ("t_misc", "c_note", False),  # no name matches
    ("t_employer", "c_note", True),  # table name: employer
    ("t_plain", "c_note", False),
]


def check_suspect(
    got: dict[tuple[str, str, str], dict[str, Any]],
    schema: str,
    pools: list[tuple[list[str], list[str]]],
) -> int:
    """Asserts every column's share; returns how many columns it checked."""
    problems: list[str] = []
    for (table, column, matches), (ordinary, flagged) in zip(SUSPECT_COLUMNS, pools, strict=True):
        row = got.get((schema, table, column))
        if row is None:
            problems.append(f"{table}.{column}: no profile_column row")
            continue
        want = len(flagged) / (len(ordinary) + len(flagged)) if matches else 0.0
        have = float(row["suspect_invalid_share"])
        if abs(have - want) > SHARE_TOLERANCE:
            problems.append(
                f"{table}.{column} (name {'matches' if matches else 'matches no entity type'}): "
                f"suspect_invalid_share {have}, expected {want} "
                f"({len(flagged)} flagged of {len(ordinary) + len(flagged)} distinct values)"
            )
    assert not problems, "\n".join(problems) + f"\n(STD_TEST_SEED={gen.SEED})"
    return len(pools)


Pools = list[tuple[list[str], list[str]]]


def make_suspect_columns(r: random.Random) -> tuple[list[tuple[str, str, list[str | None]]], Pools]:
    """One column of rows per entry of SUSPECT_COLUMNS, and the (ordinary, flagged) pool of each."""
    pools = [suspect_pool(r) for _ in SUSPECT_COLUMNS]
    columns = [
        (table, column, suspect_rows(r, ordinary, flagged))
        for (table, column, _), (ordinary, flagged) in zip(SUSPECT_COLUMNS, pools, strict=True)
    ]
    return columns, pools


def test_P0_S16_T08_suspect_invalid_share_only_on_entity_named_columns_postgres(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, rng: random.Random, tmp_path: Path
) -> None:
    columns, pools = make_suspect_columns(rng)
    with pg_database(src_pg) as db:
        for table, column, rows in columns:
            pg_create(db, "public", table, [PgCol(column, "text", rows, True)])
        profile_ok(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        _, got = done_run(work_db, PG_NAME)
    assert check_suspect(got, "public", pools) == len(SUSPECT_COLUMNS)


def test_P0_S16_T08_suspect_invalid_share_only_on_entity_named_columns_clickhouse(
    refdb: PgServer, work_db: WorkDb, src_ch: ChServer, rng: random.Random, tmp_path: Path
) -> None:
    columns, pools = make_suspect_columns(rng)
    with ch_database(src_ch) as db:
        client = ch_client(db)
        try:
            for table, column, rows in columns:
                ch_create(
                    client, db.database, table, [ChCol(column, "Nullable(String)", rows, True)]
                )
        finally:
            client.close()
        profile_ok(env_for(tmp_path / "env", refdb, work_db, ch=db), CH_NAME)
        _, got = done_run(work_db, CH_NAME)
        assert check_suspect(got, db.database, pools) == len(SUSPECT_COLUMNS)
