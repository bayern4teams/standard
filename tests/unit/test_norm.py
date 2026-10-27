"""Unit tests of standard.norm: the helpers around norm_value (expected values by hand, L2)."""

from __future__ import annotations

from standard.norm import is_blank, norm_value, tokens, translit_key


def test_translit_key_is_ascii_and_normalized() -> None:
    assert translit_key("Müller") == "muller"  # ü -> u
    assert translit_key("Привет") == "privet"  # Cyrillic, lower-cased
    # anyascii returns capitalized syllables for Han characters; the second norm_value lower-cases.
    assert translit_key("\u4e2d\u56fd") == "zhongguo"


def test_tokens_split_on_non_word_characters_after_normalization() -> None:
    assert tokens("Hello, World-Wide") == ["hello", "world", "wide"]
    assert tokens("  Ünï cödé 42 ") == ["ünï", "cödé", "42"]
    assert tokens("Straße") == ["strasse"]  # normalized first
    assert tokens("") == []
    assert tokens(" ,; ") == []


def test_is_blank_mixed_and_non_blank() -> None:
    assert is_blank("​‌‍﻿ \t\n") is True
    assert is_blank(" a ") is False
    assert is_blank("​a​") is False


def test_norm_value_collapses_every_whitespace_run() -> None:
    assert norm_value("a \t\n b") == "a b"
    assert norm_value("") == ""
