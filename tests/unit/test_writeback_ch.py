"""Pure parts of `writeback/ch.py` (P1-S12): the map rows of a mapping, no database."""

from __future__ import annotations

from standard.writeback import ch, pg

R1 = {"entity_id": 11, "status": "resolved"}
R2 = {"entity_id": 22, "status": "resolved"}
NONE = {"entity_id": None, "status": "needs_review"}


def mapping(*items: tuple[str, dict[str, object] | None, dict[str, object]]) -> dict:
    return {pg.key_of(raw, ctx or {}): (raw, ctx or {}, entity) for raw, ctx, entity in items}


def test_map_key_turns_null_and_missing_context_into_empty_text() -> None:
    assert ch.map_key("a", {"country": None, "n": 3}, ["country", "n", "x"]) == ("a", "", "3", "")
    assert ch.map_key("a", None, []) == ("a",)


def test_collapse_keeps_context_keys_the_map_has() -> None:
    m = mapping(("p", {"country": "FR"}, R1), ("p", {"country": "US"}, R2))
    assert ch.collapse(m, ["country"], False) == {("p", "FR"): R1, ("p", "US"): R2}


def test_collapse_of_a_dropped_context_is_ambiguous_only_where_results_differ() -> None:
    m = mapping(
        ("p", {"country": "FR"}, R1),
        ("p", {"country": "US"}, R2),
        ("q", {"country": "FR"}, R1),
        ("q", {"country": "US"}, R1),
    )
    assert ch.collapse(m, [], False) == {("p",): ch.AMBIGUOUS, ("q",): R1}
    cell = {"entity_ids": [1], "statuses": ["resolved"]}
    other = {"entity_ids": [2], "statuses": ["resolved"]}
    m = mapping(("c", {"a": "1"}, cell), ("c", {"a": "2"}, other))
    assert ch.collapse(m, [], True) == {("c",): ch.AMBIGUOUS_CELL}


def test_arrow_block_writes_zero_for_no_id_and_the_arrays_of_a_cell() -> None:
    atomic = ch.arrow_block(["country"], [(("a", "FR"), R1), (("b", ""), NONE)], False)
    assert atomic.to_pydict() == {
        "raw_value": ["a", "b"],
        "country": ["FR", ""],
        "entity_id": [11, 0],
        "status": ["resolved", "needs_review"],
        "entity_ids": [[], []],
        "statuses": [[], []],
    }
    cell = {"entity_ids": [5, None], "statuses": ["resolved", "ambiguous"]}
    block = ch.arrow_block(
        [], [(("c",), cell), (("d",), {"entity_ids": [], "statuses": ["x"]})], True
    )
    assert block.to_pydict() == {
        "raw_value": ["c", "d"],
        "entity_id": [0, 0],
        "status": ["", ""],
        "entity_ids": [[5, 0], []],
        "statuses": [["resolved", "ambiguous"], ["x"]],
    }
