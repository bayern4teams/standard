"""P0-S09 extra tests T90-T95: the ROR and GLEIF loaders' per-record field rules (mutation gate
RT-ALL-02 rerun 2026-12-07: `loaders/gleif.py` 0.728 and `loaders/ror.py` 0.570 vs the 0.75
threshold; the survivors sit in `x_record`/`x_records` (field-mapping rules), `x_read_json`,
`x_csv_rows`, `x_relationships`, `x_name`, `x_parse`). The M test T06 checks a representative
subset through the whole `std refdata load` pipeline; the real-release tests T01-T05 check
aggregate outcomes and stay out of the gate selection by design (03 §9; progress.md 2026-12-07:
"full coverage of the per-record rules lives in the real-release tests T01-T05, which MUTATE.txt
deliberately keeps out of the gate selection"). These tests close the gap the only way selection
cannot: they drive the loader functions in-process (like the unit tests of P3-S02 and the P0-S03/
P0-S16/P1-S04 `*_mutants.py` precedents) on releases this file builds itself from the sources' real
formats, and assert every per-record rule exactly — names as an ordered list, so the order rules
are checked too.

Expected values come from the plan (10-phase-0.md P0-S09, #203-#206, #258, lead default
2026-11-08) and from this test's own inputs; nothing is read back from the loader's behaviour (L2).
`standard.*` is imported inside the test bodies (03 §2).
"""

from __future__ import annotations

import csv
import io
import json
import os
import zipfile
from pathlib import Path
from typing import Any

import pytest
from contract.p0_s09.p0_s09_refdata import write_psl_release
from support.cli import REPO

# Column texts of the golden copy (10-phase-0.md P0-S09; names copied from the plan, not the code).
OTHER = "Entity.OtherEntityNames.OtherEntityName"
TRANSLIT = "Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName"
SUCCESSOR = "Entity.SuccessorEntity.1.SuccessorLEI"
RR_COLS = {
    "type": "Relationship.RelationshipType",
    "status": "Relationship.RelationshipStatus",
    "child": "Relationship.StartNode.NodeID",
    "parent": "Relationship.EndNode.NodeID",
}
PARENT_TYPE = "IS_DIRECTLY_CONSOLIDATED_BY"
OTHER_TYPE = "IS_ULTIMATELY_CONSOLIDATED_BY"

# The header is deliberately ordered 10 before 2: the plan reads the numbered name groups by
# their number, so a loader that keeps the file order gets the name order wrong (L2: the order
# rule is the plan's, `numbered()` sorting its result).
LEI2_HEADER = [
    "LEI",
    "Entity.LegalName",
    "Entity.LegalName.xmllang",
    f"{OTHER}.10",
    f"{OTHER}.10.xmllang",
    f"{OTHER}.10.type",
    f"{OTHER}.2",
    f"{OTHER}.2.xmllang",
    f"{OTHER}.2.type",
    f"{TRANSLIT}.1",
    f"{TRANSLIT}.1.type",
    "Entity.LegalAddress.Country",
    "Entity.LegalForm.EntityLegalFormCode",
    "Entity.EntityStatus",
    "Registration.RegistrationStatus",
]


# --------------------------------------------------------------------------- builders (own)


def _write_zip_csv(folder: Path, name: str, text: bytes) -> None:
    """A golden-copy-style zip: one CSV member named as the zip without `.zip`, plus a `sub/`
    directory entry (the loader skips directory entries)."""
    with zipfile.ZipFile(folder / name, "w") as zf:
        zf.writestr("sub/", "")
        zf.writestr(name.removesuffix(".zip"), text)


def _csv_bytes(header: list[str], rows: list[list[str]], bom: bool = False) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow(header)
    w.writerows(rows)
    text = "\r\n".join(buf.getvalue().splitlines()) + "\r\n"
    return ("\ufeff" + text if bom else text).encode("utf-8")


def gleif_folder(folder: Path, lei2: bytes, rr: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    _write_zip_csv(folder, "2026-11-08-gleif-goldencopy-lei2-golden-copy.csv.zip", lei2)
    _write_zip_csv(folder, "2026-11-08-gleif-goldencopy-rr-golden-copy.csv.zip", rr)
    return folder


def _row(
    lei: str,
    legal: tuple[str, str] = ("", ""),
    other10: tuple[str, str, str] = ("", "", ""),
    other2: tuple[str, str, str] = ("", "", ""),
    translit: tuple[str, str] = ("", ""),
    country: str = "",
    elf: str = "",
    entity_status: str = "",
    registration: str = "",
) -> list[str]:
    return [
        lei,
        legal[0],
        legal[1],
        *other10,
        *other2,
        *translit,
        country,
        elf,
        entity_status,
        registration,
    ]


RR_HEADER = [RR_COLS["type"], RR_COLS["status"], RR_COLS["child"], RR_COLS["parent"]]


def _rr_rows(rows: list[tuple[str, str, str, str]]) -> bytes:
    return _csv_bytes(RR_HEADER, [list(r) for r in rows])


def _view(record: Any) -> tuple:
    """(external_id, concept_type, status, names, relations, attributes) as plain values."""
    return (
        record.external_id,
        record.concept_type,
        record.status,
        [(n.text, n.lang, n.kind) for n in record.names],
        [(r.type, r.target_authority, r.target_external_id) for r in record.relations],
        dict(record.attributes),
    )


def _load_gleif(folder: Path) -> list:
    from standard.refdata.loaders.gleif import parse

    parsed = parse(folder)
    records = list(parsed.stream or [])
    assert parsed.rows == parsed.expected == len(records)
    return records


def ror_folder(folder: Path, records: list[dict[str, Any]], name: str = "v2-2026-10-06-ror") -> Path:
    """One zip with the v2 JSON member (BOM-prefixed bytes, as the real release's member is
    readable only with `utf-8-sig` semantics) plus a v1-schema copy and a directory entry."""
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(folder / f"{name}.zip", "w") as zf:
        zf.writestr("sub/", "")
        zf.writestr(f"{name}.json", b"\xef\xbb\xbf" + json.dumps(records).encode("utf-8"))
        zf.writestr("schema_v1.json", json.dumps({"not": "the v2 file"}).encode("utf-8"))
    return folder


# --------------------------------------------------------------------------- PSL seam (T90)


def _psl_env(tmp_path: Path) -> Path:
    """The app's `.env` seam of P0-S11 T04 (the M-test precedent, 02 §3.1): folder/.env (mode 600)
    made from the repository's `.env.example` with STD_DATA_DIR = the test's data folder, whose
    `releases/psl/` is a generated PSL release (03 §9) holding the ICANN rules `org` and `de`.
    `norm.registered_domain` reads the settings from the `.env` of the WORKING directory, so the
    record call runs with this folder as cwd — the only way a test may provide settings (no
    monkeypatching, and the gate's mutmut copy has no repository `.env`)."""
    data_dir = tmp_path / "data"
    folder = data_dir / "env"
    template = (REPO / ".env.example").read_text(encoding="utf-8").splitlines()
    lines = [
        f"STD_DATA_DIR={data_dir}" if ln.startswith("STD_DATA_DIR=") else ln for ln in template
    ]
    folder.mkdir(parents=True)
    env = folder / ".env"
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env.chmod(0o600)
    return folder


def _from_env(env_dir: Path, make):
    """Call `make()` with env_dir as the working directory (02 §3.1), restoring the cwd."""
    old = Path.cwd()
    os.chdir(env_dir)
    try:
        return make()
    finally:
        os.chdir(old)


# --------------------------------------------------------------------------- T90 ror.record


def test_P0_S09_T90_ror_record_maps_every_field_by_the_plan_rules(tmp_path: Path) -> None:
    from standard.refdata.loaders.ror import record

    write_psl_release(tmp_path / "data", "2026-01-01")  # generated PSL holding `org` (03 §9)
    raw: dict[str, Any] = {
        "id": "https://ror.org/0abcd1234",
        "names": [
            {"value": "Acme Central", "types": ["ror_display", "label"], "lang": "en"},
            {"value": "ACME", "types": ["acronym"]},
            {"value": "", "types": ["alias"], "lang": "de"},
            {"value": "Akme", "types": ["alias"], "lang": "tr"},
        ],
        "status": "inactive",
        "locations": [
            {"geonames_details": {"country_code": "DE", "country_name": "Germany"}},
            {"geonames_details": {}},
        ],
        "links": [
            {"type": "wikipedia", "value": "https://de.wikipedia.org/wiki/Acme"},
            {"type": "website", "value": "https://www.acme.org/a/b"},
            {"type": "website", "value": "https://other.example.org"},
        ],
        "external_ids": [
            {"type": "fundref", "all": ["FUND1"], "preferred": ""},
            {"type": "lei", "all": ["LEI1", "LEI2"], "preferred": ""},
            {"type": "wikidata", "all": ["WD-A"], "preferred": "WD-P"},
            {"type": "isni", "all": [], "preferred": ""},
        ],
        "relationships": [
            {"type": "child", "id": "https://ror.org/0child000"},
            {"type": "parent", "id": "https://ror.org/0parnt001"},
            {"type": "related", "id": "https://ror.org/0relat0001"},
            {"type": "parent", "id": "https://ror.org/0parnt002"},
        ],
    }
    # `norm.registered_domain` reads the settings from the `.env` of the working directory
    # (02 §3.1, the P0-S11 T04 M-test seam): the record call runs from the test's env folder.
    env_dir = _psl_env(tmp_path)
    old_cwd = Path.cwd()
    os.chdir(env_dir)
    try:
        rec = record(raw)
    finally:
        os.chdir(old_cwd)
    assert _view(rec) == (
        "https://ror.org/0abcd1234",
        "ror_org",
        "deprecated",  # plan: inactive -> deprecated
        [
            ("Acme Central", "en", "ror_display"),
            ("Acme Central", "en", "ror_label"),  # one name per type of a name (#258)
            ("ACME", None, "ror_acronym"),  # no lang in the file -> None
            ("Akme", "tr", "ror_alias"),  # the empty-valued alias is no name
        ],
        [
            ("parent", "ror", "https://ror.org/0parnt001"),
            ("parent", "ror", "https://ror.org/0parnt002"),  # child/related give no parent
        ],
        {
            "country": "DE",  # first location's country code
            "domain": "acme.org",  # first website link, PSL rule (the generated list holds org)
            "lei": "LEI1",  # preferred empty -> first of all
            "wikidata": "WD-P",  # preferred wins over all
            # fundref/isni are not stored; an empty all[] lei is no value
        },
    )
    assert rec.authority == "ror"


def test_P0_S09_T91_ror_record_active_and_empty_fields() -> None:
    from standard.refdata.loaders.ror import record

    rec = record(
        {
            "id": "https://ror.org/0effffff",
            "names": [{"value": "Solo", "types": ["ror_display"], "lang": None}],
            "status": "active",
            "locations": [],
            "links": [{"type": "wikipedia", "value": "https://de.wikipedia.org/wiki/Solo"}],
            "external_ids": [{"type": "lei", "all": [], "preferred": ""}],
            "relationships": [],
        }
    )
    assert _view(rec) == (
        "https://ror.org/0effffff",
        "ror_org",
        "active",  # withdrawn -> deprecated is the third arm, pinned by the status check test
        [("Solo", None, "ror_display")],
        [],
        {},  # no locations, no website link, no external id value
    )


def test_P0_S09_T92_ror_record_refuses_unknown_or_missing_parts() -> None:
    from standard.refdata.loaders import LoaderError
    from standard.refdata.loaders.ror import KEYS, record

    base: dict[str, Any] = {
        "id": "https://ror.org/0abcd1234",
        "names": [{"value": "N", "types": ["label"], "lang": "en"}],
        "status": "active",
        "locations": [],
        "links": [],
        "external_ids": [],
        "relationships": [],
    }
    for key in KEYS:
        raw = dict(base)
        del raw[key]
        with pytest.raises(LoaderError) as raised:
            record(raw)
        assert f"lacks the keys ['{key}']" in str(raised.value), str(raised.value)

    raw = dict(base, status="retired")
    with pytest.raises(LoaderError) as raised:
        record(raw)
    assert "status 'retired'" in str(raised.value), str(raised.value)

    raw = dict(base, names=[{"value": "N", "types": ["nickname"], "lang": "en"}])
    with pytest.raises(LoaderError) as raised:
        record(raw)
    assert "name type outside the known ones" in str(raised.value), str(raised.value)


def test_P0_S09_T93_ror_read_json_accepts_the_layout_and_refuses_the_rest(
    tmp_path: Path,
) -> None:
    from standard.refdata.loaders import LoaderError
    from standard.refdata.loaders.ror import parse, read_json

    records = [
        {
            "id": "https://ror.org/0a0000001",
            "names": [{"value": "A", "types": ["ror_display"], "lang": "en"}],
            "status": "active",
            "locations": [],
            "links": [],
            "external_ids": [],
            "relationships": [],
        },
        {
            "id": "https://ror.org/0b0000002",
            "names": [{"value": "B", "types": ["label"], "lang": "de"}],
            "status": "inactive",
            "locations": [],
            "links": [],
            "external_ids": [],
            "relationships": [],
        },
    ]
    folder = ror_folder(tmp_path / "ok", records)
    parsed = parse(folder)
    assert read_json(folder) == records
    assert parsed.rows == 2 and parsed.expected == 2 and len(parsed.records) == 2
    assert [r.external_id for r in parsed.records] == [
        "https://ror.org/0a0000001",
        "https://ror.org/0b0000002",
    ]
    assert [r.status for r in parsed.records] == ["active", "deprecated"]

    empty = tmp_path / "no-zip"
    empty.mkdir()
    with pytest.raises(LoaderError) as raised:
        read_json(empty)
    assert "must hold one ROR zip, it has []" in str(raised.value)

    two = tmp_path / "two-zips"
    ror_folder(two, records)
    (two / "second.zip").write_bytes(b"x")
    with pytest.raises(LoaderError) as raised:
        read_json(two)
    assert "must hold one ROR zip" in str(raised.value)

    def zip_with(name: str, members: dict[str, bytes]) -> Path:
        folder = tmp_path / name
        folder.mkdir()
        with zipfile.ZipFile(folder / f"{name}.zip", "w") as zf:
            for member, data in members.items():
                zf.writestr(member, data)
        return folder

    two_json = zip_with("two-json", {"v2.json": b"[]", "other.json": b"[]"})
    with pytest.raises(LoaderError) as raised:
        read_json(two_json)
    assert "must hold one v2 JSON member" in str(raised.value)

    only_v1 = zip_with("only-v1", {"ror-schema_v1.json": b"[]"})
    with pytest.raises(LoaderError) as raised:
        read_json(only_v1)
    assert "ror-schema_v1.json" in str(raised.value)

    not_array = zip_with("dict-root", {"v2.json": b'{"a": 1}'})
    with pytest.raises(LoaderError) as raised:
        read_json(not_array)
    assert "is a JSON dict, not an array" in str(raised.value)


# --------------------------------------------------------------------------- T94 gleif.records


def test_P0_S09_T94_gleif_records_build_names_status_attributes_by_the_rules(
    tmp_path: Path,
) -> None:
    from standard.refdata.loaders.gleif import parse

    rr = _rr_rows(
        [
            (PARENT_TYPE, "ACTIVE", "C1", "P1"),
            (PARENT_TYPE, "ACTIVE", "C1", "P1"),  # duplicate parent kept once
            (PARENT_TYPE, "INACTIVE", "C1", "P2"),  # kept as an rr_<type> attribute (#258)
            (OTHER_TYPE, "ACTIVE", "C1", "P3"),
            (OTHER_TYPE, "ACTIVE", "C1", "P3"),  # duplicate kept once
            (OTHER_TYPE, "INACTIVE", "C1", "P4"),  # status kept under the same plain key
            (PARENT_TYPE, "ACTIVE", "C9", "P1"),  # child not in lei2 -> no record for it
        ]
    )
    lei2 = _csv_bytes(
        LEI2_HEADER,
        [
            _row(
                "C1",
                legal=("Acme GmbH", "de"),
                other10=("Old Co", "ja", "PREVIOUS_LEGAL_NAME"),
                other2=("Acme alt", "en", "TRADING_OR_OPERATING_NAME"),
                translit=("Akme tr", "AUTO_ASCII_TRANSLITERATED_LEGAL_NAME"),
                country="DE",
                elf="A01",
                entity_status="ACTIVE",
                registration="ISSUED",
            ),
            [],  # a blank line: not a record
            _row("C2", other10=("Old Name", "fr", "PREVIOUS_LEGAL_NAME"), registration="RETIRED"),
            _row("C3", legal=("X", ""), registration="MERGED"),
        ],
        bom=True,  # the golden copy carries a UTF-8 BOM
    )
    parsed = parse(gleif_folder(tmp_path, lei2, rr))
    got = [_view(r) for r in parsed.stream or []]
    assert parsed.rows == 3 and parsed.expected == 3
    assert got == [
        (
            "C1",
            "gleif_lei",
            "active",
            [
                ("Acme GmbH", "de", "gleif_legal"),
                # group 2 before group 10: `numbered` orders the groups by number, not file order
                ("Acme alt", "en", "gleif_TRADING_OR_OPERATING_NAME"),
                ("Old Co", "ja", "gleif_PREVIOUS_LEGAL_NAME"),
                ("Akme tr", None, "gleif_translit_AUTO_ASCII_TRANSLITERATED_LEGAL_NAME"),
            ],
            [("parent", "gleif", "P1")],
            {
                "country": "DE",
                "elf": "A01",
                "entity_status": "ACTIVE",
                "registration_status": "ISSUED",
                "rr_IS_DIRECTLY_CONSOLIDATED_BY": ["P2"],
                "rr_IS_ULTIMATELY_CONSOLIDATED_BY": ["P3", "P4"],
            },
        ),
        (
            "C2",
            "gleif_lei",
            "deprecated",  # RETIRED: the plan's rule
            [("Old Name", "fr", "gleif_PREVIOUS_LEGAL_NAME")],
            [],
            {"registration_status": "RETIRED"},  # empty cells store no attribute
        ),
        (
            "C3",
            "gleif_lei",
            "deprecated",  # MERGED: the plan's rule
            [("X", None, "gleif_legal")],  # empty xmllang -> None
            [],
            {"registration_status": "MERGED"},
        ),
    ]


def test_P0_S09_T95_gleif_successor_column_and_format_errors(tmp_path: Path) -> None:
    from standard.refdata.loaders import LoaderError
    from standard.refdata.loaders.gleif import csv_rows, parse

    header = [*LEI2_HEADER, SUCCESSOR]
    rr_ok = _rr_rows([])  # header only: no relationships at all

    def lei2_rows(rows: list[tuple[list[str], str]]) -> bytes:
        return _csv_bytes(header, [[*r[0], r[1]] for r in rows])

    folder = tmp_path / "successor"
    gleif_folder(
        folder,
        lei2_rows(
            [
                (_row("S1", legal=("N1", "en"), registration="ISSUED"), "SUC-LEI-1"),
                (_row("S2", legal=("N2", "en"), registration="ISSUED"), ""),
            ]
        ),
        rr_ok,
    )
    got = [_view(r) for r in parse(folder).stream or []]
    assert got[0][5]["successor_lei"] == "SUC-LEI-1"
    assert "successor_lei" not in got[1][5]

    bad = tmp_path / "bad-field-count"
    gleif_folder(
        bad,
        _csv_bytes(LEI2_HEADER, [list(_row("C1")) + ["one field too many"]]),
        rr_ok,
    )
    with pytest.raises(LoaderError) as raised:
        list(parse(bad).stream or [])
    assert "row 1 has 16 fields, not 15" in str(raised.value)

    no_names = tmp_path / "no-name-columns"
    gleif_folder(
        no_names,
        _csv_bytes(LEI2_HEADER[:3] + LEI2_HEADER[-4:], [_row("C1", legal=("N", "en"))]),
        rr_ok,
    )
    with pytest.raises(LoaderError) as raised:
        list(parse(no_names).stream or [])
    assert "no OtherEntityName or TransliteratedOtherEntityName columns" in str(raised.value)

    no_type = tmp_path / "no-type-column"
    header_no_type = [c for c in LEI2_HEADER if not c.endswith(".type")]
    gleif_folder(
        no_type,
        _csv_bytes(header_no_type, [_row("C1", legal=("N", "en"), other2=("A", "en", "X"))]),
        rr_ok,
    )
    with pytest.raises(LoaderError) as raised:
        list(parse(no_type).stream or [])
    assert f"0 columns headed '{OTHER}.2.type'" in str(raised.value)

    empty_l = tmp_path / "empty-lei2"
    gleif_folder(empty_l, b"", rr_ok)
    with pytest.raises(LoaderError) as raised:
        list(parse(empty_l).stream or [])
    assert "the lei2 file is empty" in str(raised.value)

    empty_r = tmp_path / "empty-rr"
    gleif_folder(
        empty_r, _csv_bytes(LEI2_HEADER, [_row("C1", legal=("N", "en"))]), b""
    )
    with pytest.raises(LoaderError) as raised:
        list(parse(empty_r).stream or [])
    assert "the rr file is empty" in str(raised.value)

    wrong = tmp_path / "wrong-zips"
    wrong.mkdir()
    _write_zip_csv(wrong, "2026-lei2-a.csv.zip", b"a")
    _write_zip_csv(wrong, "2026-lei2-b.csv.zip", b"b")
    with pytest.raises(LoaderError) as raised:
        list(csv_rows(wrong, "lei2"))
    assert "must hold one `*-lei2-*.zip`" in str(raised.value)

    two_members = wrong / "two-members"
    two_members.mkdir()
    with zipfile.ZipFile(two_members / "x-lei2-y.csv.zip", "w") as zf:
        zf.writestr("a.csv", b"x")
        zf.writestr("b.csv", b"y")
    with pytest.raises(LoaderError) as raised:
        list(csv_rows(two_members, "lei2"))
    assert "must hold one CSV member" in str(raised.value)

    not_csv = wrong / "not-csv"
    not_csv.mkdir()
    with zipfile.ZipFile(not_csv / "x-lei2-y.csv.zip", "w") as zf:
        zf.writestr("a.txt", "x")
    with pytest.raises(LoaderError) as raised:
        list(csv_rows(not_csv, "lei2"))
    assert "must hold one CSV member" in str(raised.value)

    none = wrong / "no-zip"
    none.mkdir()
    with pytest.raises(LoaderError) as raised:
        list(csv_rows(none, "rr"))
    assert "must hold one `*-rr-*.zip`" in str(raised.value)
