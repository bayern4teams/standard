"""P1-S02 contract test T03 (M): multi-value splitting, `standard.values.split.split_cell`.

`split_cell(raw, value_format, delimiter=None)` returns the parts of one cell as a list of str, or
`None` when the cell is `unclear` (D9, no parts). The plan's examples are explicit cases; owner
answer P1-Q1 (b) adds: in `json_array` only strings and integers split (an integer's text is `str`
of the JSON integer), and any float, null, bool, invalid JSON, nested list or object makes the cell
unclear. Properties use Hypothesis (profile `ci`; the failure blob is printed, 03 §7).
`standard.*` is imported inside the test bodies (03 §2).
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1).filter(
    lambda s: s.strip() != ""
)


def test_P1_S02_T03_json_array_of_strings_gives_parts_in_order() -> None:
    from standard.values.split import split_cell

    from standard.norm import norm_value

    parts = split_cell('["Python"," SQL "]', "json_array")

    assert parts is not None and len(parts) == 2
    assert [norm_value(p) for p in parts] == ["python", "sql"]


def test_P1_S02_T03_json_array_of_integers_gives_their_text() -> None:
    from standard.values.split import split_cell

    assert split_cell("[1,2]", "json_array") == ["1", "2"]
    assert split_cell("[-3, 0, 12345678901234567890123]", "json_array") == [
        "-3",
        "0",
        "12345678901234567890123",
    ]
    assert split_cell('["a", 7]', "json_array") == ["a", "7"]


@pytest.mark.parametrize(
    "cell",
    [
        '[["a"]]',  # plan T03: nested list
        '{"a":1}',  # plan T03: object
        "[Python",  # plan T03: invalid JSON
        "not json",
        "",
        '"abc"',  # valid JSON, but not a list
        "5",
        "null",
        "[1.5]",  # P1-Q1 (b): a float
        "[1.0]",
        "[1e2]",
        "[1, 2.5]",
        "[null]",  # P1-Q1 (b): null
        '["a", null]',
        "[true]",  # P1-Q1 (b): bool
        "[false, 1]",
        '["a", ["b"]]',
        '["a", {"b": 1}]',
    ],
)
def test_P1_S02_T03_json_array_that_is_not_strings_and_integers_is_unclear(cell: str) -> None:
    from standard.values.split import split_cell

    assert split_cell(cell, "json_array") is None


def test_P1_S02_T03_delimited_strips_parts_and_drops_empty_ones() -> None:
    from standard.values.split import split_cell

    assert split_cell("a, b ,, c", "delimited", ",") == ["a", "b", "c"]
    assert split_cell(" x ;y; ; z ", "delimited", ";") == ["x", "y", "z"]
    assert split_cell("p::q::  ::r", "delimited", "::") == ["p", "q", "r"]
    assert split_cell("one", "delimited", "|") == ["one"]


def test_P1_S02_T03_atomic_and_native_array_cells_are_not_split() -> None:
    from standard.values.split import split_cell

    assert split_cell(" a,b;c|d [1] ", "atomic") == [" a,b;c|d [1] "]
    assert split_cell(" a,b ", "native_array") == [" a,b "]


@given(parts=st.lists(TEXT, min_size=1, max_size=6), ascii_only=st.booleans())
@example(parts=["Python", " SQL "], ascii_only=True)
def test_P1_S02_T03_property_json_strings_split_to_the_same_values(
    parts: list[str], ascii_only: bool
) -> None:
    from standard.values.split import split_cell

    from standard.norm import norm_value

    got = split_cell(json.dumps(parts, ensure_ascii=ascii_only), "json_array")

    assert got is not None
    assert [norm_value(p) for p in got] == [norm_value(p) for p in parts]


@given(items=st.lists(st.one_of(TEXT, st.integers()), min_size=1, max_size=6))
def test_P1_S02_T03_property_json_integers_are_their_str(items: list[Any]) -> None:
    from standard.values.split import split_cell

    got = split_cell(json.dumps(items), "json_array")

    assert got is not None and len(got) == len(items)
    for item, part in zip(items, got, strict=True):
        if isinstance(item, int):
            assert part == str(item)


BAD = st.sampled_from([1.5, 0.0, None, True, False, [], [1], {}, {"a": 1}, 1e300])


@given(
    items=st.lists(st.one_of(TEXT, st.integers()), max_size=5),
    bad=BAD,
    where=st.integers(min_value=0, max_value=5),
)
@example(items=[], bad=0.0, where=0)
def test_P1_S02_T03_property_one_bad_element_makes_the_cell_unclear(
    items: list[Any], bad: Any, where: int
) -> None:
    from standard.values.split import split_cell

    items.insert(min(where, len(items)), bad)

    assert split_cell(json.dumps(items), "json_array") is None


DELIM = st.sampled_from([",", ";", "|"])


@given(
    delim=DELIM,
    raw=st.lists(
        st.text(
            alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters=",;|"),
            max_size=8,
        ),
        min_size=1,
        max_size=8,
    ),
)
@example(delim=",", raw=["a", " ", "", " b "])
def test_P1_S02_T03_property_delimited_parts_are_the_stripped_non_empty_ones(
    delim: str, raw: list[str]
) -> None:
    from standard.values.split import split_cell

    got = split_cell(delim.join(raw), "delimited", delim)

    assert got == [p.strip() for p in raw if p.strip()]
