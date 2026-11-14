"""Unit tests of standard.bindings.actions: the in-place rule of the plan (P1-S04) and the parsing
of the new commands. The database parts are covered by tests/contract/p1_s04."""

from __future__ import annotations

from typing import Any

import pytest

from standard.bindings import actions
from standard.cli import build_parser

OK: dict[str, Any] = {
    "value_format": "atomic",
    "db_kind": "postgres",
    "row_key": ["id"],
    "data_type": "text",
    "column_name": "skills",
}


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({}, None),
        ({"data_type": "character varying"}, None),
        ({"data_type": "character"}, None),
        ({"value_format": "json_array"}, "not_atomic"),
        ({"value_format": "delimited"}, "not_atomic"),
        ({"db_kind": "clickhouse"}, "not_postgres"),
        ({"row_key": None}, "no_row_key"),
        ({"data_type": "jsonb"}, "not_text"),
        ({"data_type": "text[]"}, "not_text"),
        # the plan's order: atomic, then PostgreSQL, then the key, then the type
        ({"value_format": "json_array", "row_key": None}, "not_atomic"),
        ({"db_kind": "clickhouse", "row_key": None}, "not_postgres"),
        ({"row_key": None, "data_type": "jsonb"}, "no_row_key"),
        # RT-2: the history finds a row again by its key, so the bound column must not be in it
        ({"row_key": ["skills"]}, "bound_column_in_row_key"),
        ({"row_key": ["id", "skills"]}, "bound_column_in_row_key"),
    ],
)
def test_in_place_reason(change: dict[str, Any], reason: str | None) -> None:
    assert actions.in_place_reason(OK | change) == reason


def test_new_commands_parse_their_options() -> None:
    parser = build_parser()
    a = parser.parse_args(["writemode", "confirm", "--db", "x", "--mode", "R"])
    assert (a.db, a.mode) == ("x", "R")
    a = parser.parse_args(
        ["actions", "confirm", "--binding", "3", "--add-id-columns", "--in-place"]
    )
    assert (a.binding, a.add_id_columns, a.in_place) == (3, True, True)
    assert parser.parse_args(["writeback", "apply", "--binding", "3"]).binding == 3
    with pytest.raises(SystemExit):
        parser.parse_args(["writemode", "confirm", "--db", "x", "--mode", "X"])


def test_writeback_undo_parses_its_options() -> None:
    a = build_parser().parse_args(
        ["writeback", "undo", "--binding", "3", "--batch", "9", "--actor", "me",
         "--actor-type", "human"]
    )  # fmt: skip
    assert (a.binding, a.batch, a.actor, a.actor_type) == (3, 9, "me", "human")
