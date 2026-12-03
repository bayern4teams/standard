"""P0-S03 extra tests T90-T93: kill the mutants of `db/ident.py` that the M tests of the step (T05,
T06) do not (owner decision 2026-11-18: "Add tests to fix them"; new tests only, no existing test
changed). The gate reads test IDs of two digits, so the group IDs are T90 (`pg_ident`), T91
(`ch_ident` messages and edges), T92 (`ch_str`) and T93 (`std_column_names` names and edges).

Expected values come from the documented rules (10-phase-0.md P0-S03, #176, #178, #37): the
limits of 63 and 255 UTF-8 bytes, a NUL byte, the doubling of backslash and quote. The texts of the
error messages are the contract of J11 (what is wrong, then how to fix it); a test compares the
whole text, so a changed or wrapped message fails. The quoting tests compute the expected string
from the input by their own rule, character by character.

`standard.*` is imported inside the test bodies (03 §2).
"""

from __future__ import annotations

import pytest
from psycopg import sql

PG_NUL = "NUL byte in PostgreSQL identifier: remove it from the name"
PG_LONG = (
    "PostgreSQL identifier over 63 bytes (PostgreSQL cuts it silently):"
    " choose a shorter name or ask the owner how to name it"
)
CH_EMPTY = "empty ClickHouse identifier: give the column or table a name"
CH_NUL = "NUL byte in ClickHouse identifier: remove it from the name"
CH_LONG = "ClickHouse identifier over 255 bytes: choose a shorter name"
CH_STR_NUL = "NUL byte in ClickHouse string: remove it from the name"
COL_LONG = "column name too long for PostgreSQL (63-byte limit): ask the owner how to name it"

TWO_BYTE = "é"  # 2 UTF-8 bytes
THREE_BYTE = "中"  # 3 UTF-8 bytes


def _quote(text: str, special: str, quote: str) -> str:
    """The test's own rule: every backslash doubled, every `special` escaped with `quote`."""
    out = []
    for c in text:
        out.append("\\\\" if c == "\\" else quote + c if c == special else c)
    return "".join(out)


def _pg(*parts: str) -> str:
    """The test's own PostgreSQL rule (SQL standard): each part in double quotes, a double quote
    inside doubled, the parts joined by a dot."""
    return ".".join('"' + p.replace('"', '""') + '"' for p in parts)


# --------------------------------------------------------------------------- T90 pg_ident


def test_P0_S03_T90_pg_ident_returns_the_identifier_of_its_parts() -> None:
    from standard.db.ident import pg_ident

    one = pg_ident("a")
    assert isinstance(one, sql.Identifier)
    assert one.as_string() == _pg("a")
    two = pg_ident("public", "t1")
    assert isinstance(two, sql.Identifier)
    assert two.as_string() == _pg("public", "t1")
    # Hostile text that is not NUL and not too long is kept as it is (psycopg quotes it).
    # input changed 2026-11-18: pg_ident refuses % (plan P0-S03, T94)
    hostile = 'a"b\\c`d 中'
    assert pg_ident(hostile).as_string() == _pg(hostile)


def test_P0_S03_T90_pg_ident_limit_is_63_utf8_bytes_per_part() -> None:
    from standard.db.ident import IdentifierError, pg_ident

    ok = ("a" * 63, TWO_BYTE * 31 + "a", THREE_BYTE * 21, "a" * 62)
    for part in ok:
        assert len(part.encode()) <= 63
        assert pg_ident(part).as_string() == _pg(part)
        assert pg_ident("s", part).as_string() == _pg("s", part)
    over = ("a" * 64, TWO_BYTE * 32, TWO_BYTE * 31 + "ab", THREE_BYTE * 21 + "a", "a" * 200)
    for part in over:
        assert len(part.encode()) > 63
        # Each part is checked, the first and the last one, and the text says how to fix it.
        for parts in ((part,), (part, "ok"), ("ok", part), ("ok", part, "ok")):
            with pytest.raises(IdentifierError) as exc:
                pg_ident(*parts)
            assert str(exc.value) == PG_LONG


def test_P0_S03_T90_pg_ident_refuses_a_nul_byte_in_any_part() -> None:
    from standard.db.ident import IdentifierError, pg_ident

    for part in ("\x00", "a\x00", "\x00a", "a\x00b", "é\x00"):
        for parts in ((part,), (part, "ok"), ("ok", part), ("ok", part, "ok")):
            with pytest.raises(IdentifierError) as exc:
                pg_ident(*parts)
            assert str(exc.value) == PG_NUL
    # Without the NUL the same parts are fine.
    assert pg_ident("a", "b").as_string() == _pg("a", "b")


# --------------------------------------------------------------------------- T91 ch_ident


def test_P0_S03_T91_ch_ident_error_messages_say_what_and_how_to_fix() -> None:
    from standard.db.ident import IdentifierError, ch_ident

    expected = {
        "": CH_EMPTY,
        "\x00": CH_NUL,
        "a\x00": CH_NUL,
        "a\x00b": CH_NUL,
        "a" * 256: CH_LONG,
        TWO_BYTE * 128: CH_LONG,
        THREE_BYTE * 85 + "a": CH_LONG,
        "a" * 300: CH_LONG,
    }
    for bad, message in expected.items():
        with pytest.raises(IdentifierError) as exc:
            ch_ident(bad)
        assert str(exc.value) == message


def test_P0_S03_T91_ch_ident_limit_and_quoting_edges() -> None:
    from standard.db.ident import ch_ident

    # One character is a name; 254 and 255 bytes are within the limit.
    for name in ("a", "a" * 254, "a" * 255, TWO_BYTE * 127 + "a", THREE_BYTE * 85):
        assert len(name.encode()) <= 255
        assert ch_ident(name) == "`" + name + "`"
    # Quote characters other than the backtick and the backslash stay as they are.
    for name in ("it's", 'say "hi"', "a b", "a\nb", "a%b", "中文", "a'b\\c`d"):
        assert ch_ident(name) == "`" + _quote(name, "`", "`") + "`"
    # The limit is on the name, not on the quoted text: 255 quote characters are accepted and
    # each one is doubled.
    assert ch_ident("`" * 255) == "`" + "``" * 255 + "`"
    assert ch_ident("\\" * 255) == "`" + "\\\\" * 255 + "`"
    # A backslash next to a backtick: both are doubled, in either order.
    assert ch_ident("\\`") == "`\\\\```"
    assert ch_ident("`\\") == "```\\\\`"


# --------------------------------------------------------------------------- T92 ch_str


def test_P0_S03_T92_ch_str_quotes_with_single_quotes() -> None:
    from standard.db.ident import ch_str

    assert ch_str("") == "''"
    assert ch_str("abc") == "'abc'"
    assert ch_str("a b") == "'a b'"
    # Not special inside a single-quoted string: the double quote, the backtick, text, newline.
    for text in ('say "hi"', "a`b", "a%b", "a\nb", "中文", "a" * 1000):
        assert ch_str(text) == "'" + text + "'"


def test_P0_S03_T92_ch_str_escapes_quote_and_backslash() -> None:
    from standard.db.ident import ch_str

    assert ch_str("a'b") == "'a\\'b'"
    assert ch_str("'") == "'\\''"
    assert ch_str("''") == "'\\'\\''"
    assert ch_str("x\\y") == "'x\\\\y'"
    assert ch_str("t\\") == "'t\\\\'"
    assert ch_str("\\") == "'\\\\'"
    # Backslash first, then the quote: the text \' gives \\ for the backslash and \' for the quote.
    assert ch_str("\\'") == "'\\\\\\''"
    assert ch_str("'\\") == "'\\'\\\\'"
    # The test's own rule over a mixed text: every backslash doubled, every quote backslash-escaped.
    for text in ("a'b\\c'd\\", "\\\\''", "x'\\'y", "'" * 7 + "\\" * 5):
        assert ch_str(text) == "'" + _quote(text, "'", "\\") + "'"


def test_P0_S03_T92_ch_str_refuses_a_nul_byte() -> None:
    from standard.db.ident import IdentifierError, ch_str

    for text in ("\x00", "a\x00", "\x00a", "a\x00b", "it's\x00"):
        with pytest.raises(IdentifierError) as exc:
            ch_str(text)
        assert str(exc.value) == CH_STR_NUL


# --------------------------------------------------------------------------- T93 std_column_names


def test_P0_S03_T93_std_column_names_edges_and_message() -> None:
    from standard.db.ident import IdentifierError, std_column_names

    assert std_column_names("name") == ("name_std_id", "name_std_status")
    # The status name is the longer one: 52 bytes of column gives 63 bytes, 53 gives 64.
    col = "a" * 52
    id_col, status_col = std_column_names(col)
    assert (id_col, status_col) == (col + "_std_id", col + "_std_status")
    assert len(status_col.encode()) == 63
    # Two bytes per character: 26 characters are 52 bytes and fit, 26 plus one ASCII do not.
    assert std_column_names(TWO_BYTE * 26)[1] == TWO_BYTE * 26 + "_std_status"
    for col in ("a" * 53, "a" * 56, "a" * 57, "a" * 100, TWO_BYTE * 26 + "a", THREE_BYTE * 18):
        with pytest.raises(IdentifierError) as exc:
            std_column_names(col)
        assert str(exc.value) == COL_LONG
