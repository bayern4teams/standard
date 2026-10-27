"""Writers of tiny release files for the unit tests of the P0-S07 loaders and staging.

Each writer makes a file in the real format of its source (10-phase-0.md P0-S07) with the few rows
a test needs, so the expected result can be worked out by hand from the rows. `write_release`
makes a complete folder with `SHA256SUMS` and `MANIFEST.json` as `std refdata fetch` writes them.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openpyxl


def csv_text(header: list[str], rows: list[list[str]]) -> str:
    def q(v: str) -> str:
        return '"' + v.replace('"', '""') + '"'

    return "\r\n".join(",".join(q(v) for v in r) for r in [header, *rows]) + "\r\n"


def xlsx_bytes(sheets: dict[str, list[list[Any]]]) -> bytes:
    wb = openpyxl.Workbook()
    first = True
    for title, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet()
        assert ws is not None
        first = False
        ws.title = title
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def zip_bytes(members: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)
    return buf.getvalue()


def sdmx_bytes(codes: list[tuple[str | None, list[tuple[str, str]]]]) -> bytes:
    """An SDMX 2.1 codelist: (id, [(lang, name)]) per code; an id of None leaves the id out."""
    body = "".join(
        ("<s:Code>" if cid is None else f'<s:Code id="{cid}">')
        + "".join(f'<c:Name xml:lang="{lang}">{text}</c:Name>' for lang, text in names)
        + "</s:Code>"
        for cid, names in codes
    )
    return (
        "<?xml version='1.0' encoding='UTF-8'?>"
        '<m:Structure xmlns:m="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/message" '
        'xmlns:s="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure" '
        'xmlns:c="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common">'
        f'<m:Structures><s:Codelists><s:Codelist id="X">{body}</s:Codelist></s:Codelists>'
        "</m:Structures></m:Structure>"
    ).encode()


def write_release(
    data_dir: Path, source: str, version: str, files: dict[str, bytes], *, sums: bool = True
) -> Path:
    """data_dir/releases/<source>/<version>/ with the files, SHA256SUMS and MANIFEST.json."""
    folder = data_dir / "releases" / source / version
    folder.mkdir(parents=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    entries = [
        {"name": n, "bytes": len(c), "sha256": hashlib.sha256(c).hexdigest()}
        for n, c in sorted(files.items())
    ]
    manifest = {
        "source": source,
        "version": version,
        "files": entries,
        "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "license": "unit test data",
        "attribution": "none",
    }
    (folder / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    if sums:
        lines = "".join(f"{e['sha256']}  {e['name']}\n" for e in entries)
        (folder / "SHA256SUMS").write_text(lines, encoding="utf-8")
    return folder


# --------------------------------------------------------------------------- per source

ISCO_HEADER = [
    "ISCO_version", "major", "major_label", "sub_major", "sub_major_label",
    "minor", "minor_label", "unit", "description",
]  # fmt: skip
ISIC4_FILE = "ISIC_Rev_4_english_structure.Txt"
ISIC5_FILE = "ISIC_Rev_5_english_structure.csv"
ISIC5_NOTES = "ISIC5_Exp_Notes_19_Aug_2026.xlsx"
CORRESPONDENCE = "ISIC_Rev4_to_ISIC_Rev5_Correspondence_Table-17Jan2025.xlsx"
CORRESPONDENCE_HEADER = [
    "ISIC Rev. 4 Code including Section", "ISIC Rev. 4 Code", "ISIC Rev. 4 Title",
    "ISIC Rev. 5 Code including Section", "ISIC Rev. 5 Code", "ISIC Rev. 5 Title",
    "Type of change in GSIM (blank means no change)", "Description of Change",
]  # fmt: skip
NOTES_HEADER = [
    "ISIC Rev 5 Code (with Section)", "ISIC Rev 5 Code", "ISIC Rev 5 Title",
    "ISIC Rev 5 Introductory Text", "ISIC Rev 5 Includes", "ISIC Rev 5 Includes Also",
    "ISIC Rev 5 Excludes",
]  # fmt: skip


def isic4_files(structure: list[tuple[str, str]]) -> dict[str, bytes]:
    """An isic4 release's files: the structure and empty NACE tables."""
    return {
        ISIC4_FILE: csv_text(["Code", "Description"], [list(r) for r in structure]).encode(
            "cp1252"
        ),
        "ISIC4_NACE2.zip": zip_bytes(
            {"ISIC4_NACE2.txt": csv_text(["ISIC4code", "ISIC4part", "NACE2code", "NACE2part"], [])}
        ),
        "NACE2_ISIC4.zip": zip_bytes(
            {"NACE2_ISIC4.txt": csv_text(["NACE2code", "NACE2part", "ISIC4code", "ISIC4part"], [])}
        ),
    }


def isic5_files(structure: list[tuple[str, str]], pairs: list[tuple[Any, Any]]) -> dict[str, bytes]:
    """An isic5 release's files: the structure, empty notes and the Rev.4 -> Rev.5 pairs."""
    rows = [["", a, "t", "", b, "t", "", ""] for a, b in pairs]
    return {
        ISIC5_FILE: csv_text(
            ["ISIC Rev 5 Code", "ISIC Rev 5 Title"], [list(r) for r in structure]
        ).encode("cp1252"),
        ISIC5_NOTES: xlsx_bytes({"ISIC5": [NOTES_HEADER]}),
        CORRESPONDENCE: xlsx_bytes({"ISIC4-5": [CORRESPONDENCE_HEADER, *rows]}),
    }


CIP_HEADER = [
    "CIPFamily", "CIPCode", "Action", "TextChange", "CIPTitle", "CIPDefinition",
    "CrossReferences", "Examples",
]  # fmt: skip
CIP_FILE = "CIPCode2020.csv"
CIP_CROSSWALK = "CIP2020_SOC2018_Crosswalk.xlsx"
CIP_SHEET = "CIP-SOC"


def cip_files(rows: list[list[str]], pairs: list[list[str]] | None = None) -> dict[str, bytes]:
    def q(v: str) -> str:
        return '"' + v + '"'

    lines = [",".join(q(h) for h in CIP_HEADER)]
    for fam, code, action, title, definition in rows:
        lines.append(f'="{fam}",="{code}",{q(action)},no,{q(title)},{q(definition)},"",""')
    head = ["CIP2020Code", "CIP2020Title", "SOC2018Code", "SOC2018Title"]
    return {
        CIP_FILE: ("\r\n".join(lines) + "\r\n").encode("utf-8"),
        CIP_CROSSWALK: xlsx_bytes({"File Guide": [["a", "b"]], CIP_SHEET: [head, *(pairs or [])]}),
    }
