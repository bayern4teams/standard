"""Unit tests of the pure logic of `standard.writeback.pg` (P1-S09): chunk planning and the value
written for a key. Expected values are worked out by hand from the plan's text."""

from pydantic import SecretStr

from standard.config import SourceDbSettings
from standard.writeback import ddl, pg


def test_plan_chunks_uses_the_plans_formula() -> None:
    # 1,000 pages hold 100,000 rows (100 per page): 10,000-row chunks are 100 pages each.
    assert pg.plan_chunks(1_000, 1_000, 100_000.0, 10_000) == (100, 10)


def test_plan_chunks_rounds_up_the_number_of_chunks_and_keeps_at_least_one_block() -> None:
    assert pg.plan_chunks(1_050, 1_000, 100_000.0, 10_000) == (100, 11)
    assert pg.plan_chunks(10, 10, 1_000_000.0, 10) == (1, 10)


def test_plan_chunks_of_a_table_never_analyzed_assume_a_default_row_density() -> None:
    assert pg.plan_chunks(500, 0, -1.0, 10_000) == (100, 5)


def test_plan_chunks_of_an_empty_table_has_no_chunk() -> None:
    assert pg.plan_chunks(0, 0, 0.0, 10_000) == (100, 0)


def test_chunk_ranges_tile_the_table_and_the_last_one_reaches_past_the_end() -> None:
    per_chunk, total = pg.plan_chunks(250, 250, 25_000.0, 10_000)  # 100 pages a chunk, 3 chunks
    ranges = [pg.chunk_range(i, per_chunk, total, 250) for i in range(total)]
    assert ranges == [(0, 100), (100, 200), (200, 250 + pg.LAST_CHUNK_EXTRA_BLOCKS)]


def test_only_a_resolved_state_gets_an_id_and_unresolved_is_needs_review() -> None:
    assert pg.atomic_entity("resolved", 7, {}) == {"entity_id": 7, "status": "resolved"}
    assert pg.atomic_entity("unresolved", None, {}) == {"entity_id": None, "status": "needs_review"}
    assert pg.atomic_entity("ambiguous", None, {}) == {"entity_id": None, "status": "ambiguous"}
    assert pg.atomic_entity("invalid", None, {}) == {"entity_id": None, "status": "invalid"}


def test_a_merged_entity_is_written_as_its_survivor() -> None:
    assert pg.atomic_entity("resolved", 3, {3: 9}) == {"entity_id": 9, "status": "resolved"}


def test_a_cell_has_one_element_per_part_and_an_unclear_cell_has_none() -> None:
    parts = [("resolved", 3), ("needs_review", None), ("resolved", 4)]
    assert pg.cell_entity("ok", parts, {4: 9}) == {
        "entity_ids": [3, None, 9],
        "statuses": ["resolved", "needs_review", "resolved"],
    }
    assert pg.cell_entity("unclear", [], {}) == {"entity_ids": [], "statuses": ["needs_review"]}


def _case(fmt: str, context: dict[str, object]) -> ddl.Case:
    row = {
        "binding_id": 7,
        "schema_name": "public",
        "table_name": "t",
        "column_name": "skills",
        "value_format": fmt,
        "context": context,
    }
    src = SourceDbSettings(
        kind="postgres", host="h", port=1, database="d", user="app", password=SecretStr("x")
    )
    return ddl.Case(row, "W", False, "skills_std_id", "skills_std_status", src)


def test_the_update_without_context_matches_the_empty_context_and_skips_equal_rows() -> None:
    text = pg.update_statement(_case("atomic", {})).as_string()
    assert "m.context = '{}'::jsonb" in text
    assert 'SET "skills_std_id" = m."entity_id"' in text
    assert "IS DISTINCT FROM" in text


def test_the_update_with_context_builds_the_json_from_the_same_row_and_the_join() -> None:
    context = {"columns": {"country": 's."c%"'}, "join": 'LEFT JOIN "x" j ON j.id = s.id'}
    text = pg.update_statement(_case("json_array", context)).as_string()
    assert "jsonb_build_object('country', (s.\"c%%\")::text)" in text
    assert 'FROM "public"."t" AS s LEFT JOIN "x" j ON j.id = s.id WHERE s.ctid = t.ctid' in text
    assert 'm."entity_ids"' in text and 'm."statuses"' in text
