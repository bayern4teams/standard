"""Readers shared by the loaders of `refdata/loaders/` (10-phase-0.md P0-S07).

A loader is `parse(folder) -> Parsed` (see `refdata/stage.py`): it reads the files of one release
folder and returns ConceptRecords and crosswalk rows. It does not touch the database.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from pathlib import Path
from typing import Any


class LoaderError(Exception):
    """A file that does not look the way the plan says. The message says how to fix it (J11); the
    load rejects the release with this message in `counts.errors`."""


def read_text(path: Path, encoding: str) -> str:
    try:
        return path.read_bytes().decode(encoding)
    except FileNotFoundError:
        raise LoaderError(
            f"{path.name} is missing from the release. Fix: run `std refdata fetch` again or ask "
            "the owner to register the file"
        ) from None
    except UnicodeDecodeError as exc:
        raise LoaderError(
            f"{path.name} is not {encoding} text ({exc.reason}). Fix: ask the owner; the file "
            "format changed"
        ) from exc


def csv_rows(path: Path, encoding: str, header: list[str]) -> list[list[str]]:
    """Data rows of a CSV file whose first row must be `header` (the plan's "header verified").
    Blank lines are dropped. `encoding` `utf-8-sig` drops a BOM."""
    return csv_text_rows(read_text(path, encoding), path.name, header)


def csv_dicts(path: Path, encoding: str, header: list[str]) -> list[dict[str, str]]:
    """The data rows of `csv_rows` as {column: value}."""
    return [dict(zip(header, row, strict=True)) for row in csv_rows(path, encoding, header)]


def csv_text_rows(text: str, name: str, header: list[str]) -> list[list[str]]:
    reader = csv.reader(io.StringIO(text, newline=""))
    found = next(reader, [])
    if found != header:
        raise LoaderError(
            f"{name} has header {found}, not the verified {header}. Fix: stop and ask the "
            "owner; the file format changed"
        )
    rows = [row for row in reader if row]
    short = [row for row in rows if len(row) != len(header)]
    if short:
        raise LoaderError(
            f"{name} has a row with {len(short[0])} fields, not {len(header)}: {short[0][:3]}. "
            "Fix: stop and ask the owner; the file format changed"
        )
    return rows


def xlsx_rows(path: Path, sheet: str | None = None) -> list[tuple[Any, ...]]:
    """All rows of one sheet (the first when `sheet` is None) of an xlsx file, as values."""
    import openpyxl  # lazy: only the xlsx loaders need it

    if not path.is_file():
        raise LoaderError(
            f"{path.name} is missing from the release. Fix: run `std refdata fetch` again or ask "
            "the owner to register the file"
        )
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet is not None and sheet not in wb.sheetnames:
            raise LoaderError(
                f"{path.name} has no sheet {sheet!r} (it has {wb.sheetnames}). Fix: stop and ask "
                "the owner; the file format changed"
            )
        ws = wb[sheet] if sheet is not None else wb.worksheets[0]
        return list(ws.iter_rows(values_only=True))
    finally:
        wb.close()


def columns(header: Sequence[Any], file: str, *texts: str) -> list[int]:
    """Indexes of the header cells named by `texts`, found by header text (whitespace collapsed,
    case kept); a text ending in `*` matches the start of a header. The plan detects columns by
    header text; a missing or repeated column means the file changed."""
    squashed = [" ".join(str(cell or "").split()) for cell in header]
    found = []
    for text in texts:
        prefix = text.endswith("*")
        want = text.removesuffix("*")
        hits = [i for i, h in enumerate(squashed) if (h.startswith(want) if prefix else h == want)]
        if len(hits) != 1:
            raise LoaderError(
                f"{file} has {len(hits)} columns headed {want!r}, not 1. Fix: stop and ask the "
                "owner; the file format changed"
            )
        found.append(hits[0])
    return found


def code_text(value: Any, width: int = 0) -> str:
    """A code cell as text. A workbook may store a code as a number and lose its leading zeros;
    `width` restores them."""
    return str(value).strip().zfill(width)
