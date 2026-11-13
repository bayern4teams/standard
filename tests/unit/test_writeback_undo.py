"""Unit tests of the SQL of `standard.writeback.undo` (P1-S10). The database behaviour is covered
by tests/contract/p1_s10."""

from pydantic import SecretStr

from standard.config import SourceDbSettings
from standard.writeback import ddl, undo


def _case(fmt: str) -> ddl.Case:
    row = {
        "binding_id": 7,
        "schema_name": "public",
        "table_name": "t",
        "column_name": "skills",
        "value_format": fmt,
        "context": {},
        "row_key": ["id", "k2"],
    }
    src = SourceDbSettings(
        kind="postgres", host="h", port=1, database="d", user="app", password=SecretStr("x")
    )
    return ddl.Case(row, "W", True, "skills_std_id", "skills_std_status", src)


def test_the_key_undo_puts_back_only_rows_that_still_hold_the_new_value() -> None:
    text = undo.keys_statement(_case("atomic")).as_string()
    assert 'SET "skills_std_id" = hit.oi, "skills_std_status" = hit.os' in text
    assert 'IS NOT DISTINCT FROM (m."new_id", m."new_status")' in text
    assert "WHERE t.ctid = hit.tid AND hit.same" in text


def test_the_key_undo_of_a_multi_value_column_uses_the_array_columns() -> None:
    text = undo.keys_statement(_case("json_array")).as_string()
    assert 'm."new_ids"' in text and 'm."old_statuses"' in text


def test_the_row_undo_matches_the_row_key_and_the_value_the_batch_wrote() -> None:
    text = undo.rows_statement(_case("atomic")).as_string()
    assert "jsonb_build_object('id', t.\"id\", 'k2', t.\"k2\") = h.row_key" in text
    assert 't."skills"::text = h.new_value' in text
    assert 'SET "skills" = hist.ov' in text
