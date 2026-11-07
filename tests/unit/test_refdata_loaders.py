"""Unit tests of the P0-S07 loaders (`standard.refdata.loaders`) on tiny files written in the real
formats (`release_files.py`). Every expectation is worked out by hand from the rows of the test
(AGENTS.md L2); the contract tests T01-T05 run the same loaders on the real releases. Error
messages are compared whole: they carry the fix (J11)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from release_files import (
    CORRESPONDENCE,
    CORRESPONDENCE_HEADER,
    ISCO_HEADER,
    ISIC5_NOTES,
    NOTES_HEADER,
    cip_files,
    csv_text,
    isic4_files,
    isic5_files,
    sdmx_bytes,
    xlsx_bytes,
    zip_bytes,
)

from standard.refdata.loaders import (
    LoaderError,
    cip,
    code_text,
    columns,
    csv_rows,
    isced,
    iscedf,
    isco,
    isic,
    naics,
    xlsx_rows,
)
from standard.refdata.stage import ConceptRecord, XRow

ASK = "Fix: stop and ask the owner; the file format changed"


def put(folder: Path, files: dict[str, bytes]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    return folder


def by_id(records: list[ConceptRecord]) -> dict[str, ConceptRecord]:
    return {r.external_id: r for r in records}


def names(record: ConceptRecord, kind: str) -> list[str]:
    return [n.text for n in record.names if n.kind == kind]


def error(call: Callable[..., Any], *args: Any) -> str:
    """The whole message of the LoaderError that `call(*args)` raises."""
    with pytest.raises(LoaderError) as excinfo:
        call(*args)
    return str(excinfo.value)


def missing_column(file: str, text: str) -> str:
    return f"{file} has 0 columns headed {text!r}, not 1. {ASK}"


# --------------------------------------------------------------------------- shared readers


def test_csv_rows_checks_the_header_and_the_field_count(tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    path.write_text(csv_text(["a", "b"], [["1", "2"], ["3", "4"]]), encoding="utf-8")
    assert csv_rows(path, "utf-8", ["a", "b"]) == [["1", "2"], ["3", "4"]]
    assert error(csv_rows, path, "utf-8", ["a", "c"]) == (
        f"a.csv has header ['a', 'b'], not the verified ['a', 'c']. {ASK}"
    )
    path.write_text('"a","b"\r\n"1"\r\n', encoding="utf-8")
    assert error(csv_rows, path, "utf-8", ["a", "b"]) == (
        f"a.csv has a row with 1 fields, not 2: ['1']. {ASK}"
    )


def test_csv_rows_names_a_missing_file_and_a_wrong_encoding(tmp_path: Path) -> None:
    assert error(csv_rows, tmp_path / "missing.csv", "utf-8", ["a"]) == (
        "missing.csv is missing from the release. Fix: run `std refdata fetch` again or ask "
        "the owner to register the file"
    )
    (tmp_path / "bad.csv").write_bytes(b'"a"\r\n\x92\r\n')
    assert error(csv_rows, tmp_path / "bad.csv", "utf-8", ["a"]) == (
        "bad.csv is not utf-8 text (invalid start byte). Fix: ask the owner; the file format "
        "changed"
    )


def test_xlsx_rows_reads_a_named_sheet_and_names_what_is_missing(tmp_path: Path) -> None:
    path = tmp_path / "w.xlsx"
    path.write_bytes(xlsx_bytes({"One": [["x", 1]], "Two": [["y", 2]]}))
    assert xlsx_rows(path) == [("x", 1)]
    assert xlsx_rows(path, "Two") == [("y", 2)]
    assert error(xlsx_rows, path, "Three") == (
        f"w.xlsx has no sheet 'Three' (it has ['One', 'Two']). {ASK}"
    )
    assert error(xlsx_rows, tmp_path / "gone.xlsx") == (
        "gone.xlsx is missing from the release. Fix: run `std refdata fetch` again or ask the "
        "owner to register the file"
    )


def test_columns_find_header_text_with_collapsed_whitespace_and_case_kept() -> None:
    header = ("Code including Section", "Code", "2017\nNAICS\nUS  ", "Notes:  more text", None)
    assert columns(header, "f", "Code") == [1]
    assert columns(header, "f", "2017 NAICS US", "Code") == [2, 1]
    assert columns(header, "f", "Notes*", "Code including*") == [3, 0]
    assert error(columns, header, "f.xlsx", "code") == missing_column("f.xlsx", "code")
    assert error(columns, header, "f.xlsx", "Code", "Notes") == missing_column("f.xlsx", "Notes")
    assert error(columns, header, "f.xlsx", "Code*") == (
        f"f.xlsx has 2 columns headed 'Code', not 1. {ASK}"
    )


def test_code_text_restores_leading_zeros() -> None:
    assert code_text(111, 4) == "0111"
    assert code_text(" 4330\n\n", 4) == "4330"
    assert code_text(31) == "31"
    assert code_text(12, 3) == "012"


# --------------------------------------------------------------------------- ISCO-08


def isco_file(rows: list[list[str]]) -> bytes:
    return csv_text(ISCO_HEADER, rows).encode("cp1252")


def test_isco_levels_parents_zero_restore_and_other_versions(tmp_path: Path) -> None:
    head = ["ISCO-08", "1", "Managers", "11", "Chief", "111", "Legislators"]
    rows = [
        [*head, "1111", "Legislators"],
        [*head, "1112", "Senior Officials"],
        ["ISCO-08", "0", "Armed Forces", "1", "Commissioned", "11", "Officers", "110", "Corps’"],
        ["ISCO-88", "1", "Old", "11", "Old", "111", "Old", "1111", "Old"],
    ]
    parsed = isco.parse(put(tmp_path, {isco.FILE: isco_file(rows)}))
    found = by_id(parsed.records)
    assert sorted(found) == sorted(["1", "11", "111", "1111", "1112", "0", "01", "011", "0110"])
    assert {k: v.parents for k, v in found.items()} == {
        "1": [], "11": ["1"], "111": ["11"], "1111": ["111"], "1112": ["111"],
        "0": [], "01": ["0"], "011": ["01"], "0110": ["011"],
    }  # fmt: skip
    assert {r.authority for r in parsed.records} == {"isco08"}
    assert found["1111"].concept_type == "isco_group"
    assert [(n.text, n.lang, n.kind) for n in found["1111"].names] == [
        ("Legislators", "en", "isco_title"),
        ("1111", None, "isco_code"),
    ]
    assert names(found["0110"], "isco_title") == ["Corps’"]  # cp1252 byte 0x92
    assert names(found["01"], "isco_title") == ["Commissioned"]
    assert (parsed.rows, parsed.excluded, parsed.expected) == (4, 1, 9)
    assert parsed.crosswalks == []


def test_isco_rejects_another_header(tmp_path: Path) -> None:
    bad = csv_text(["ISCO_version", "major"], [["ISCO-08", "1"]]).encode("cp1252")
    assert error(isco.parse, put(tmp_path, {isco.FILE: bad})).startswith(
        "ISCO-08 EN.csv has header ['ISCO_version', 'major'], not the verified"
    )


# --------------------------------------------------------------------------- ISIC


STRUCTURE = [
    ("A", "Agriculture"), ("01", "Crop"), ("011", "Non-perennial"), ("0111", "Cereals"),
    ("B", "Mining"), ("05", "Coal"), ("051", "Hard coal"), ("0510", "Mining of hard coal"),
]  # fmt: skip


def test_isic4_parents_follow_the_code_and_the_section_order(tmp_path: Path) -> None:
    parsed = isic.parse_isic4(put(tmp_path, isic4_files(STRUCTURE)))
    found = by_id(parsed.records)
    assert {k: v.parents for k, v in found.items()} == {
        "A": [], "01": ["A"], "011": ["01"], "0111": ["011"],
        "B": [], "05": ["B"], "051": ["05"], "0510": ["051"],
    }  # fmt: skip
    assert {r.authority for r in parsed.records} == {"isic4"}
    assert found["05"].concept_type == "isic4_code"
    assert [(n.text, n.lang, n.kind) for n in found["05"].names] == [
        ("Coal", "en", "isic_title"),
        ("05", None, "isic_code"),
    ]
    assert (parsed.rows, parsed.expected, parsed.excluded) == (8, 8, 0)
    assert parsed.crosswalks == []  # the NACE tables are empty


def test_isic_division_before_any_section_is_an_error(tmp_path: Path) -> None:
    folder = put(tmp_path, isic4_files([("01", "Crop")]))
    assert error(isic.parse_isic4, folder) == (
        "division 01 has no section letter above it. Fix: stop and ask the owner; the file "
        "order changed"
    )


def test_isic4_nace_tables_are_crosswalk_rows_in_both_directions(tmp_path: Path) -> None:
    files = isic4_files(STRUCTURE)
    head1 = ["ISIC4code", "ISIC4part", "NACE2code", "NACE2part"]
    head2 = ["NACE2code", "NACE2part", "ISIC4code", "ISIC4part"]
    files["ISIC4_NACE2.zip"] = zip_bytes(
        {
            "ISIC4_NACE2.txt": csv_text(
                head1, [["011", "0", "01.1", "0"], ["011", "0", "01.1", "0"]]
            ),
            "Change history.txt": "note",
        }
    )
    files["NACE2_ISIC4.zip"] = zip_bytes(
        {"NACE2_ISIC4.txt": csv_text(head2, [["01.1", "0", "011", "0"], ["01.2", "1", "012", "1"]])}
    )
    parsed = isic.parse_isic4(put(tmp_path, files))
    assert parsed.crosswalks == [
        XRow("isic4_nace2", "isic4", "011", "nace2", "01.1"),
        XRow("nace2_isic4", "nace2", "01.1", "isic4", "011"),
        XRow("nace2_isic4", "nace2", "01.2", "isic4", "012"),
    ]


def test_isic4_nace_zip_problems_name_the_fix(tmp_path: Path) -> None:
    files = isic4_files(STRUCTURE)
    files["ISIC4_NACE2.zip"] = zip_bytes({"other.txt": ""})
    assert error(isic.parse_isic4, put(tmp_path / "a", files)) == (
        "ISIC4_NACE2.zip is missing or has no ISIC4_NACE2.txt (KeyError). Fix: run "
        "`std refdata fetch` again"
    )
    files["ISIC4_NACE2.zip"] = b"not a zip"
    assert error(isic.parse_isic4, put(tmp_path / "b", files)) == (
        "ISIC4_NACE2.zip is missing or has no ISIC4_NACE2.txt (BadZipFile). Fix: run "
        "`std refdata fetch` again"
    )
    files["ISIC4_NACE2.zip"] = zip_bytes({"ISIC4_NACE2.txt": csv_text(["wrong"], [])})
    assert error(isic.parse_isic4, put(tmp_path / "c", files)).startswith(
        "ISIC4_NACE2.txt has header ['wrong'], not the verified"
    )
    files["ISIC4_NACE2.zip"] = zip_bytes({"ISIC4_NACE2.txt": ""})
    assert error(isic.parse_isic4, put(tmp_path / "d", files)).startswith(
        "ISIC4_NACE2.txt has header [], not the verified"
    )


def test_isic5_notes_and_correspondence_pairs(tmp_path: Path) -> None:
    pairs = [("0111", "0111"), (112, 4790), ("0111", "0111"), ("0510", 510)]
    files = isic5_files(STRUCTURE, pairs)
    files[ISIC5_NOTES] = xlsx_bytes(
        {
            "Notes": [["Notes:"], ["unrelated"]],
            "ISIC5": [
                NOTES_HEADER,
                ["A", "", "Agriculture", None, "includes A_x000D_", None, "excludes A"],
                ["Z99", "Z", "Not in the structure", None, "ignored", None, None],
                ["A01", "A", "Crop", None, None, "also", None],
                ["B05", "B", "Coal", None, "includes 05", None, None],
            ],
        }
    )
    rows = [[None] * 8, [" "] * 8]  # empty rows are skipped
    files[CORRESPONDENCE] = xlsx_bytes(
        {
            "ISIC4-5": [
                CORRESPONDENCE_HEADER,
                *rows[:1],
                *[["", a, "t", "", b, "t", "", ""] for a, b in pairs],
                *rows[1:],
            ]
        }
    )
    parsed = isic.parse_isic5(put(tmp_path, files))
    found = by_id(parsed.records)
    assert found["A"].attributes == {"notes_includes": "includes A", "notes_excludes": "excludes A"}
    assert found["01"].attributes == {}  # "Includes Also" is not a stored note
    assert found["05"].attributes == {"notes_includes": "includes 05"}
    assert found["0111"].attributes == {}
    assert {r.authority for r in parsed.records} == {"isic5"}
    assert found["0111"].concept_type == "isic5_code"
    assert (parsed.rows, parsed.expected, parsed.excluded) == (8, 8, 0)
    # int cells get their leading zeros back; the repeated pair is one row
    assert parsed.crosswalks == [
        XRow("isic4_isic5", "isic4", "0111", "isic5", "0111"),
        XRow("isic4_isic5", "isic4", "0112", "isic5", "4790"),
        XRow("isic4_isic5", "isic4", "0510", "isic5", "0510"),
    ]


def test_isic5_workbook_columns_are_found_by_header_text(tmp_path: Path) -> None:
    for i, text in enumerate(["ISIC Rev. 4 Code", "ISIC Rev. 5 Code"]):
        header = [h for h in CORRESPONDENCE_HEADER if h != text]
        files = isic5_files(STRUCTURE, [])
        files[CORRESPONDENCE] = xlsx_bytes({"s": [header]})
        assert error(isic.parse_isic5, put(tmp_path / f"c{i}", files)) == missing_column(
            CORRESPONDENCE, text
        )
    for i, text in enumerate(
        ["ISIC Rev 5 Code (with Section)", "ISIC Rev 5 Includes", "ISIC Rev 5 Excludes"]
    ):
        header = [h for h in NOTES_HEADER if h != text]
        files = isic5_files(STRUCTURE, [])
        files[ISIC5_NOTES] = xlsx_bytes({"ISIC5": [header]})
        assert error(isic.parse_isic5, put(tmp_path / f"n{i}", files)) == missing_column(
            ISIC5_NOTES, text
        )


# --------------------------------------------------------------------------- CIP


CIP_ROWS = [
    ["01", "01", "No substantive changes", "Agriculture.", "def"],
    ["01", "01.03", "New", "Plant Sciences.", "def"],
    ["01", "01.0309", "Moved from", "Viticulture.", "Moved from 01.0309 to 01.1004"],
    ["01", "01.1004", "Moved to", "Viticulture and Enology.", "full definition"],
    ["01", "01.0401", "Deleted", "Old.", "Moved from 01.0401 to 01.0309"],
]


def test_cip_unwrap_removes_only_a_complete_wrapper() -> None:
    assert cip.unwrap('="01.0000"') == "01.0000"
    assert cip.unwrap('="abc') == '="abc'
    assert cip.unwrap('abc"') == 'abc"'
    assert cip.unwrap("plain") == "plain"


def test_cip_strips_wrappers_and_one_period_and_sets_status(tmp_path: Path) -> None:
    parsed = cip.parse(put(tmp_path, cip_files(CIP_ROWS)))
    found = by_id(parsed.records)
    assert list(found) == ["01", "01.03", "01.0309", "01.1004", "01.0401"]
    assert {k: v.parents for k, v in found.items()} == {
        "01": [], "01.03": ["01"], "01.0309": ["01.03"], "01.1004": ["01.10"], "01.0401": ["01.04"],
    }  # fmt: skip
    assert {k: v.status for k, v in found.items()} == {
        "01": "active", "01.03": "active", "01.0309": "deprecated",
        "01.1004": "active", "01.0401": "deprecated",
    }  # fmt: skip
    # only a `Moved from` row gets its target (a `Deleted` row's definition may say the same words)
    assert {k: v.replaced_by for k, v in found.items() if v.replaced_by} == {"01.0309": "01.1004"}
    assert [(n.text, n.lang, n.kind) for n in found["01.1004"].names] == [
        ("Viticulture and Enology", "en", "cip_title"),
        ("01.1004", None, "cip_code"),
    ]
    assert {r.authority for r in parsed.records} == {"cip2020"}
    assert found["01.1004"].concept_type == "cip_code"
    assert (parsed.rows, parsed.expected, parsed.excluded) == (5, 5, 0)
    assert parsed.crosswalks == []


def test_cip_title_keeps_inner_periods_and_removes_only_one(tmp_path: Path) -> None:
    rows = [["01", "01", "New", " A.B.. ", "def"]]
    parsed = cip.parse(put(tmp_path, cip_files(rows)))
    assert names(parsed.records[0], "cip_title") == ["A.B."]


def test_cip_unknown_action_and_code_shape_stop_the_load(tmp_path: Path) -> None:
    assert error(
        cip.parse, put(tmp_path / "a", cip_files([["01", "01", "Renamed", "T.", "d"]]))
    ) == (
        "CIP 01 has Action 'Renamed', not one of ['Deleted', 'Moved from', 'Moved to', 'New', "
        f"'No substantive changes']. {ASK.replace('Fix: stop and ', 'Fix: stop and ')}"
    )
    assert error(cip.parse, put(tmp_path / "b", cip_files([["01", "01.0", "New", "T.", "d"]]))) == (
        "CIP code '01.0' is not NN, NN.NN or NN.NNNN. Fix: stop and ask the owner"
    )


def test_cip_soc_pairs_become_major_occupation_relations(tmp_path: Path) -> None:
    pairs = [
        [None, None, None, None],
        ["01.03", "Plants", "19-1013", "Soil"],
        [" ", " ", " ", " "],
        ["01.03", "Plants", "19-1013", "Soil"],
        ["01.03", "Plants", "19-1012", "Food"],
        ["99.9999", "NO MATCH", "13-1074", "Labor"],
        ["99.9999", "NO MATCH", "25-3031", "Tutors"],
        ["01", "Agriculture", "11-9013", "Farmers"],
    ]
    parsed = cip.parse(put(tmp_path, cip_files(CIP_ROWS, pairs)))
    found = by_id(parsed.records)
    assert [r.model_dump() for r in found["01.03"].relations] == [
        {"type": "major_occupation", "target_authority": "onet", "target_external_id": "19-1013"},
        {"type": "major_occupation", "target_authority": "onet", "target_external_id": "19-1012"},
    ]
    assert [r.target_external_id for r in found["01"].relations] == ["11-9013"]
    assert parsed.excluded == 2
    assert parsed.crosswalks == []  # never an attach: no concept_crosswalk row


def test_cip_soc_workbook_problems_name_the_fix(tmp_path: Path) -> None:
    pairs = [["07.0101", "Unknown", "19-1013", "Soil"]]
    assert error(cip.parse, put(tmp_path / "a", cip_files(CIP_ROWS, pairs))) == (
        "CIP2020_SOC2018_Crosswalk.xlsx has CIP code '07.0101' that CIPCode2020.csv lacks. Fix: "
        "stop and ask the owner; the two files disagree"
    )
    files = cip_files(CIP_ROWS)
    files[cip.CROSSWALK_FILE] = xlsx_bytes({"CIP-SOC": [["SOC2018Code", "x"]]})
    assert error(cip.parse, put(tmp_path / "d", files)) == missing_column(
        cip.CROSSWALK_FILE, "CIP2020Code"
    )
    files[cip.CROSSWALK_FILE] = xlsx_bytes({"CIP-SOC": [["CIP2020Code", "x"]]})
    assert error(cip.parse, put(tmp_path / "e", files)) == missing_column(
        cip.CROSSWALK_FILE, "SOC2018Code"
    )


# --------------------------------------------------------------------------- ISCED-F and ISCED

CODES = [
    ("TOTAL", [("en", "Total")]),
    ("F06", [("en", "ICT"), ("de", "IKT")]),
    ("F061", [("en", "Information and Communication Technologies")]),
    ("F0613", [("en", "Software")]),
    ("F0613_0614", [("en", "Combined")]),
    ("F000NFD", [("en", "Generic")]),
    ("F099", [("en", "Other not further defined")]),
    ("F0999", [("en", "Plain"), ("fr", "Simple")]),
    ("UNK", [("en", "Unknown")]),
    ("OTH", [("en", "Other")]),
    ("NSP", [("en", "Not specified")]),
    ("NRP", [("en", "No response")]),
    ("F111nfd", [("en", "x")]),
]


def test_iscedf_flags_aggregates_and_derives_parents(tmp_path: Path) -> None:
    parsed = iscedf.parse(put(tmp_path, {iscedf.FILE: sdmx_bytes(CODES)}))
    found = by_id(parsed.records)
    assert sorted(found) == ["F06", "F061", "F0613", "F0999"]
    assert {k: v.parents for k, v in found.items()} == {
        "F06": [], "F061": ["F06"], "F0613": ["F061"], "F0999": ["F099"],
    }  # fmt: skip
    assert (parsed.rows, parsed.aggregate_code, parsed.excluded, parsed.expected) == (13, 9, 9, 4)
    assert (
        len(parsed.counts["aggregate_codes"]) == 9 and "TOTAL" in parsed.counts["aggregate_codes"]
    )
    assert {r.authority for r in parsed.records} == {"iscedf2013"}
    assert parsed.crosswalks == []
    assert found["F06"].concept_type == "iscedf_field"
    assert [(n.text, n.lang, n.kind) for n in found["F06"].names] == [
        ("ICT", "en", "iscedf_name"),
        ("IKT", "de", "iscedf_name"),
        ("F06", None, "iscedf_code"),
    ]


def test_iscedf_a_name_without_text_is_kept_blank_for_validation(tmp_path: Path) -> None:
    parsed = iscedf.parse(put(tmp_path, {iscedf.FILE: sdmx_bytes([("F06", [("en", "")])])}))
    assert [(n.text, n.kind) for n in parsed.records[0].names] == [
        ("", "iscedf_name"),
        ("F06", "iscedf_code"),
    ]


def test_iscedf_a_code_outside_the_pattern_stops_the_load(tmp_path: Path) -> None:
    for code in ("X12", "F1", "F12345", "f12", None):
        shown = "" if code is None else code
        folder = put(tmp_path / shown, {iscedf.FILE: sdmx_bytes([(code, [("en", "n")])])})
        assert error(iscedf.parse, folder) == (
            f"ISCED-F code {shown!r} is not F + 2-4 digits. Fix: stop and ask the owner; the "
            "code pattern changed"
        )


def test_iscedf_is_aggregate_rules_one_by_one() -> None:
    en = [("Plain", "en")]
    assert not iscedf.is_aggregate("F061", en)
    assert iscedf.is_aggregate("TOTAL", en)
    assert iscedf.is_aggregate("F1_2", en)
    assert iscedf.is_aggregate("F000NFD", en)
    assert iscedf.is_aggregate("F000nfd", en)
    assert iscedf.is_aggregate("F061", [("Software not further defined", "en")])
    assert not iscedf.is_aggregate("F061", [("Software not further defined", "de")])
    for code in ("UNK", "OTH", "NSP", "NRP"):
        assert iscedf.is_aggregate(code, en)


def test_iscedf_unreadable_xml_is_a_loader_error(tmp_path: Path) -> None:
    broken = error(iscedf.parse, put(tmp_path, {iscedf.FILE: b"<broken"}))
    assert broken.startswith("ISCEDF13.xml cannot be read as XML (")
    assert broken.endswith("). Fix: run `std refdata fetch` again")
    assert error(iscedf.parse, tmp_path / "empty").startswith("ISCEDF13.xml cannot be read as XML")


def test_iscedf_does_not_read_external_entities(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("LEAKED", encoding="utf-8")
    xml = (
        f'<?xml version="1.0"?><!DOCTYPE m [<!ENTITY x SYSTEM "{secret}">]>'
        '<m:Structure xmlns:m="urn:m" xmlns:s="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/'
        'structure" xmlns:c="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common">'
        '<s:Code id="F06"><c:Name xml:lang="en">&x;</c:Name></s:Code></m:Structure>'
    )
    parsed = iscedf.parse(put(tmp_path / "r", {iscedf.FILE: xml.encode()}))
    assert "LEAKED" not in str(parsed.records[0].names)


def test_isced_levels_are_flat_and_aggregates_use_the_iscedf_rule(tmp_path: Path) -> None:
    codes = [
        ("TOTAL", [("en", "All")]),
        ("ED0-8", [("en", "Early to tertiary")]),
        ("ED3SW", [("en", "Upper secondary")]),
        ("ED34_44", [("en", "Combined")]),
        ("ED3", [("en", "Upper"), ("de", "Ober")]),
        ("NAP", [("en", "Not applicable")]),
        ("UNK", [("en", "Unknown")]),
    ]
    parsed = isced.parse(put(tmp_path, {isced.FILE: sdmx_bytes(codes)}))
    found = by_id(parsed.records)
    assert sorted(found) == ["ED0-8", "ED3", "ED3SW", "NAP"]
    assert all(r.parents == [] for r in parsed.records)
    assert {r.authority for r in parsed.records} == {"isced2011"}
    assert parsed.crosswalks == []
    assert (parsed.rows, parsed.aggregate_code, parsed.excluded, parsed.expected) == (7, 3, 3, 4)
    assert found["ED3"].concept_type == "isced_level"
    assert [(n.text, n.lang, n.kind) for n in found["ED3"].names] == [
        ("Upper", "en", "isced_name"),
        ("Ober", "de", "isced_name"),
        ("ED3", None, "isced_code"),
    ]


# --------------------------------------------------------------------------- NAICS

CODES_HEADER = ["Seq. No.", "2022 NAICS US   Code", "2022 NAICS US Title"]
INDEX_HEADER = ["NAICS22", "INDEX ITEM DESCRIPTION"]
CONCORDANCE_HEADER = [
    "2022 NAICS Code",
    "2022 NAICS Title",
    "2017 NAICS Code",
    "2017 NAICS Title\n(and piece) ",
]
ISIC_HEADER = [
    "Part of NAICS US", "2017\nNAICS\nUS  ", "2017 NAICS US TITLE", "Part of ISIC",
    "ISIC 4.0", "ISIC Revision 4.0 Title", "Notes:  link content based on NAICS",
]  # fmt: skip


def naics_files(
    codes: list[list[object]],
    index: list[list[object]],
    concordance: list[list[object]],
    isic_rows: list[list[object]],
    *,
    blank_row: bool = True,
) -> dict[str, bytes]:
    return {
        naics.CODES_FILE: xlsx_bytes(
            {"c": [CODES_HEADER, *([[None, None, None]] if blank_row else []), *codes]}
        ),
        naics.INDEX_FILE: xlsx_bytes({"i": [INDEX_HEADER, *index]}),
        naics.CONCORDANCE_FILE: xlsx_bytes(
            {
                "m": [
                    ["2022 NAICS U.S. Matched to 2017 NAICS U.S. (Full Concordance)"],
                    ["(Note: bold codes ...)"],
                    CONCORDANCE_HEADER,
                    *concordance,
                ]
            }
        ),
        naics.ISIC_FILE: xlsx_bytes({"n": [ISIC_HEADER, *isic_rows]}),
    }


NAICS_CODES = [
    [1, 11, "Agriculture"],
    [2, 111, "Crop Production "],
    [3, 111110, "Soybean Farming"],
    [4, "31-33", "Manufacturing"],
    [5, 311, "Food Manufacturing"],
    [6, 3111, "Animal Food"],
    [7, 441, "Motor Vehicle Dealers"],
    [8, 481, "Air Transportation"],
]
NAICS_INDEX = [
    [111110, "Soybean farming"],
    [None, None],
    [111110, "Field and seed production"],
    [" ", " "],
    [111110, "  "],
    ["******", "Clinics -- see type"],
    [111110, None],
    [3111, "Dog food"],
]
NAICS_CONCORDANCE = [
    [111110, "Soybean Farming", 111110, "Soybean Farming"],
    [111110, "Soybean Farming", 111120, "Oilseed Farming "],
    [311111, "Dog Food", 111120, "Other title"],
    [311111, "Dog Food", 111130, None],
    [None, None, None, None],
]
NAICS_ISIC = [
    [None, 0, "Multiple NAICS industries", None, 9810, "t", "one to many"],
    [None, 0, "Multiple NAICS industries", None, 9820, "t", "one to many"],
    [None, None, None, None, None, None, None],
    [None, 111110, "Soybean", "*", 111, "Cereals", " "],
    ["*", 111110, "Soybean", "*", 12, "Perennial crops", "ISIC group level link - x"],
    [None, 111120, "Oilseed", None, "4330\n\n", "t", None],
    [None, 111120, "Oilseed", None, "4330", "t", None],
]


def test_naics_codes_titles_parents_index_and_the_2017_chain(tmp_path: Path) -> None:
    parsed = naics.parse(
        put(tmp_path, naics_files(NAICS_CODES, NAICS_INDEX, NAICS_CONCORDANCE, NAICS_ISIC))
    )
    found = by_id([r for r in parsed.records if r.authority == "naics2022"])
    assert sorted(found) == ["11", "111", "111110", "31-33", "311", "3111", "441", "481"]
    assert {k: v.parents for k, v in found.items()} == {
        "11": [], "111": ["11"], "111110": ["11111"], "31-33": [], "311": ["31-33"],
        "3111": ["311"], "441": ["44-45"], "481": ["48-49"],
    }  # fmt: skip
    assert [(n.text, n.lang, n.kind) for n in found["111"].names] == [
        ("Crop Production", "en", "naics_title"),
        ("111", None, "naics_code"),
    ]
    assert found["111"].concept_type == "naics2022_code"
    # index entries: 3 usable rows
    assert [(n.text, n.lang) for n in found["111110"].names if n.kind == "naics_index"] == [
        ("Soybean farming", "en"),
        ("Field and seed production", "en"),
    ]
    assert names(found["3111"], "naics_index") == ["Dog food"]
    chain = by_id([r for r in parsed.records if r.authority == "naics2017"])
    assert list(chain) == ["111110", "111120", "111130"]
    assert chain["111120"].concept_type == "naics2017_code"
    assert chain["111120"].parents == []
    assert names(chain["111120"], "naics_title") == ["Oilseed Farming"]  # the first title seen
    assert names(chain["111130"], "naics_title") == [""]  # a missing title stays blank
    assert [(n.text, n.lang, n.kind) for n in chain["111110"].names] == [
        ("Soybean Farming", "en", "naics_title"),
        ("111110", None, "naics_code"),
    ]
    assert parsed.expected == 8 + 3
    assert len(parsed.records) == 11
    # rows: 8 code rows + 6 index rows that hold a value (the None row and the whitespace row do
    # not); excluded: the "  " and None texts and the ****** row, and the 2 rows of NAICS code 0
    assert parsed.rows == 8 + 6
    assert parsed.excluded == 3 + 2


def test_naics_crosswalk_pairs(tmp_path: Path) -> None:
    parsed = naics.parse(
        put(tmp_path, naics_files(NAICS_CODES, NAICS_INDEX, NAICS_CONCORDANCE, NAICS_ISIC))
    )
    assert parsed.crosswalks == [
        XRow("naics2022_naics2017", "naics2022", "111110", "naics2017", "111110"),
        XRow("naics2022_naics2017", "naics2022", "111110", "naics2017", "111120"),
        XRow("naics2022_naics2017", "naics2022", "311111", "naics2017", "111120"),
        XRow("naics2022_naics2017", "naics2022", "311111", "naics2017", "111130"),
        # ISIC cells are numbers: 111 -> class 0111, a "group level link" 12 -> group 012, a text
        # cell with line feeds -> 4330, and the repeated pair is one row
        XRow("naics2017_isic4", "naics2017", "111110", "isic4", "0111"),
        XRow("naics2017_isic4", "naics2017", "111110", "isic4", "012"),
        XRow("naics2017_isic4", "naics2017", "111120", "isic4", "4330"),
    ]


def test_naics_first_code_row_may_follow_the_header_directly(tmp_path: Path) -> None:
    files = naics_files(NAICS_CODES, [], [], [], blank_row=False)
    parsed = naics.parse(put(tmp_path, files))
    assert [r.external_id for r in parsed.records][:2] == ["11", "111"]


def test_naics_a_code_row_without_a_code_is_not_a_concept(tmp_path: Path) -> None:
    codes = [[0, None, "Section note"], *NAICS_CODES[:2]]
    parsed = naics.parse(put(tmp_path, naics_files(codes, [], [], [])))
    assert [r.external_id for r in parsed.records] == ["11", "111"]
    assert parsed.rows == 2


def test_naics_problems_name_the_fix(tmp_path: Path) -> None:
    files = naics_files(NAICS_CODES, [[999999, "Ghost"]], NAICS_CONCORDANCE, NAICS_ISIC)
    assert error(naics.parse, put(tmp_path / "a", files)) == (
        "2022_NAICS_Index_File.xlsx has an entry for code '999999' that 2-6 digit_2022_Codes.xlsx "
        "lacks. Fix: stop and ask the owner; the two files disagree"
    )
    files = naics_files(NAICS_CODES, NAICS_INDEX, NAICS_CONCORDANCE, NAICS_ISIC)
    files[naics.CONCORDANCE_FILE] = xlsx_bytes({"m": [["something else"], ["a", "b"]]})
    assert error(naics.parse, put(tmp_path / "b", files)) == (
        "2022_to_2017_NAICS.xlsx has no header row with '2022 NAICS Code' in its first 10 rows. "
        f"{ASK}"
    )


@pytest.mark.parametrize(
    ("file", "header_cell", "text", "workbook"),
    [
        ("CODES_FILE", 1, "2022 NAICS US Code", "c"),
        ("CODES_FILE", 2, "2022 NAICS US Title", "c"),
        ("INDEX_FILE", 0, "NAICS22", "i"),
        ("INDEX_FILE", 1, "INDEX ITEM DESCRIPTION", "i"),
        ("CONCORDANCE_FILE", 2, "2017 NAICS Code", "m"),
        ("CONCORDANCE_FILE", 3, "2017 NAICS Title", "m"),
        ("ISIC_FILE", 1, "2017 NAICS US", "n"),
        ("ISIC_FILE", 4, "ISIC 4.0", "n"),
        ("ISIC_FILE", 6, "Notes", "n"),
    ],
)
def test_naics_workbook_columns_are_found_by_header_text(
    tmp_path: Path, file: str, header_cell: int, text: str, workbook: str
) -> None:
    files = naics_files(NAICS_CODES, NAICS_INDEX, NAICS_CONCORDANCE, NAICS_ISIC)
    name = getattr(naics, file)
    rows = xlsx_rows(put(tmp_path / "src", files) / name)
    at = next(
        i
        for i, row in enumerate(rows)
        if row and row[0] in ("Seq. No.", "NAICS22", "2022 NAICS Code", "Part of NAICS US")
    )
    broken = list(rows[at])
    broken[header_cell] = "renamed"
    rows[at] = tuple(broken)
    files[name] = xlsx_bytes({workbook: [list(r) for r in rows]})
    assert error(naics.parse, put(tmp_path / "run", files)) == missing_column(name, text)


def test_naics_parent_rules() -> None:
    assert naics.parent_of("11") is None
    assert naics.parent_of("31-33") is None
    assert naics.parent_of("321") == "31-33"
    assert naics.parent_of("331") == "31-33"
    assert naics.parent_of("451") == "44-45"
    assert naics.parent_of("493") == "48-49"
    assert naics.parent_of("541") == "54"
    assert naics.parent_of("541511") == "54151"
