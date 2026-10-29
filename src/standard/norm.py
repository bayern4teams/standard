"""Value normalization (10-phase-0.md P0-S03). Same definition as ground-truth-guide.md §3.5."""

from __future__ import annotations

import re
import unicodedata
from functools import cache
from pathlib import Path

import tldextract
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


class PslError(Exception):
    """No usable PSL release. The message says how to fix it (J11)."""


def psl_file() -> Path:
    """`public_suffix_list.dat` of the newest `releases/psl/` folder with a MANIFEST.json under
    STD_DATA_DIR (from `.env`, 02 §3), by folder name: PSL versions are dates (#211)."""
    from standard.config import Settings  # lazy: the settings read and check `.env`

    data_dir = Settings().std_data_dir
    if data_dir is None:
        raise PslError("STD_DATA_DIR is not set in .env. Fix: set it, then run `std refdata fetch`")
    found = sorted(p.parent for p in (data_dir / "releases" / "psl").glob("*/MANIFEST.json"))
    if not found:
        raise PslError(
            f"no psl release in {data_dir}/releases/psl. Fix: run `std refdata fetch --source psl`"
        )
    return found[-1] / "public_suffix_list.dat"


@cache  # keyed by the file, so another STD_DATA_DIR or a newer release gets its own extractor
def _extractor(psl: Path) -> tldextract.TLDExtract:
    # The list is a local file: no cache directory, no bundled snapshot, no network (02 §1.1).
    return tldextract.TLDExtract(
        suffix_list_urls=(psl.as_uri(),), cache_dir=None, fallback_to_snapshot=False
    )


def registered_domain(url: str) -> str:
    """The registered domain of a URL by the PSL release on disk (`example.co.uk` for
    `https://www.example.co.uk/x`); "" when the host has no public suffix."""
    return _extractor(psl_file()).extract_str(url).top_domain_under_public_suffix
