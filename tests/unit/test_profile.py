"""Unit tests of the profile statistics, the name heuristics and the ClickHouse type rule
(P0-S16; the contract tests reach these only through a database)."""

from __future__ import annotations

import pytest

from standard.bindings.heuristics import name_entity_types, suspect_invalid
from standard.profile.discover import is_ch_text
from standard.profile.profile import MAX_HIST_LENGTH, ColumnStats, detect_languages, percentile


def stats_of(pairs: list[tuple[str | None, int]], types: list[str] | None = None) -> dict:
    s = ColumnStats(types)
    for value, n in pairs:
        s.add(value, n)
    return s.result()


def test_counts_distinct_nulls_and_blank_rows() -> None:
    r = stats_of([("a", 3), (None, 2), ("  ", 4), ("", 1), ("b", 1)])

    assert (r["distinct_count"], r["null_count"], r["blank_count"]) == (4, 2, 5)


def test_shares_are_over_distinct_non_null_values() -> None:
    r = stats_of(
        [('["x"]', 9), (" [1] ", 1), ("[not json]", 1), ("a,b;c", 1), ("p|q", 1), (None, 5)]
    )

    assert r["json_array_share"] == pytest.approx(2 / 5)
    assert r["delimiter_candidates"].obj == {",": 1 / 5, ";": 1 / 5, "|": 1 / 5}


def test_empty_column_has_zero_shares_and_no_lengths() -> None:
    r = stats_of([(None, 7)])

    assert r["json_array_share"] == 0 and r["suspect_invalid_share"] == 0
    assert (r["length_p50"], r["length_p95"], r["length_max"]) == (None, None, None)
    assert r["languages"].obj == {}


@pytest.mark.parametrize(
    ("lengths", "p50", "p95", "longest"),
    [
        ([5], 5, 5, 5),
        ([0, 1, 2, 3], 1, 3, 3),  # nearest rank: ceil(0.5 * 4) = 2nd value, ceil(0.95 * 4) = 4th
        (list(range(1, 101)), 50, 95, 100),
        ([1, 1, 1, MAX_HIST_LENGTH + 500], 1, MAX_HIST_LENGTH + 500, MAX_HIST_LENGTH + 500),
    ],
)
def test_length_percentiles_from_the_histogram(
    lengths: list[int], p50: int, p95: int, longest: int
) -> None:
    r = stats_of([("x" * n, 1) for n in lengths])

    assert (r["length_p50"], r["length_p95"], r["length_max"]) == (p50, p95, longest)


def test_percentile_of_nothing_is_none() -> None:
    assert percentile([0] * 10, 0, 0.5, 0) is None


def test_suspect_share_counts_long_or_wordy_values_only_for_matching_types() -> None:
    long = "x" * 121
    wordy = " ".join(["w"] * 13)
    pairs = [(long, 1), (wordy, 1), ("x" * 120, 1), (" ".join(["w"] * 12), 1)]

    assert stats_of(pairs, ["occupation"])["suspect_invalid_share"] == pytest.approx(0.5)
    assert stats_of(pairs, ["skill", "field_of_study"])["suspect_invalid_share"] == 0
    assert stats_of(pairs, [])["suspect_invalid_share"] == 0


def test_language_sample_is_the_2000_smallest_md5_independent_of_order() -> None:
    values = [f"value number {i}" for i in range(5000)]
    a, b = ColumnStats(), ColumnStats()
    for v in values:
        a.add(v, 1)
    for v in reversed(values):
        b.add(v, 2)

    assert a.sample() == b.sample()
    assert len(a.sample()) == 2000


def test_languages_are_two_letter_lower_case_codes() -> None:
    langs = detect_languages(
        ["This is clearly an English sentence.", "Das ist ein deutscher Satz."]
    )

    assert set(langs) == {"en", "de"} and sum(langs.values()) == 2


def test_name_heuristics_match_case_insensitively_on_column_and_table() -> None:
    assert "country" in name_entity_types("Home_Country", "t")
    assert "organization" in name_entity_types("x", "Organisations")
    assert name_entity_types("id", "t1") == []


def test_suspect_invalid_thresholds_and_exceptions() -> None:
    assert suspect_invalid("a" * 121, "organization")
    assert not suspect_invalid("a" * 120, "organization")
    assert suspect_invalid(" ".join(["w"] * 13), "location")
    assert not suspect_invalid(" ".join(["w"] * 12), "location")
    assert not suspect_invalid("a" * 500, "skill")
    assert not suspect_invalid("a " * 50, "field_of_study")


@pytest.mark.parametrize(
    ("type_", "expected"),
    [
        ("String", True),
        ("FixedString(8)", True),
        ("LowCardinality(String)", True),
        ("Nullable(String)", True),
        ("Nullable(FixedString(8))", True),
        ("LowCardinality(Nullable(String))", True),
        ("Array(String)", True),
        # nested text arrays are text too (owner array ruling 2026-12-19): the old outer-only
        # wrapper strip dropped Array(LowCardinality(String)) — linkedin's majors/degrees form
        ("Array(LowCardinality(String))", True),
        ("Array(LowCardinality(Nullable(String)))", True),
        ("Array(Nullable(String))", True),
        ("Array(FixedString(4))", True),
        ("Array(Array(String))", False),
        ("Int32", False),
        ("Nullable(Int32)", False),
        ("Date", False),
        ("Array(Int32)", False),
    ],
)
def test_clickhouse_text_types(type_: str, expected: bool) -> None:
    assert is_ch_text(type_) is expected
