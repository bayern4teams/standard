"""Unit tests of standard.review.text: the cut and the escape of texts sent to Argilla."""

from __future__ import annotations

import html

import pytest

from standard.review.text import MAX_CHARS, prepare


@pytest.mark.parametrize("text", ["", "plain", "<b>&\"'", "ä 日本語 <script>x</script>"])
def test_short_text_is_the_plain_escape_and_not_cut(text: str) -> None:
    assert prepare(text) == (html.escape(text, quote=True), None)


def test_long_text_is_cut_to_the_limit_and_its_length_returned() -> None:
    out, full = prepare("a" * 5000)
    assert out == "a" * MAX_CHARS
    assert full == 5000


def test_text_of_exactly_the_limit_is_not_cut() -> None:
    assert prepare("a" * MAX_CHARS) == ("a" * MAX_CHARS, None)


def test_cut_comes_before_escape_so_no_entity_is_split() -> None:
    out, full = prepare("<" * 3000)
    assert out == "&lt;" * MAX_CHARS
    assert full == 3000
