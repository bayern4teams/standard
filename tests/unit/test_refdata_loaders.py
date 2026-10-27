"""Unit tests of the P0-S07 loaders (`standard.refdata.loaders`) on tiny files written in the real
formats (`release_files.py`). Every expectation is worked out by hand from the rows of the test
(AGENTS.md L2); the contract tests T01-T05 run the same loaders on the real releases."""

from __future__ import annotations

from pathlib import Path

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
    column,
    csv_rows,
    isced,
    iscedf,
    isco,
    isic,
    naics,
    xlsx_rows,
)
from standard.refdata.stage import ConceptRecord, XRow


def put(folder: Path, files: dict[str, bytes]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    return folder


def by_id(records: list[ConceptRecord]) -> dict[str, ConceptRecord]:
    return {r.external_id: r for r in records}


def names(record: ConceptRecord, kind: str) -> list[str]:
    return [n.text for n in record.names if n.kind == kind]


# --------------------------------------------------------------------------- shared readers


def test_csv_rows_checks_the_header_and_the_field_count(tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    path.write_text(csv_text(["a", "b"], [["1", "2"], ["3", "4"]]), encoding="utf-8")
    assert csv_rows(path, "utf-8", ["a", "b"]) == [["1", "2"], ["3", "4"]]
    with pytest.raises(LoaderError, match=r"header \['a', 'b'\], not the verified \['a', 'c'\]"):
        csv_rows(path, "utf-8", ["a", "c"])
    path.write_text('"a","b"\r\n"1"\r\n', encoding="utf-8")
    with pytest.raises(LoaderError, match="a row with 1 fields, not 2"):
        csv_rows(path, "utf-8", ["a", "b"])


def test_csv_rows_names_a_missing_file_and_a_wrong_encoding(tmp_path: Path) -> None:
    with pytest.raises(LoaderError, match="missing.csv is missing from the release"):
        csv_rows(tmp_path / "missing.csv", "utf-8", ["a"])
    (tmp_path / "bad.csv").write_bytes(b'"a"\r\n\x92\r\n')
    with pytest.raises(LoaderError, match="bad.csv is not utf-8 text"):
        csv_rows(tmp_path / "bad.csv", "utf-8", ["a"])


def test_xlsx_rows_reads_a_named_sheet_and_names_what_is_missing(tmp_path: Path) -> None:
    path = tmp_path / "w.xlsx"
    path.write_bytes(xlsx_bytes({"One": [["x", 1]], "Two": [["y", 2]]}))
    assert xlsx_rows(path) == [("x", 1)]
    assert xlsx_rows(path, "Two") == [("y", 2)]
    with pytest.raises(LoaderError, match=r"no sheet 'Three' \(it has \['One', 'Two'\]\)"):
        xlsx_rows(path, "Three")
    with pytest.raises(LoaderError, match="gone.xlsx is missing from the release"):
        xlsx_rows(tmp_path / "gone.xlsx")


def test_column_matches_by_collapsed_header_text() -> None:
    header = ("Code including Section", "Code", "2017\nNAICS\nUS  ", "Notes:  more text", None)
    assert column(header, "Code", "f") == 1
    assert column(header, "2017 naics us", "f") == 2
    assert column(header, "Notes", "f", exact=False) == 3
    with pytest.raises(LoaderError, match="0 columns headed 'Notes'"):
        column(header, "Notes", "f")
    with pytest.raises(LoaderError, match="2 columns headed 'Code'"):
        column(header, "Code", "f", exact=False)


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
        [
            "ISCO-08",
            "0",
            "Armed Forces",
            "1",
            "Commissioned",
            "11",
            "Officers",
            "110",
            "Corps\u2019",
        ],
        ["ISCO-88", "1", "Old", "11", "Old", "111", "Old", "1111", "Old"],
    ]
    parsed = isco.parse(put(tmp_path, {isco.FILE: isco_file(rows)}))
    found = by_id(parsed.records)
    assert sorted(found) == sorted(["1", "11", "111", "1111", "1112", "0", "01", "011", "0110"])
    assert {k: v.parents for k, v in found.items()} == {
        "1": [], "11": ["1"], "111": ["11"], "1111": ["111"], "1112": ["111"],
        "0": [], "01": ["0"], "011": ["01"], "0110": ["011"],
    }  # fmt: skip
    assert found["1111"].authority == "isco08"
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
    with pytest.raises(LoaderError, match="not the verified"):
        isco.parse(put(tmp_path, {isco.FILE: bad}))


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
    assert found["05"].authority == "isic4"
    assert found["05"].concept_type == "isic4_code"
    assert [(n.text, n.lang, n.kind) for n in found["05"].names] == [
        ("Coal", "en", "isic_title"),
        ("05", None, "isic_code"),
    ]
    assert (parsed.rows, parsed.expected, parsed.excluded) == (8, 8, 0)
    assert parsed.crosswalks == []  # the NACE tables are empty


def test_isic_division_before_any_section_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(LoaderError, match="division 01 has no section letter above it"):
        isic.parse_isic4(put(tmp_path, isic4_files([("01", "Crop")])))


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
    with pytest.raises(LoaderError, match=r"ISIC4_NACE2.zip is missing or has no ISIC4_NACE2.txt"):
        isic.parse_isic4(put(tmp_path / "a", files))
    files["ISIC4_NACE2.zip"] = b"not a zip"
    with pytest.raises(LoaderError, match="BadZipFile"):
        isic.parse_isic4(put(tmp_path / "b", files))


def test_isic5_notes_and_correspondence_pairs(tmp_path: Path) -> None:
    files = isic5_files(STRUCTURE, [("0111", "0111"), (112, 4790), ("0111", "0111"), ("0510", 510)])
    files[ISIC5_NOTES] = xlsx_bytes(
        {
            "ISIC5": [
                NOTES_HEADER,
                ["A", "", "Agriculture", None, "includes A_x000D_", None, "excludes A"],
                ["A01", "A", "Crop", None, None, "also", None],
                ["B05", "B", "Coal", None, "includes 05", None, None],
                ["Z99", "Z", "Not in the structure", None, "ignored", None, None],
            ]
        }
    )
    parsed = isic.parse_isic5(put(tmp_path, files))
    found = by_id(parsed.records)
    assert found["A"].attributes == {"notes_includes": "includes A", "notes_excludes": "excludes A"}
    assert found["01"].attributes == {}  # "Includes Also" is not a stored note
    assert found["05"].attributes == {"notes_includes": "includes 05"}
    assert found["0111"].attributes == {}
    assert found["0111"].concept_type == "isic5_code"
    # int cells get their leading zeros back; the repeated pair is one row
    assert parsed.crosswalks == [
        XRow("isic4_isic5", "isic4", "0111", "isic5", "0111"),
        XRow("isic4_isic5", "isic4", "0112", "isic5", "4790"),
        XRow("isic4_isic5", "isic4", "0510", "isic5", "0510"),
    ]


def test_isic5_correspondence_needs_its_columns(tmp_path: Path) -> None:
    files = isic5_files(STRUCTURE, [])
    files[CORRESPONDENCE] = xlsx_bytes(
        {"s": [CORRESPONDENCE_HEADER[:1] + CORRESPONDENCE_HEADER[2:]]}
    )
    with pytest.raises(LoaderError, match="0 columns headed 'ISIC Rev. 4 Code'"):
        isic.parse_isic5(put(tmp_path, files))


# --------------------------------------------------------------------------- CIP


CIP_ROWS = [
    ["01", "01", "No substantive changes", "Agriculture.", "def"],
    ["01", "01.03", "New", "Plant Sciences.", "def"],
    ["01", "01.0309", "Moved from", "Viticulture.", "Moved from 01.0309 to 01.1004"],
    ["01", "01.1004", "Moved to", "Viticulture and Enology.", "full definition"],
    ["01", "01.0401", "Deleted", "Old.", "gone"],
]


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
    assert {k: v.replaced_by for k, v in found.items() if v.replaced_by} == {"01.0309": "01.1004"}
    assert [(n.text, n.lang, n.kind) for n in found["01.1004"].names] == [
        ("Viticulture and Enology", "en", "cip_title"),
        ("01.1004", None, "cip_code"),
    ]
    assert found["01.1004"].concept_type == "cip_code"
    assert (parsed.rows, parsed.expected, parsed.excluded) == (5, 5, 0)


def test_cip_title_keeps_inner_periods_and_removes_only_one(tmp_path: Path) -> None:
    rows = [["01", "01", "New", "A.B..", "def"]]
    parsed = cip.parse(put(tmp_path, cip_files(rows)))
    assert names(parsed.records[0], "cip_title") == ["A.B."]


def test_cip_unknown_action_and_code_shape_stop_the_load(tmp_path: Path) -> None:
    with pytest.raises(LoaderError, match="CIP 01 has Action 'Renamed'"):
        cip.parse(put(tmp_path / "a", cip_files([["01", "01", "Renamed", "T.", "d"]])))
    with pytest.raises(LoaderError, match="CIP code '01.0' is not NN"):
        cip.parse(put(tmp_path / "b", cip_files([["01", "01.0", "New", "T.", "d"]])))


def test_cip_soc_pairs_become_major_occupation_relations(tmp_path: Path) -> None:
    pairs = [
        ["01.03", "Plants", "19-1013", "Soil"],
        ["01.03", "Plants", "19-1013", "Soil"],
        ["01.03", "Plants", "19-1012", "Food"],
        ["99.9999", "NO MATCH", "13-1074", "Labor"],
    ]
    parsed = cip.parse(put(tmp_path, cip_files(CIP_ROWS, pairs)))
    found = by_id(parsed.records)
    assert [r.model_dump() for r in found["01.03"].relations] == [
        {"type": "major_occupation", "target_authority": "onet", "target_external_id": "19-1013"},
        {"type": "major_occupation", "target_authority": "onet", "target_external_id": "19-1012"},
    ]
    assert found["01"].relations == []
    assert parsed.excluded == 1
    assert parsed.crosswalks == []  # never an attach: no concept_crosswalk row


def test_cip_soc_pair_with_an_unknown_cip_code_stops_the_load(tmp_path: Path) -> None:
    pairs = [["07.0101", "Unknown", "19-1013", "Soil"]]
    with pytest.raises(LoaderError, match="CIP code '07.0101' that CIPCode2020.csv lacks"):
        cip.parse(put(tmp_path, cip_files(CIP_ROWS, pairs)))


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
    assert found["F06"].concept_type == "iscedf_field"
    assert [(n.text, n.lang, n.kind) for n in found["F06"].names] == [
        ("ICT", "en", "iscedf_name"),
        ("IKT", "de", "iscedf_name"),
        ("F06", None, "iscedf_code"),
    ]


def test_iscedf_a_code_outside_the_pattern_stops_the_load(tmp_path: Path) -> None:
    for code in ("X12", "F1", "F12345", "f12"):
        with pytest.raises(LoaderError, match=f"ISCED-F code '{code}' is not F"):
            iscedf.parse(put(tmp_path / code, {iscedf.FILE: sdmx_bytes([(code, [("en", "n")])])}))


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
    with pytest.raises(LoaderError, match="ISCEDF13.xml cannot be read as XML"):
        iscedf.parse(put(tmp_path, {iscedf.FILE: b"<broken"}))
    with pytest.raises(LoaderError, match="cannot be read as XML"):
        iscedf.parse(tmp_path / "empty")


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
    assert (parsed.rows, parsed.aggregate_code, parsed.excluded, parsed.expected) == (7, 3, 3, 4)
    assert found["ED3"].concept_type == "isced_level"
    assert [(n.text, n.lang, n.kind) for n in found["ED3"].names] == [
        ("Upper", "en", "isced_name"),
        ("Ober", "de", "isced_name"),
        ("ED3", None, "isced_code"),
    ]


# --------------------------------------------------------------------------- NAICS


def naics_files(
    codes: list[list[object]],
    index: list[list[object]],
    concordance: list[list[object]],
    isic: list[list[object]],
) -> dict[str, bytes]:
    return {
        naics.CODES_FILE: xlsx_bytes(
            {
                "c": [
                    ["Seq. No.", "2022 NAICS US   Code", "2022 NAICS US Title"],
                    [None, None, None],
                    *codes,
                ]
            }
        ),
        naics.INDEX_FILE: xlsx_bytes({"i": [["NAICS22", "INDEX ITEM DESCRIPTION"], *index]}),
        naics.CONCORDANCE_FILE: xlsx_bytes(
            {
                "m": [
                    ["2022 NAICS U.S. Matched to 2017 NAICS U.S. (Full Concordance)"],
                    ["(Note: bold codes ...)"],
                    [
                        "2022 NAICS Code",
                        "2022 NAICS Title",
                        "2017 NAICS Code",
                        "2017 NAICS Title\n(and piece) ",
                    ],
                    *concordance,
                ]
            }
        ),
        naics.ISIC_FILE: xlsx_bytes(
            {
                "n": [
                    ["Part of NAICS US", "2017\nNAICS\nUS  ", "2017 NAICS US TITLE", "Part of ISIC",
                     "ISIC 4.0", "ISIC Revision 4.0 Title", "Notes:  link content based on NAICS"],
                    *isic,
                ]
            }
        ),
    }  # fmt: skip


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
    [111110, "Field and seed production"],
    [111110, "  "],
    ["******", "Clinics -- see type"],
    [111110, None],
    [3111, "Dog food"],
]
NAICS_CONCORDANCE = [
    [111110, "Soybean Farming", 111110, "Soybean Farming"],
    [111110, "Soybean Farming", 111120, "Oilseed Farming "],
    [311111, "Dog Food", 111120, "Other title"],
    [None, None, None, None],
]
NAICS_ISIC = [
    [None, 0, "Multiple NAICS industries", None, 9810, "t", "one to many"],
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
    assert names(found["111"], "naics_title") == ["Crop Production"]
    assert names(found["111"], "naics_code") == ["111"]
    assert found["111"].concept_type == "naics2022_code"
    # index entries: 3 usable rows (the blank, the empty and the ****** rows are excluded)
    assert names(found["111110"], "naics_index") == ["Soybean farming", "Field and seed production"]
    assert names(found["3111"], "naics_index") == ["Dog food"]
    assert [n.lang for n in found["111110"].names if n.kind == "naics_index"] == ["en", "en"]
    chain = by_id([r for r in parsed.records if r.authority == "naics2017"])
    assert list(chain) == ["111110", "111120"]
    assert chain["111120"].concept_type == "naics2017_code"
    assert chain["111120"].parents == []
    assert names(chain["111120"], "naics_title") == ["Oilseed Farming"]  # the first title seen
    assert [n.kind for n in chain["111110"].names] == ["naics_title", "naics_code"]
    assert parsed.expected == 8 + 2
    assert len(parsed.records) == 10
    assert parsed.rows == 8 + 6
    # excluded: blank, ******, empty index rows (3) + the NAICS code 0 row of the ISIC file (1)
    assert parsed.excluded == 3 + 1


def test_naics_crosswalk_pairs(tmp_path: Path) -> None:
    parsed = naics.parse(
        put(tmp_path, naics_files(NAICS_CODES, NAICS_INDEX, NAICS_CONCORDANCE, NAICS_ISIC))
    )
    assert parsed.crosswalks == [
        XRow("naics2022_naics2017", "naics2022", "111110", "naics2017", "111110"),
        XRow("naics2022_naics2017", "naics2022", "111110", "naics2017", "111120"),
        XRow("naics2022_naics2017", "naics2022", "311111", "naics2017", "111120"),
        # ISIC cells are numbers: 111 -> class 0111, a "group level link" 12 -> group 012, a text
        # cell with line feeds -> 4330, and the repeated pair is one row
        XRow("naics2017_isic4", "naics2017", "111110", "isic4", "0111"),
        XRow("naics2017_isic4", "naics2017", "111110", "isic4", "012"),
        XRow("naics2017_isic4", "naics2017", "111120", "isic4", "4330"),
    ]


def test_naics_index_entry_for_an_unknown_code_stops_the_load(tmp_path: Path) -> None:
    files = naics_files(NAICS_CODES, [[999999, "Ghost"]], NAICS_CONCORDANCE, NAICS_ISIC)
    with pytest.raises(LoaderError, match="entry for code '999999' that 2-6 digit_2022_Codes.xlsx"):
        naics.parse(put(tmp_path, files))


def test_naics_concordance_without_its_header_row_stops_the_load(tmp_path: Path) -> None:
    files = naics_files(NAICS_CODES, NAICS_INDEX, NAICS_CONCORDANCE, NAICS_ISIC)
    files[naics.CONCORDANCE_FILE] = xlsx_bytes({"m": [["something else"], ["a", "b"]]})
    with pytest.raises(LoaderError, match="no header row with '2022 NAICS Code'"):
        naics.parse(put(tmp_path, files))


def test_naics_parent_rules() -> None:
    assert naics.parent_of("11") is None
    assert naics.parent_of("31-33") is None
    assert naics.parent_of("321") == "31-33"
    assert naics.parent_of("331") == "31-33"
    assert naics.parent_of("451") == "44-45"
    assert naics.parent_of("493") == "48-49"
    assert naics.parent_of("541") == "54"
    assert naics.parent_of("541511") == "54151"
