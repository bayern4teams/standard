"""Value normalization (10-phase-0.md P0-S03). Same definition as ground-truth-guide.md §3.5."""

from __future__ import annotations

import re
import unicodedata

from anyascii import anyascii

_WHITESPACE = re.compile(r"\s+")  # str patterns are Unicode-aware
_TOKEN = re.compile(r"\w+")
_ZERO_WIDTH = "​‌‍﻿"


def norm_value(s: str) -> str:
    """NFKC, casefold, NFKC, one space per whitespace run, strip.

    The second NFKC (as in Unicode's NFKC_Casefold) makes this idempotent: casefold can leave
    combining marks out of canonical order (#175).
    """
    s = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", s).casefold())
    return _WHITESPACE.sub(" ", s).strip()


def is_blank(s: str | None) -> bool:
    """True for None, "" or text of only whitespace and zero-width characters."""
    return s is None or all(c.isspace() or c in _ZERO_WIDTH for c in s)


def translit_key(s: str) -> str:
    """ASCII transliteration of the normalized value, normalized again."""
    return norm_value(anyascii(norm_value(s)))


def tokens(s: str) -> list[str]:
    """Word tokens (Unicode `\\w+`) of the normalized value."""
    return _TOKEN.findall(norm_value(s))
