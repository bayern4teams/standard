"""Pure parts of `writeback/ddl.py` (P1-S08): statement text for given bindings, no database."""

from __future__ import annotations

from typing import Any

from pydantic import SecretStr

from standard.config import SourceDbSettings
from standard.writeback import ddl

SRC = SourceDbSettings(
    kind="postgres", host="h", port=1, database='d"b', user="app", password=SecretStr("x")
)


def case(fmt: str = "atomic", mode: str = "D", context: dict[str, Any] | None = None) -> ddl.Case:
    row = {
        "binding_id": 7,
        "schema_name": 's"1',
        "table_name": "t`2",
        "column_name": "skills",
        "value_format": fmt,
        "context": context or {},
        "db_kind": "postgres",
        "db_name": "x",
    }
    return ddl.Case(row, mode, True, "skills_std_id", "skills_std_status", SRC)


class Client:
    """A ClickHouse server that answers the key-type query only (a network boundary, L5)."""

    class Result:
        result_rows = [("Nullable(UInt64)",)]

    def query(self, query: str, parameters: dict[str, str]) -> Result:
        assert parameters["t"] == "company"
        return self.Result()


def test_pg_mode_d_quotes_every_identifier_and_grants_in_place() -> None:
    text = [s.as_string() for s in ddl.pg_statements(case("json_array"))]
    assert text[0] == (
        'ALTER TABLE "s""1"."t`2" ADD COLUMN IF NOT EXISTS "skills_std_id" bigint[], '
        'ADD COLUMN IF NOT EXISTS "skills_std_status" text[]'
    )
    assert text[3] == 'GRANT UPDATE ("skills") ON "s""1"."t`2" TO "app"'
    assert text[4] == 'GRANT TEMPORARY ON DATABASE "d""b" TO "app"'
    assert len(text) == 6


def test_pg_mode_w_has_no_grant() -> None:
    text = [s.as_string() for s in ddl.pg_statements(case(mode="W"))]
    assert len(text) == 2
    assert not any("GRANT" in t for t in text)


def test_ch_same_table_context_drops_the_row_alias_and_native_array_maps_elements() -> None:
    ctx = {"columns": {"country": "upper(s.`c`)"}}
    c = case("native_array", context=ctx)
    stmts = ddl.ch_statements(c, Client())
    alter = stmts[3]
    assert "upper(`c`)" in alter and "s." not in alter
    assert "arrayMap(std_x -> dictGetOrDefault('std.dict_7', 'entity_id', " in alter
    assert "ORDER BY (raw_value, `country`)" in stmts[1]
    assert any(s.startswith("CREATE USER") and "<DBA sets>" in s for s in stmts)
    assert not any("DEFAULT []" in s for s in stmts)  # 26.8 does not parse it


def test_ch_chained_context_uses_the_dictionary_and_the_key_type_of_the_table() -> None:
    ctx = {
        "columns": {"country": "j.`country`"},
        "ch_context_dicts": [
            {
                "name": "country",
                "table": "db.company",
                "key": "id",
                "attr": "country",
                "source_key": "company_id",
            }  # fmt: skip
        ],
    }
    stmts = ddl.ch_statements(case(context=ctx), Client())
    assert any(
        s.startswith("CREATE DICTIONARY IF NOT EXISTS std.`ctx_7_country` (`id` UInt64")
        for s in stmts
    )
    assert "dictGetOrDefault('std.ctx_7_country', 'country', `company_id`, '')" in stmts[4]
    assert "GRANT SELECT ON `db`.`company` TO `std_dict`" in stmts


def test_ch_join_without_chained_dictionary_is_left_out_of_map_and_alias() -> None:
    """A dropped ALIAS context (#126, P1-S12): the map is keyed by `raw_value` only."""
    ctx = {"columns": {"country": "j.`country`"}, "join": "LEFT JOIN x j ON j.id = s.id"}
    stmts = ddl.ch_statements(case(context=ctx), Client())
    assert "ORDER BY (raw_value)" in stmts[1] and "country" not in stmts[1]
    assert "tuple(ifNull(toString(`skills`), ''))" in stmts[3]


def test_ch_mode_w_has_no_user_and_no_grant() -> None:
    stmts = ddl.ch_statements(case(mode="W"), Client())
    assert not any(s.startswith(("CREATE USER", "GRANT")) for s in stmts)
