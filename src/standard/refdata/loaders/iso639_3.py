"""ISO 639-3 loader (10-phase-0.md P0-S11, ISO 639-3 rules).

ponytail: the name-index file and the retirements table are not loaded; handoff 02 has not
verified their URLs (#212). Add them here when it does.
"""

from __future__ import annotations

from pathlib import Path

from standard.refdata.loaders import LoaderError, read_text
from standard.refdata.stage import ConceptRecord, Name, Parsed

FILE = "iso-639-3.tab"
HEADER = ["Id", "Part2b", "Part2t", "Part1", "Scope", "Language_Type", "Ref_Name", "Comment"]
CODES = ("Id", "Part2b", "Part2t", "Part1")


def parse(folder: Path) -> Parsed:
    # A tab file without quoting (SIL's code table), so a plain split is the format.
    lines = [ln.rstrip("\r") for ln in read_text(folder / FILE, "utf-8-sig").split("\n")]
    if lines[0].split("\t") != HEADER:
        raise LoaderError(
            f"{FILE} has header {lines[0].split(chr(9))}, not the verified {HEADER}. Fix: stop "
            "and ask the owner; the file format changed"
        )
    records: list[ConceptRecord] = []
    for line in filter(None, lines[1:]):
        row = line.split("\t")
        if len(row) != len(HEADER):
            raise LoaderError(
                f"{FILE} has a row with {len(row)} fields, not {len(HEADER)}: {row[:3]}. Fix: "
                "stop and ask the owner; the file format changed"
            )
        fields = dict(zip(HEADER, row, strict=True))
        codes = dict.fromkeys(
            fields[c] for c in CODES if fields[c].strip()
        )  # `deu` is Id and Part2t
        records.append(
            ConceptRecord(
                authority="iso639_3",
                external_id=fields["Id"],
                concept_type="iso639_3_language",
                names=[Name(text=fields["Ref_Name"], lang="en", kind="iso639_ref_name")]
                + [Name(text=c, kind="iso639_code") for c in codes],
            )
        )
    return Parsed(records=records, crosswalks=[], rows=len(records), expected=len(records))


PARSERS = {"iso639_3": parse}
