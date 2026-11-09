"""Multi-value splitting of one cell (P1-S02; design.md D9, D15; owner answer P1-Q1 (b))."""

from __future__ import annotations

import json


def split_cell(raw: str, value_format: str, delimiter: str | None = None) -> list[str] | None:
    """The parts of one cell, in order; `None` when the cell is `unclear` (D9, it has no parts).

    - `json_array`: `json.loads`; a list of strings and integers splits (an integer's text is `str`
      of it). Invalid JSON, a nested list, an object, a float, null or a bool: unclear (P1-Q1 (b)).
    - `delimited`: split on the confirmed delimiter, strip each part, drop empty parts.
    - `atomic`, `native_array`: not split (an array is already expanded by the stream query).
    """
    if value_format == "json_array":
        return _json_parts(raw)
    if value_format == "delimited":
        if not delimiter:
            raise ValueError("delimited cell without a delimiter: confirm the binding's delimiter")
        return [p for p in (part.strip() for part in raw.split(delimiter)) if p]
    return [raw]


def _json_parts(raw: str) -> list[str] | None:
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):  # invalid JSON, an integer over the digit limit, depth
        return None
    if not isinstance(data, list):
        return None
    parts: list[str] = []
    for item in data:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, int) and not isinstance(item, bool):
            parts.append(str(item))
        else:
            return None
    return parts
