"""Unit tests of standard.bindings.detect and standard.bindings.confirm: the pure rules of the
suggestion (format, type choice, value expansion), the model vote's two non-network outcomes, and
the `--format` parser. The database parts are covered by tests/contract/p1_s03."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from test_cli import make_settings

from standard.bindings import confirm, detect

TYPES = ["skill", "occupation", "job_title", "language"]


def col(data_type: str = "text", share: float = 0.0, name: str = "c") -> detect.ColumnInfo:
    return detect.ColumnInfo("public", "t", name, data_type, share)


@pytest.mark.parametrize(
    ("data_type", "share", "expected"),
    [
        ("text", 0.0, "atomic"),
        ("text", 0.89, "atomic"),
        ("text", 0.9, "json_array"),
        ("jsonb", 1.0, "json_array"),
        ("text[]", 0.0, "native_array"),
        ("Array(String)", 1.0, "native_array"),
    ],
)
def test_format_is_native_array_json_array_at_90_percent_or_atomic(
    data_type: str, share: float, expected: str
) -> None:
    assert detect.suggest_format(col(data_type, share)) == expected


def test_choose_takes_the_highest_rate_then_heuristic_then_vote() -> None:
    zero = dict.fromkeys(TYPES, 0)
    rates = {"skill": 0.4, "occupation": 0.5, "job_title": 0.5, "language": 0.0}
    # the highest rate wins over a heuristic hit
    assert detect.choose(TYPES, rates, zero | {"skill": 1}, "not configured") == "occupation"
    # equal rates: the heuristic decides, then the vote
    assert detect.choose(TYPES, rates, zero | {"job_title": 1}, "not configured") == "job_title"
    assert detect.choose(TYPES, rates, zero, {"entity_type": "job_title"}) == "job_title"
    # a full tie keeps the order of the types
    assert detect.choose(TYPES, rates, zero, "not configured") == "occupation"


def test_choose_is_none_when_no_signal_points_anywhere() -> None:
    zero = dict.fromkeys(TYPES, 0)
    assert detect.choose(TYPES, dict.fromkeys(TYPES, 0.0), zero, "not configured") == "none"
    assert detect.choose(TYPES, dict.fromkeys(TYPES, 0.0), zero, {"entity_type": "none"}) == "none"
    # a name heuristic alone is a signal
    assert (
        detect.choose(TYPES, dict.fromkeys(TYPES, 0.0), zero | {"language": 1}, "x") == "language"
    )


def test_values_of_expands_json_arrays_and_drops_unclear_cells_and_blanks() -> None:
    cells = [json.dumps(["a", "b"]), "[1, 2]", "not json", json.dumps([["x"]]), json.dumps([" "])]
    assert detect.values_of(cells, "json_array") == ["a", "b", "1", "2"]
    assert detect.values_of(["a", " ", "b"], "atomic") == ["a", "b"]


def test_match_rates_of_no_values_are_zero() -> None:
    assert detect.match_rates(None, TYPES, []) == dict.fromkeys(TYPES, 0.0)  # type: ignore[arg-type]


def test_prompt_hash_is_the_sha256_of_the_file_and_values_are_html_escaped() -> None:
    template, sha = detect.prompt_text()
    assert sha == hashlib.sha256(detect.PROMPT_FILE.read_bytes()).hexdigest()
    text = template.format(types="skill", column="c", table="t", values="&lt;b&gt;")
    assert "&lt;b&gt;" in text
    assert not any(f"{{{name}}}" in text for name in ("types", "column", "table", "values"))


def test_model_vote_without_url_is_not_configured(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    assert detect.model_vote(settings, col(), ["a"], TYPES) == "not configured"


def test_model_vote_without_model_records_the_error_and_the_prompt_hash(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    settings = settings.model_copy(update={"std_llm_url": "http://127.0.0.1:9"})
    vote = detect.model_vote(settings, col(), ["a"], TYPES)
    assert isinstance(vote, dict)
    assert vote["prompt_sha256"] == detect.prompt_text()[1]
    assert "STD_LLM_MODEL" in vote["error"]


def test_model_vote_on_a_closed_port_records_the_connection_error(tmp_path: Path) -> None:
    settings = make_settings(tmp_path).model_copy(
        update={"std_llm_url": "http://127.0.0.1:9", "std_llm_model": "m"}
    )
    vote = detect.model_vote(settings, col(), ["a"], TYPES)
    assert isinstance(vote, dict)
    assert vote["model"] == "m" and vote["error"] and "entity_type" not in vote


@pytest.mark.parametrize(
    ("fmt", "expected"),
    [
        ("atomic", ("atomic", None)),
        ("json_array", ("json_array", None)),
        ("native_array", ("native_array", None)),
        ("delimited:|", ("delimited", "|")),
        ("delimited:::", ("delimited", "::")),
    ],
)
def test_format_option_is_parsed(fmt: str, expected: tuple[str, str | None]) -> None:
    assert confirm._format(fmt) == expected


@pytest.mark.parametrize("fmt", ["delimited", "delimited:", "csv", ""])
def test_a_wrong_format_option_says_how_to_fix_it(fmt: str) -> None:
    with pytest.raises(confirm.BindingError, match="Fix: use atomic"):
        confirm._format(fmt)
