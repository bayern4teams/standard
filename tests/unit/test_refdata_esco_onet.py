"""Unit tests of the P0-S08 loaders (`esco`, `onet`) on tiny files in the real formats. Every
expectation is worked out by hand from the rows of the test (AGENTS.md L2); the contract tests
T01-T07 run the loaders on the full releases."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import pytest
from release_files import csv_text, xlsx_bytes, zip_bytes

from standard.refdata.loaders import LoaderError, esco, onet
from standard.refdata.stage import XRow

OCC = "http://data.europa.eu/esco/occupation/"
SKILL = "http://data.europa.eu/esco/skill/"


def occ_row(uri: str, **cells: str) -> list[str]:
    row = dict.fromkeys(esco.HEADERS["occupations"], "")
    row.update({"conceptUri": uri, "status": "released", "iscoGroup": "2512", "code": "2512.1"})
    row.update(cells)
    return [row[h] for h in esco.HEADERS["occupations"]]


def skill_row(uri: str, **cells: str) -> list[str]:
    row = dict.fromkeys(esco.HEADERS["skills"], "")
    row.update(conceptUri=uri, status="released", **cells)
    return [row[h] for h in esco.HEADERS["skills"]]


def esco_folder(tmp_path: Path, occupations: list[list[str]], skills: list[list[str]]) -> Path:
    for lang in ("en", "fr"):
        (tmp_path / f"occupations_{lang}.csv").write_text(
            csv_text(esco.HEADERS["occupations"], occupations), encoding="utf-8"
        )
        (tmp_path / f"skills_{lang}.csv").write_text(
            csv_text(esco.HEADERS["skills"], skills), encoding="utf-8"
        )
    return tmp_path


def test_esco_names_attributes_and_isco_parent(tmp_path: Path) -> None:
    folder = tmp_path
    (folder / "occupations_en.csv").write_text(
        csv_text(
            esco.HEADERS["occupations"],
            [
                occ_row(
                    OCC + "a",
                    preferredLabel=" software developer ",
                    altLabels="software engineer\n  coder \n\nsoftware engineer",
                    hiddenLabels="dev",
                )
            ],
        ),
        encoding="utf-8",
    )
    (folder / "occupations_fr.csv").write_text(
        csv_text(esco.HEADERS["occupations"], [occ_row(OCC + "a", preferredLabel="developpeur")]),
        encoding="utf-8",
    )
    (folder / "skills_en.csv").write_text(
        csv_text(esco.HEADERS["skills"], [skill_row(SKILL + "p", preferredLabel="Python")]),
        encoding="utf-8",
    )
    parsed = esco.parse(folder)
    records = {r.external_id: r for r in parsed.records}
    assert set(records) == {OCC + "a", SKILL + "p"}
    assert (parsed.rows, parsed.expected) == (3, 2)  # 3 data rows over the language files
    job = records[OCC + "a"]
    assert job.concept_type == "esco_occupation" and job.status == "active"
    assert [(n.lang, n.kind, n.text) for n in job.names] == [
        ("en", "esco_preferred", "software developer"),
        ("en", "esco_alt", "software engineer"),  # the repeated line is one name
        ("en", "esco_alt", "coder"),
        ("en", "esco_hidden", "dev"),
        ("fr", "esco_preferred", "developpeur"),
    ]
    assert job.attributes == {"isco_group": "2512", "esco_code": "2512.1"}
    assert [(r.type, r.target_authority, r.target_external_id) for r in job.relations] == [
        ("parent", "isco08", "2512")
    ]
    assert records[SKILL + "p"].concept_type == "esco_skill"
    assert records[SKILL + "p"].attributes == {}


def test_esco_isco_group_as_uri_gives_the_four_digit_parent(tmp_path: Path) -> None:
    group = "http://data.europa.eu/esco/isco/C2512"
    folder = esco_folder(tmp_path, [], [])
    (folder / "occupations_en.csv").write_text(
        csv_text(esco.HEADERS["occupations"], [occ_row(OCC + "a", iscoGroup=group)]),
        encoding="utf-8",
    )
    for name in ("occupations_fr.csv", "skills_fr.csv"):
        (folder / name).unlink()
    (record,) = esco.parse(folder).records
    assert record.attributes["isco_group"] == group
    assert record.relations[0].target_external_id == "2512"


def test_esco_stops_on_other_status_bad_group_or_changed_group(tmp_path: Path) -> None:
    def parse_with(occ: list[list[str]], fr: list[list[str]] | None = None) -> str:
        folder = esco_folder(Path(tempfile.mkdtemp(dir=tmp_path)), occ, [])
        if fr is not None:
            (folder / "occupations_fr.csv").write_text(
                csv_text(esco.HEADERS["occupations"], fr), encoding="utf-8"
            )
        with pytest.raises(LoaderError) as excinfo:
            esco.parse(folder)
        return str(excinfo.value)

    assert "has status 'deprecated', not 'released'" in parse_with(
        [occ_row(OCC + "a", status="deprecated")]
    )
    assert "iscoGroup 'x1' of http://data.europa.eu/esco/occupation/a is neither" in parse_with(
        [occ_row(OCC + "a", iscoGroup="x1")]
    )
    assert (
        "iscoGroup '２５１２' of http://data.europa.eu/esco/occupation/a is neither"
        in parse_with(
            [occ_row(OCC + "a", iscoGroup="２５１２")]  # full-width digits are not an ISCO code
        )
    )
    assert "iscoGroup of http://data.europa.eu/esco/occupation/a is '2512' in one" in parse_with(
        [occ_row(OCC + "a")], fr=[occ_row(OCC + "a", iscoGroup="2513")]
    )
    same_time = {"modifiedDate": "2024-01-01T00:00:00Z"}
    assert "two different rows with the same modifiedDate" in parse_with(
        [occ_row(OCC + "a", **same_time), occ_row(OCC + "a", preferredLabel="x", **same_time)]
    )
    assert "modifiedDate 'soon' of http://data.europa.eu/esco/occupation/a is not" in parse_with(
        [occ_row(OCC + "a", modifiedDate="soon"), occ_row(OCC + "a", modifiedDate="2024-01-01")]
    )


def test_esco_a_concept_on_two_rows_is_one_with_the_latest_row(tmp_path: Path) -> None:
    old = {"modifiedDate": "2024-07-31T09:38:59.122Z"}
    new = {"modifiedDate": "2025-11-26T10:02:16.164Z"}
    folder = esco_folder(
        tmp_path,
        [
            occ_row(OCC + "a", preferredLabel="new", code="2512.2", **new),
            occ_row(OCC + "a", preferredLabel="old", altLabels="gone", code="2512.1", **old),
            occ_row(OCC + "b", **old),
            occ_row(OCC + "b", **old),  # the same row twice is one row
        ],
        [],
    )
    parsed = esco.parse(folder)
    records = {r.external_id: r for r in parsed.records}
    assert sorted(records) == [OCC + "a", OCC + "b"]
    assert parsed.expected == 2
    assert {(n.lang, n.kind, n.text) for n in records[OCC + "a"].names} == {
        ("en", "esco_preferred", "new"),
        ("fr", "esco_preferred", "new"),
    }
    assert records[OCC + "a"].attributes["esco_code"] == "2512.2"


def test_esco_reads_nace_code_but_does_not_store_it(tmp_path: Path) -> None:
    folder = esco_folder(tmp_path, [occ_row(OCC + "a", naceCode="J62.01")], [])
    (record,) = esco.parse(folder).records
    assert "J62.01" not in record.model_dump_json()
    assert esco.HEADERS["occupations"][-1] == "naceCode"


def test_esco_names_the_extra_column_and_the_missing_files(tmp_path: Path) -> None:
    folder = esco_folder(tmp_path, [occ_row(OCC + "a")], [])
    header = [*esco.HEADERS["occupations"], "surpriseColumn"]
    (folder / "occupations_en.csv").write_text(csv_text(header, []), encoding="utf-8")
    with pytest.raises(LoaderError, match="surpriseColumn"):
        esco.parse(folder)
    empty = tmp_path / "b"
    empty.mkdir()
    with pytest.raises(LoaderError, match=r"no occupations_<lang>\.csv in the release"):
        esco.parse(empty)


def test_esco_skill_pillar_pairs_become_parents(tmp_path: Path) -> None:
    folder = esco_folder(tmp_path, [], [skill_row(SKILL + "a"), skill_row(SKILL + "b")])
    pairs = [["SkillGroup", SKILL + "b", "x", SKILL + "a"]]
    header = ["conceptType", "conceptUri", "broaderType", "broaderUri"]
    (folder / "broaderRelationsSkillPillar_en.csv").write_text(
        csv_text(header, pairs), encoding="utf-8"
    )
    (folder / "broaderRelationsSkillPillar_fr.csv").write_text(
        csv_text(header, pairs), encoding="utf-8"
    )
    records = {r.external_id: r for r in esco.parse(folder).records}
    assert records[SKILL + "b"].parents == [SKILL + "a"]  # both files give one parent
    assert records[SKILL + "a"].parents == []
    assert esco.parse(folder).counts == {}  # nothing skipped


def test_esco_skill_pillar_isced_f_parents_and_skipped_rows(tmp_path: Path) -> None:
    """ESCO-4/5/7: isced-f/<digits> is a parent in iscedf2013 (F<digits>); a child that is no
    skill, or a parent that is neither a skill nor isced-f, is skipped and counted."""
    folder = esco_folder(tmp_path, [], [skill_row(SKILL + "a"), skill_row(SKILL + "b")])
    isced = "http://data.europa.eu/esco/isced-f/"
    pairs = [
        ["x", SKILL + "b", "x", isced + "0613"],
        ["x", SKILL + "b", "x", isced + "0613"],  # same pair again: stored once
        ["x", SKILL + "b", "x", isced + "9"],  # not 2-4 digits: skipped
        ["x", SKILL + "b", "x", SKILL + "gone"],  # parent is no concept: skipped
        ["x", SKILL + "gone", "x", SKILL + "a"],  # child is no skill: skipped
        ["x", isced + "0613", "x", isced + "061"],  # child is isced-f: skipped
    ]
    header = ["conceptType", "conceptUri", "broaderType", "broaderUri"]
    for lang in ("en", "fr"):
        (folder / f"broaderRelationsSkillPillar_{lang}.csv").write_text(
            csv_text(header, pairs), encoding="utf-8"
        )
    parsed = esco.parse(folder)
    records = {r.external_id: r for r in parsed.records}
    assert [
        (r.type, r.target_authority, r.target_external_id) for r in records[SKILL + "b"].relations
    ] == [("parent", "iscedf2013", "F0613")]
    assert records[SKILL + "b"].parents == []
    assert parsed.counts == {"skill_pillar_skipped": 4, "skill_pillar_skipped_rows": 8}


# --------------------------------------------------------------------------- O*NET

CROSSWALK_HEADER = [
    "ESCO/ISCO Code",
    "ESCO/ISCO Title",
    "O*NET-SOC 2019 Code",
    "O*NET-SOC 2019 Title",
]


def mkdir(path: Path) -> Path:
    path.mkdir()
    return path


def onet_folder(tmp_path: Path, crosswalk: list[list[object]]) -> Path:
    def table(file: str, rows: list[list[str]]) -> str:
        return csv_text(onet.HEADERS[file], rows)

    members = {
        "db_31_0_csv/occupation_data.csv": table(
            "occupation_data.csv",
            [["11-1011.00", " Chief Executives ", "d"], ["15-1252.00", "SD", "d"]],
        ),
        "db_31_0_csv/job_titles.csv": table(
            "job_titles.csv",
            [
                ["15-1252.00", "SD", "Software Engineer", "SE", "x"],
                ["15-1252.00", "SD", "Software Engineer", "", "x"],
                ["11-1011.00", "CE", "Boss", "", "x"],
            ],
        ),
        "db_31_0_csv/sample_of_reported_titles.csv": table(
            "sample_of_reported_titles.csv", [["11-1011.00", "CE", "Head Honcho", "N"]]
        ),
        "db_31_0_csv/software_skills.csv": table(
            "software_skills.csv",
            [
                ["15-1252.00", "SD", "Git", "1", "Version control", "Y", "N"],
                ["11-1011.00", "CE", "Git", "1", "Version control", "Y", "N"],
                ["11-1011.00", "CE", "Git", "2", "Code hosting", "N", "N"],
                ["11-1011.00", "CE", "Excel", "3", "Spreadsheet", "Y", "Y"],
            ],
        ),
    }
    folder = tmp_path
    (folder / onet.ZIP).write_bytes(zip_bytes(members))
    title_rows: list[list[object]] = [["title"], [], []]
    (folder / onet.CROSSWALK_FILE).write_bytes(
        xlsx_bytes({"Sheet1": [*title_rows, CROSSWALK_HEADER, *crosswalk]})
    )
    return folder


def test_onet_occupations_names_and_software_concepts(tmp_path: Path) -> None:
    parsed = onet.parse(onet_folder(tmp_path, []))
    records = {r.external_id: r for r in parsed.records}
    assert parsed.expected == 4 and len(parsed.records) == 4  # 2 occupations + 2 examples
    assert parsed.rows == 6
    sd = records["15-1252.00"]
    assert sd.concept_type == "onet_occupation"
    assert [(n.kind, n.text) for n in sd.names] == [
        ("onet_title", "SD"),
        ("onet_alt_title", "Software Engineer"),  # twice in the file, one name
        ("onet_short_title", "SE"),  # the empty short title is dropped
    ]
    ce = records["11-1011.00"]
    assert [(n.kind, n.text) for n in ce.names] == [
        ("onet_title", "Chief Executives"),
        ("onet_alt_title", "Boss"),
        ("onet_reported_title", "Head Honcho"),
    ]
    git = next(r for r in parsed.records if r.names[0].text == "Git")
    assert git.concept_type == "onet_software" and git.names[0].kind == "onet_software_name"
    # P0-S08: external_id = sha1(norm_value(example))[:16]; norm_value("Git") is "git"
    assert git.external_id == hashlib.sha1(b"git", usedforsecurity=False).hexdigest()[:16]
    assert git.attributes == {
        "element_ids": ["1", "2"],
        "element_names": ["Version control", "Code hosting"],
    }


def test_onet_crosswalk_rows_by_kind_of_code(tmp_path: Path) -> None:
    folder = onet_folder(
        tmp_path,
        [
            ["0110.10", "t", "11-1011.00", "t"],
            ["0110.10", "t", "11-1011.00", "t"],  # a repeated row is one row
            [1111, "t", "15-1252.00", "t"],  # a number cell is an ISCO code too
            ["213", "t", "15-1252.00", "t"],  # no dot, 3 digits: ISCO-08 (#260)
            ["２１３", "t", "15-1252.00", "t"],  # full-width digits are not an ISCO code
            [None, "This publication uses ESCO v1.1.0", None, None],  # the trailer note
            [None, None, None, None],  # blank rows are not data
        ],
    )
    parsed = onet.parse(folder)
    assert parsed.crosswalks == [
        XRow("esco_onet", "esco", "0110.10", "onet", "11-1011.00", from_by="esco_code"),
        XRow("isco08_onet", "isco08", "1111", "onet", "15-1252.00"),
        XRow("isco08_onet", "isco08", "213", "onet", "15-1252.00"),
        XRow("esco_onet", "esco", "２１３", "onet", "15-1252.00", from_by="esco_code"),
    ]
    assert parsed.empty_code == 1


def test_onet_stops_on_a_changed_file(tmp_path: Path) -> None:
    folder = onet_folder(mkdir(tmp_path / "a"), [])
    (folder / onet.CROSSWALK_FILE).write_bytes(xlsx_bytes({"S": [[], [], [], ["Code", "Title"]]}))
    with pytest.raises(LoaderError, match=r"has 0 columns headed 'ESCO/ISCO Code'"):
        onet.parse(folder)
    other = onet_folder(mkdir(tmp_path / "b"), [])
    (other / onet.ZIP).write_bytes(zip_bytes({"x/occupation_data.csv": "a,b\r\n"}))
    with pytest.raises(LoaderError, match="occupation_data.csv has header"):
        onet.parse(other)
    third = onet_folder(mkdir(tmp_path / "c"), [])
    members = {"occupation_data.csv": csv_text(onet.HEADERS["occupation_data.csv"], [])}
    members |= {n: csv_text(h, []) for n, h in onet.HEADERS.items() if n != "occupation_data.csv"}
    members["job_titles.csv"] = csv_text(
        onet.HEADERS["job_titles.csv"], [["99-9999.00", "T", "J", "", "x"]]
    )
    (third / onet.ZIP).write_bytes(zip_bytes(members))
    with pytest.raises(LoaderError, match="job_titles.csv has the code 99-9999.00"):
        onet.parse(third)
