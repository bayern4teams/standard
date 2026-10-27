"""Unit tests of standard.db.ident: error messages and pg_ident (no database needed)."""

from __future__ import annotations

import re

import pytest
from psycopg import sql

from standard.db.ident import IdentifierError, ch_ident, pg_ident, std_column_names


def test_pg_ident_wraps_parts_in_sql_identifier() -> None:
    assert pg_ident("public", "t") == sql.Identifier("public", "t")
    assert pg_ident('a"b') == sql.Identifier('a"b')


def test_pg_ident_limit_is_63_bytes_per_part() -> None:
    assert pg_ident("x" * 63) == sql.Identifier("x" * 63)
    assert pg_ident("é" * 31) == sql.Identifier("é" * 31)  # 62 bytes
    with pytest.raises(
        IdentifierError,
        match=r"over 63 bytes .*silently\): choose a shorter name or ask the owner how to name it$",
    ):
        pg_ident("ok", "x" * 64)
    with pytest.raises(IdentifierError):
        pg_ident("é" * 32)  # 64 bytes, 32 characters: bytes are counted


def test_ch_ident_errors_name_the_problem_and_the_fix() -> None:
    with pytest.raises(IdentifierError, match=r"^empty ClickHouse identifier: give .* a name$"):
        ch_ident("")
    with pytest.raises(IdentifierError, match=r"^NUL byte in ClickHouse identifier: remove it"):
        ch_ident("a\x00")
    with pytest.raises(IdentifierError, match=re.escape("over 255 bytes: choose a shorter name")):
        ch_ident("x" * 256)


def test_ch_ident_limit_is_255_bytes() -> None:
    assert ch_ident("x" * 255) == "`" + "x" * 255 + "`"


def test_std_column_names_returns_the_two_names() -> None:
    assert std_column_names("title") == ("title_std_id", "title_std_status")
    assert std_column_names("c" * 52)[1] == "c" * 52 + "_std_status"  # exactly 63 bytes


def test_pg_ident_rejects_nul_in_any_part() -> None:
    # PostgreSQL cuts a C string at the NUL, so "a\x00b" would silently name table "a".
    with pytest.raises(
        IdentifierError, match=r"^NUL byte in PostgreSQL identifier: remove it from the name$"
    ):
        pg_ident("public", "a\x00b")
    with pytest.raises(
        IdentifierError, match=r"^NUL byte in PostgreSQL identifier: remove it from the name$"
    ):
        pg_ident("\x00")
    for parts in (("a\x00b", "public"), ("public", "a\x00b", "c"), ("a\x00", "public")):
        with pytest.raises(IdentifierError, match=r"^NUL byte in PostgreSQL identifier"):
            pg_ident(*parts)
