"""P0-S03 contract tests T04-T06: identifier quoting (10-phase-0.md P0-S03, 02 §6.1, RT-SQLI-01).

T04 drives `standard.db.ident` against the real source fixtures `src_pg` (PostgreSQL 16.15) and
`src_ch` (ClickHouse 26.8.2.7) and checks every name with the test's own catalog query. T05 and T06
check the rules of the plan text; expected values are computed by the test from its input (L2).

Names are drawn from the run seed (STD_TEST_SEED, printed in the pytest header) through the `rng`
fixture, so a failure is reproduced with the same seed (03 §1.3, L6).

`standard.*` is imported inside the test bodies (03 §2), so collection works before the code exists.
"""

from __future__ import annotations

import random
import string

import clickhouse_connect
import psycopg
import pytest
from clickhouse_connect.driver.exceptions import DatabaseError as ChDatabaseError
from psycopg import sql
from support import gen
from support.containers import ChServer, PgServer
from support.evidence import save_sql

N_NAMES = 500  # T04: "for 500 hostile_identifier() values"
PG_SCHEMA = "public"
PG_MAX_BYTES = 63  # T04, #176: pg_ident raises IdentifierError for a part over 63 UTF-8 bytes
# T04, #177: ClickHouse's table-name limit for the fixture database `src`, in characters of the
# file-name-escaped name.
CH_TABLE_NAME_LIMIT = 210


def _names(r: random.Random) -> list[str]:
    return [gen.hostile_identifier(r) for _ in range(N_NAMES)]


def _ascii(r: random.Random, n: int) -> str:
    return "".join(r.choice(string.ascii_lowercase) for _ in range(n))


def _bytes(name: str) -> int:
    return len(name.encode("utf-8"))


# --------------------------------------------------------------------------- T04


PG_COLUMNS = (
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position"
)


def test_P0_S03_T04_hostile_identifiers_round_trip_postgres(
    src_pg: PgServer, rng: random.Random
) -> None:
    from standard.db.ident import IdentifierError, pg_ident

    names = _names(rng)
    checked = rejected = 0
    with psycopg.connect(src_pg.admin_url("src"), autocommit=True) as conn:
        for i, name in enumerate(names):
            where = f"name {i} {name!r} (STD_TEST_SEED={gen.SEED})"
            if _bytes(name) > PG_MAX_BYTES:
                # #176: PostgreSQL would cut the name with only a NOTICE, so pg_ident refuses it.
                for parts in ((PG_SCHEMA, name), (name,)):
                    with pytest.raises(IdentifierError):
                        pg_ident(*parts)
                rejected += 1
                continue
            table = pg_ident(PG_SCHEMA, name)
            column = pg_ident(name)
            value = gen.rand_name(rng)
            conn.execute(sql.SQL("CREATE TABLE {} ({} text)").format(table, column))
            conn.execute(sql.SQL("INSERT INTO {} ({}) VALUES (%s)").format(table, column), [value])
            rows = conn.execute(sql.SQL("SELECT {} FROM {}").format(column, table)).fetchall()
            assert rows == [(value,)], f"{where}: read back {len(rows)} rows, not the inserted row"
            got = [r[0] for r in conn.execute(PG_COLUMNS, [PG_SCHEMA, name]).fetchall()]
            assert got == [name], f"{where}: information_schema.columns has {got!r}"
            conn.execute(sql.SQL("DROP TABLE {}").format(table))
            left = conn.execute(PG_COLUMNS, [PG_SCHEMA, name]).fetchall()
            assert left == [], f"{where}: table still present after DROP"
            checked += 1
    assert checked + rejected == N_NAMES
    save_sql("p0_s03_t04_postgres_columns", PG_COLUMNS, [(N_NAMES, checked, rejected)])


def _ch(*parts: str) -> str:
    """ClickHouse statement text from keywords and names quoted by `ch_ident` (the code under test;
    values are bound as `{name:Type}` parameters)."""
    return " ".join(parts)


CH_COLUMNS = (
    "SELECT name FROM system.columns "
    "WHERE database = {db:String} AND table = {t:String} ORDER BY position"
)


_CH_WORD = frozenset(string.ascii_letters + string.digits + "_")


def _ch_escaped_len(name: str) -> int:
    """Length of ClickHouse's file-name-escaped form of `name` (escapeForFileName: an ASCII letter,
    digit or `_` stays one character; every other UTF-8 byte becomes `%XX`, three characters)."""
    return sum(1 if chr(b) in _CH_WORD else 3 for b in name.encode("utf-8"))


CH_LIMIT_ERROR = rf"(?is)table name.*\b{CH_TABLE_NAME_LIMIT}\b"


def test_P0_S03_T04_hostile_identifiers_round_trip_clickhouse(
    src_ch: ChServer, rng: random.Random
) -> None:
    from standard.db.ident import ch_ident

    names = _names(rng)
    checked = over_limit = 0
    client = clickhouse_connect.get_client(
        host=src_ch.host,
        port=src_ch.port,
        username=src_ch.user,
        password=src_ch.password,
        database=src_ch.database,
    )
    try:
        for i, name in enumerate(names):
            where = f"name {i} {name!r} (STD_TEST_SEED={gen.SEED})"
            column = ch_ident(name)
            create = "String) ENGINE = MergeTree ORDER BY tuple()"
            table_name = name
            if _ch_escaped_len(name) > CH_TABLE_NAME_LIMIT:
                # #177: the hostile name does not fit as a table name; ClickHouse must refuse it
                # with an error naming the limit, and the column is checked in a plain table.
                hostile = ch_ident(src_ch.database) + "." + ch_ident(name)
                with pytest.raises(ChDatabaseError, match=CH_LIMIT_ERROR):
                    client.command(_ch("CREATE TABLE", hostile, "(", column, create))
                params = {"db": src_ch.database, "t": name}
                left = client.query(CH_COLUMNS, parameters=params).result_rows
                assert left == [], f"{where}: a table over the name limit was created"
                table_name = f"p0_s03_t04_{i}"
                over_limit += 1
            table = ch_ident(src_ch.database) + "." + ch_ident(table_name)
            value = gen.rand_name(rng)
            client.command(_ch("CREATE TABLE", table, "(", column, create))
            client.command(
                _ch("INSERT INTO", table, "(", column, ") SELECT {v:String}"),
                parameters={"v": value},
            )
            rows = client.query(_ch("SELECT", column, "FROM", table)).result_rows
            assert [tuple(r) for r in rows] == [(value,)], f"{where}: read back {len(rows)} rows"
            params = {"db": src_ch.database, "t": table_name}
            got = [r[0] for r in client.query(CH_COLUMNS, parameters=params).result_rows]
            assert got == [name], f"{where}: system.columns has {got!r}"
            client.command(_ch("DROP TABLE", table, "SYNC"))
            left = client.query(CH_COLUMNS, parameters=params).result_rows
            assert left == [], f"{where}: table still present after DROP"
            checked += 1
    finally:
        client.close()
    assert checked == N_NAMES
    save_sql("p0_s03_t04_clickhouse_columns", CH_COLUMNS, [(N_NAMES, checked, over_limit)])


# --------------------------------------------------------------------------- T05

TOO_LONG = "column name too long for PostgreSQL (63-byte limit): ask the owner how to name it"


def test_P0_S03_T05_std_column_names_over_63_bytes_raises(rng: random.Random) -> None:
    from standard.db.ident import IdentifierError, std_column_names

    # The table's case: a 60-byte column name, once in ASCII and once in 2-byte characters (so
    # bytes, not characters, are counted).
    for col in (_ascii(rng, 60), "\u00e9" * 30):
        assert _bytes(col) == 60
        with pytest.raises(IdentifierError, match="63") as exc:
            std_column_names(col)
        assert TOO_LONG in str(exc.value)

    # The rule of the plan text: names are f"{col}_std_id" and f"{col}_std_status"; the longer one
    # adds 11 bytes, so a 52-byte column is the longest that stays within 63 bytes.
    for col in (_ascii(rng, rng.randint(1, 20)), _ascii(rng, 52), "\u00e9" * 26):
        assert std_column_names(col) == (f"{col}_std_id", f"{col}_std_status")
    for col in (_ascii(rng, 53), "\u00e9" * 26 + "a"):
        assert _bytes(col) == 53
        with pytest.raises(IdentifierError, match="63"):
            std_column_names(col)


# --------------------------------------------------------------------------- T06


def test_P0_S03_T06_ch_ident_quotes_and_rejects(rng: random.Random) -> None:
    from standard.db.ident import IdentifierError, ch_ident

    assert ch_ident("a`b") == "`a``b`"
    # #178: backslashes are doubled too. The text x\y gives `x\\y`; t\ gives `t\\`.
    assert ch_ident("x\\y") == "`x\\\\y`"
    assert ch_ident("t\\") == "`t\\\\`"

    # Every backslash and every backtick doubled, the whole name in backticks (the test's own
    # expected value).
    parts = [_ascii(rng, rng.randint(1, 5)) for _ in range(rng.randint(2, 5))]
    name = "".join(p + rng.choice(("`", "\\")) for p in parts)
    expected = "`" + "".join("``" if c == "`" else "\\\\" if c == "\\" else c for c in name) + "`"
    assert ch_ident(name) == expected

    # 255 UTF-8 bytes is the limit, so 255 bytes is accepted.
    for ok in (_ascii(rng, 255), "\u4e2d" * 85):
        assert _bytes(ok) == 255
        assert ch_ident(ok) == "`" + ok + "`"

    # Empty input, a NUL byte, and more than 255 UTF-8 bytes raise.
    too_long = (_ascii(rng, 256), "\u00e9" * 128, "\u4e2d" * 85 + "a")
    assert [_bytes(bad) for bad in too_long] == [256, 256, 256]
    for bad in ("", "a\x00", *too_long):
        with pytest.raises(IdentifierError):
            ch_ident(bad)
