"""GLEIF entity legal form (ELF, ISO 20275) loader (10-phase-0.md P0-S09). The rows are reference
data for organization-name normalization, not entities: `parse` returns no concepts, only
`Parsed.legal_forms`, which the release activation writes into `ref.legal_form`."""

from __future__ import annotations

from pathlib import Path

from standard.refdata.loaders import LoaderError, csv_dicts
from standard.refdata.stage import Parsed

# The header verified 2026-10-20.
HEADER = [
    "ELF Code",
    "Country of formation",
    "Country Code (ISO 3166-1)",
    "Jurisdiction of formation",
    "Country sub-division code (ISO 3166-2)",
    "Entity Legal Form name Local name",
    "Language",
    "Language Code (ISO 639-1)",
    "Entity Legal Form name Transliterated name (per ISO 01-140-10)",
    "Abbreviations Local language",
    "Abbreviations transliterated",
    "Date created YYYY-MM-DD (ISO 8601)",
    "ELF Status ACTV/INAC",
    "Modification",
    "Modification date YYYY-MM-DD (ISO 8601)",
    "Reason",
]
STATUS = {"ACTV": "active", "INAC": "inactive"}


def parse(folder: Path) -> Parsed:
    files = sorted(folder.glob("*.csv"))
    if len(files) != 1:
        raise LoaderError(
            f"{folder.name} must hold one ELF code list CSV, it has {[f.name for f in files]}. "
            "Fix: run `std refdata fetch` again or ask the owner to register the file"
        )
    forms = []
    for row in csv_dicts(files[0], "utf-8-sig", HEADER):
        code = row["ELF Code"].strip()
        status = STATUS.get(row["ELF Status ACTV/INAC"].strip())
        if not code or status is None:
            raise LoaderError(
                f"{files[0].name} has ELF code {code!r} with status "
                f"{row['ELF Status ACTV/INAC']!r}, not ACTV or INAC. Fix: stop and ask the owner; "
                "the file format changed"
            )
        abbreviations = list(
            dict.fromkeys(  # both columns merged, a repeated value once
                a.strip()
                for a in (row["Abbreviations Local language"], row["Abbreviations transliterated"])
                if a.strip()
            )
        )
        forms.append(
            (
                code,
                row["Country Code (ISO 3166-1)"].strip() or None,
                row["Language Code (ISO 639-1)"].strip() or None,
                row["Entity Legal Form name Local name"].strip() or None,
                row["Entity Legal Form name Transliterated name (per ISO 01-140-10)"].strip()
                or None,
                abbreviations or None,
                status,
            )
        )
    # Not concepts: the rows are counted as excluded, as the PSL load does.
    return Parsed(
        records=[],
        crosswalks=[],
        rows=len(forms),
        expected=0,
        excluded=len(forms),
        legal_forms=forms,
        counts={"legal_forms": len(forms)},
    )


PARSERS = {"gleif_elf": parse}
