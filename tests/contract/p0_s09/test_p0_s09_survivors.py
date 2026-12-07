"""P0-S09 extra tests T96-T98: the three survivor classes red-team round 2 PROVED mutation-
NON-equivalent (`evidence/P0-S09/REDTEAM.md` ## Round 2, rows R2B-01/R2B-03/R2B-04; hand-executed
mutant probes in `evidence/P0-S09/redteam/test_rt2b_p0s09.py`): a lei2 header missing ONE name
group parses green under `x_records__mutmut_92` (R2B-01), `x_csv_rows__mutmut_28/_31` silently
rewrite a CRLF inside a quoted value to LF (R2B-03), and `x_record__mutmut_49/_51` crash on a ROR
first location without `geonames_details` where the loader contract returns the record (R2B-04).
T90-T95 miss each of them by one input shape (one group present, no newline inside a value, the
key always present). In-process like the `test_p0_s09_mutants.py` precedents; expected values come
from the plan (10-phase-0.md P0-S09) and this test's own inputs, never from loader behaviour (L2).
`standard.*` is imported inside the test bodies (03 §2).
"""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

# Column texts of the golden copy / ELF list (names copied from the plan, not the code).
OTHER = "Entity.OtherEntityNames.OtherEntityName"
TRANSLIT = "Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName"
RR_HEADER = [
    "Relationship.RelationshipType",
    "Relationship.RelationshipStatus",
    "Relationship.StartNode.NodeID",
    "Relationship.EndNode.NodeID",
]
LEI2_HEADER = [
    "LEI",
    "Entity.LegalName",
    "Entity.LegalName.xmllang",
    f"{OTHER}.1",
    f"{OTHER}.1.xmllang",
    f"{OTHER}.1.type",
    f"{TRANSLIT}.1",
    f"{TRANSLIT}.1.type",
    "Entity.LegalAddress.Country",
    "Entity.LegalForm.EntityLegalFormCode",
    "Entity.EntityStatus",
    "Registration.RegistrationStatus",
]
ELF_HEADER = [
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


# --------------------------------------------------------------------------- builders (own)


def _csv_bytes(header: list[str], rows: list[list[str]]) -> bytes:
    """A CSV member as the golden-copy files have it: every field quoted, CRLF line endings
    (a value that itself holds a newline stays quoted, byte-faithful)."""
    buf = io.StringIO(newline="")
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _gleif_folder(folder: Path, lei2: bytes, rr: bytes) -> Path:
    """The two golden-copy zips of one GLEIF release folder (one CSV member each)."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in (
        ("2026-11-08-gleif-goldencopy-lei2-golden-copy.csv.zip", lei2),
        ("2026-11-08-gleif-goldencopy-rr-golden-copy.csv.zip", rr),
    ):
        with zipfile.ZipFile(folder / name, "w") as zf:
            zf.writestr(name.removesuffix(".zip"), text)
    return folder


def _lei2_row(legal: tuple[str, str] = ("N", "en")) -> list[str]:
    return [
        "C1", legal[0], legal[1],  # LEI, legal name, lang
        "O", "en", "LEGAL_NAME_ROMANIZED",  # OtherEntityName.1 group
        "T", "LATN",  # Transliterated group
        "DE", "A000", "ACTIVE", "ISSUED",
    ]  # fmt: skip


def _load_gleif(folder: Path) -> list:
    from standard.refdata.loaders.gleif import parse

    parsed = parse(folder)
    records = list(parsed.stream or [])
    assert parsed.rows == parsed.expected == len(records)
    return records


def _ror_raw(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "id": "https://ror.org/0abcd1234",
        "names": [{"value": "N", "types": ["ror_display"], "lang": "en"}],
        "status": "active",
        "locations": [],
        "links": [],
        "external_ids": [],
        "relationships": [],
    }
    return {**raw, **overrides}


# ----------------------------------------------------------- T96 (R2B-01) one missing name group


def test_P0_S09_T96_gleif_refuses_a_lei2_missing_one_name_group(tmp_path: Path) -> None:
    """A lei2 with the OtherEntityName columns but NO Transliterated columns (and the mirror
    case) is a format break the loader refuses (plan P0-S09: the name groups are verified, a
    missing one means the file changed). `x_records__mutmut_92` (`or` -> `and`) parses such a
    file green with no transliterated names — survivor proven non-equivalent at R2B-01."""
    from standard.refdata.loaders import LoaderError

    rr = _csv_bytes(RR_HEADER, [])
    values = _lei2_row()
    for missing in (OTHER, TRANSLIT):
        header = [c for c in LEI2_HEADER if not c.startswith(missing)]
        folder = _gleif_folder(
            tmp_path / f"no-{missing.rsplit('.', 1)[-1].lower()}",
            _csv_bytes(header, [[values[LEI2_HEADER.index(c)] for c in header]]),
            rr,
        )
        with pytest.raises(
            LoaderError,
            match=r"lei2 has no OtherEntityName or TransliteratedOtherEntityName columns"
            r"\. Fix: stop and ask the owner",
        ):
            _load_gleif(folder)
    # positive control: the complete header builds its records (refusal is not unconditional)
    full = _gleif_folder(tmp_path / "full", _csv_bytes(LEI2_HEADER, [values]), rr)
    assert len(_load_gleif(full)) == 1


# ------------------------------------------------------- T97 (R2B-03) embedded CRLF stays intact


def test_P0_S09_T97_quoted_crlf_inside_values_is_preserved(tmp_path: Path) -> None:
    """A quoted GLEIF legal name (and a quoted ELF local name) holding an embedded CRLF is
    stored byte-faithful — the plan's loader reads the CSV text as it is. Survivors
    `x_csv_rows__mutmut_28/_31` (`newline=""` -> `None`/dropped) rewrite such a value to LF
    silently; R2B-03 proved the rewrite, so the loader contract is preservation (02 §2: the
    loader does not rewrite the publisher's text)."""
    from standard.refdata.loaders.elf import parse as elf_parse
    from standard.refdata.loaders.gleif import parse as gleif_parse

    folder = _gleif_folder(
        tmp_path / "crlf-name",
        _csv_bytes(LEI2_HEADER, [_lei2_row(legal=("Line1\r\nLine2", "en"))]),
        _csv_bytes(RR_HEADER, []),
    )
    records = gleif_parse(folder)
    name0 = next(iter(records.stream or [])).names[0]
    assert name0.kind == "gleif_legal"
    assert name0.text == "Line1\r\nLine2"  # the CRLF inside the quotes is kept, not rewritten

    elf_folder = tmp_path / "elf"
    elf_folder.mkdir()
    elf_row = ["F1", "", "", "", "", "Local\r\nName", "", "", "", "", "", "", "ACTV", "", "", ""]
    (elf_folder / "GLEIF elf.csv").write_bytes(_csv_bytes(ELF_HEADER, [elf_row]))
    parsed = elf_parse(elf_folder)
    assert parsed.legal_forms is not None
    assert parsed.legal_forms[0][3] == "Local\r\nName"  # same rule on the ELF csv path


# ------------------------------------------- T98 (R2B-04) first location without geonames_details


def test_P0_S09_T98_ror_first_location_without_geonames_details_yields_no_country() -> None:
    """The loader contract for a ROR first location WITHOUT the `geonames_details` key (or with
    an empty one) is the documented default — no crash, no `country` attribute, the rest of the
    record as usual (plan P0-S09: the FIRST location only, even when it holds no country, so a
    later location's code is not taken). Survivors `x_record__mutmut_49/_51` (default `{}` ->
    `None`) crash with AttributeError here — proven non-equivalent at R2B-04. `links` is empty,
    so the PSL seam is not reached (T90 holds the domain rule)."""
    from standard.refdata.loaders.ror import record

    missing_key = record(
        _ror_raw(
            locations=[
                {"geocountry": "US", "note": "no geonames_details key here"},
                {"geonames_details": {"country_code": "FR"}},
            ]
        )
    )
    assert missing_key.external_id == "https://ror.org/0abcd1234"
    assert [(n.text, n.kind) for n in missing_key.names] == [("N", "ror_display")]
    assert dict(missing_key.attributes) == {}  # first location only: FR is not taken, no crash

    empty_details = record(
        _ror_raw(
            locations=[
                {"geonames_details": {}},
                {"geonames_details": {"country_code": "FR"}},
            ]
        )
    )
    assert dict(empty_details.attributes) == {}

    with_country = record(_ror_raw(locations=[{"geonames_details": {"country_code": "US"}}]))
    assert dict(with_country.attributes) == {"country": "US"}
