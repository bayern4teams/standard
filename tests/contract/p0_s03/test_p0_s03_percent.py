"""P0-S03: `pg_ident` refuses a part containing `%` (10-phase-0.md P0-S03, #240).

Plan text: `pg_ident` "raises `IdentifierError` when ... a part contains `%`, with a message to
rename it (psycopg reads `%` as a placeholder when parameters are bound)". The tests build their
inputs by hand and assert the rule of that sentence (L2); no database is needed.

`standard.*` is imported inside the test bodies (03 §2), so collection works before the code exists.
"""

from __future__ import annotations

import pytest

PERCENT_PARTS = ("a%b", "x%", "%x", "%", "a%%b", "%%", "%s", "a%(n)sb", "é%é")


def test_P0_S03_T94_pg_ident_refuses_a_percent_in_the_only_part() -> None:
    from standard.db.ident import IdentifierError, pg_ident

    with pytest.raises(IdentifierError):
        pg_ident("a%b")


def test_P0_S03_T94_pg_ident_refuses_a_percent_in_a_later_part() -> None:
    from standard.db.ident import IdentifierError, pg_ident

    with pytest.raises(IdentifierError):
        pg_ident("ok", "x%")


def test_P0_S03_T94_pg_ident_refuses_a_percent_at_start_end_double_or_alone() -> None:
    from standard.db.ident import IdentifierError, pg_ident

    for part in PERCENT_PARTS:
        for parts in ((part,), (part, "ok"), ("ok", part), ("ok", part, "ok")):
            with pytest.raises(IdentifierError):
                pg_ident(*parts)


def test_P0_S03_T94_pg_ident_percent_message_tells_the_user_to_rename() -> None:
    from standard.db.ident import IdentifierError, pg_ident

    for part in PERCENT_PARTS:
        with pytest.raises(IdentifierError) as exc:
            pg_ident("ok", part)
        message = str(exc.value)
        assert "rename" in message.lower(), message
        assert "%" in message, message  # names the offending character


def test_P0_S03_T94_pg_ident_still_accepts_parts_without_a_percent() -> None:
    from standard.db.ident import pg_ident

    for parts in (("ok",), ("public", "t"), ("é", "名前"), ("a b", "c-d")):
        # the SQL-standard rule: each part in double quotes, the parts joined by a dot
        assert pg_ident(*parts).as_string() == ".".join(f'"{p}"' for p in parts)
