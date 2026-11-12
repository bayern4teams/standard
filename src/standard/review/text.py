"""Texts sent to Argilla: cut to a fixed length, then HTML-escaped (20-phase-1.md P1-S13, #105)."""

from __future__ import annotations

import html

MAX_CHARS = 2000


def prepare(text: str) -> tuple[str, int | None]:
    """Cut `text` to MAX_CHARS, then `html.escape(.., quote=True)`; also the full length of a
    cut text (None when it was not cut), which the caller notes in the record's metadata.
    Escaping comes last so that an entity is never cut in half."""
    full = len(text)
    return html.escape(text[:MAX_CHARS], quote=True), (full if full > MAX_CHARS else None)
