"""Unit tests of `standard.refdata.loaders.geonames` and the streaming path of `stage`
(10-phase-0.md P0-S10) on tiny releases in the real dump format, worked out by hand. The contract
tests load the real release (T02-T05) or a generated one (T06)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from release_files import write_release
from stage_db import fresh_stdref, load, out, query
from support.containers import PgServer, WorkDb

from standard.refdata import stage
from standard.refdata.loaders import LoaderError, geonames

ALT_FIELDS = geonames.COLUMNS["alternateNamesV2"]
GEO_FIELDS = geonames.COLUMNS["allCountries"]


def readme() -> str:
    def table(heading: str, cols: list[str]) -> list[str]:
        return [heading + " :", "-" * 20, *(f"{c:<17} : x" for c in cols), ""]

    lines = ["Readme", ""]
    lines += table(geonames.README_HEADINGS["allCountries"], GEO_FIELDS)
    lines += table(geonames.README_HEADINGS["alternateNamesV2"], ALT_FIELDS)
    return "\n".join(lines) + "\n"


def zipped(member: str, rows: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(member, "".join("\t".join(r) + "\n" for r in rows))
    return buf.getvalue()


def feature(gid: str, name: str, cls: str, code: str, cc: str, a1: str) -> list[str]:
    row = [""] * len(GEO_FIELDS)
    row[0], row[1], row[2] = gid, name, name.lower()
    row[6], row[7], row[8], row[10], row[14] = cls, code, cc, a1, "1000"
    return row


def alt(gid: str, lang: str, text: str, pref: str = "", colloq: str = "") -> list[str]:
    return ["1", gid, lang, text, pref, "", colloq, "", "", ""]


def files(
    features: list[list[str]], alts: list[list[str]], hierarchy: list[list[str]]
) -> dict[str, bytes]:
    info = "\t".join(["ISO", "ISO3", "ISO-Numeric", "geonameid"])
    return {
        "readme.txt": readme().encode(),
        "allCountries.zip": zipped("allCountries.txt", features),
        "alternateNamesV2.zip": zipped("alternateNamesV2.txt", alts),
        "hierarchy.zip": zipped("hierarchy.txt", hierarchy),
        "admin1CodesASCII.txt": b"XX.01\tState\tState\t20\n",
        "countryInfo.txt": f"# comment\n#{info}\nXX\tXXX\t999\t10\n".encode(),
    }


# XX is the country (10), 20 its admin1 state, 30 and 31 cities (31 has an ADM row, 30 none).
FEATURES = [
    feature("10", "Xland", "A", "PCLI", "XX", ""),
    feature("20", "State", "A", "ADM1", "XX", "01"),
    feature("30", "Town", "P", "PPL", "XX", "01"),
    feature("31", "Village", "P", "PPL", "XX", "01"),
]
HIERARCHY = [
    ["20", "31", "ADM"],
    ["30", "31", "contains"],
    ["99", "31", "ADM"],
    ["20", "98", "ADM"],
]


def test_alternate_kind_applies_the_rules_in_their_order() -> None:
    kind = geonames.alternate_kind
    assert kind("en", "", "1", "", "1", "1") is None  # empty first (#210)
    assert kind("link", "http://x", "", "", "1", "") is None  # excluded before colloquial (#125)
    assert kind("iata", "ABC", "1", "1", "1", "1") == "geonames_code_iata"
    assert kind("de", "x", "1", "1", "1", "1") == "geonames_colloquial"
    assert kind("de", "x", "1", "1", "", "1") == "geonames_historic"
    assert kind("de", "x", "1", "1", "", "") == "geonames_alt_preferred"
    assert kind("de", "x", "", "1", "", "") == "geonames_alt_short"
    assert kind("", "x", "", "", "", "") == "geonames_alt"


def test_a_feature_without_an_adm_row_gets_its_admin1_then_its_country() -> None:
    admin1, country_of = {"XX.01": "20"}, {"XX": "10"}
    assert geonames.derived_parent("30", "XX", "01", admin1, country_of) == ["20"]
    assert geonames.derived_parent("20", "XX", "01", admin1, country_of) == ["10"]  # itself
    assert geonames.derived_parent("40", "XX", "", admin1, country_of) == ["10"]
    assert geonames.derived_parent("10", "XX", "", admin1, country_of) == []
    assert geonames.derived_parent("50", "", "", admin1, country_of) == []


def test_the_readme_must_list_the_columns_the_parser_reads(tmp_path: Path) -> None:
    folder = write_release(tmp_path, "geonames", "v", files(FEATURES, [], HIERARCHY))
    geonames.check_readme(folder)
    (folder / "readme.txt").write_text(readme().replace("population ", "pop "), encoding="utf-8")
    with pytest.raises(LoaderError, match="readme.txt lists the columns .* Fix: stop and ask"):
        geonames.check_readme(folder)


def test_a_row_with_the_wrong_field_count_stops_the_load(tmp_path: Path) -> None:
    folder = write_release(tmp_path, "geonames", "v", files(FEATURES, [["1", "2", "3"]], []))
    with pytest.raises(LoaderError, match="a row with 3 fields, not 10"):
        list(geonames.records(folder, stage.Parsed(records=[], crosswalks=[], rows=0, expected=0)))


def test_records_of_a_tiny_release(tmp_path: Path) -> None:
    alts = [
        alt("30", "en", "Townie", pref="1"),
        alt("30", "link", "http://x"),
        alt("10", "iata", "XXX"),
        alt("30", "de", ""),
        alt("77", "en", "Nowhere"),  # a geonameid allCountries lacks: never loaded
    ]
    folder = write_release(tmp_path, "geonames", "v", files(FEATURES, alts, HIERARCHY))
    parsed = geonames.parse(folder)
    assert parsed.stream is not None
    got = {r.external_id: r for r in parsed.stream}
    assert parsed.rows == parsed.expected == 4
    assert parsed.excluded == 2  # the link row and the empty name
    assert {k: v.concept_type for k, v in got.items()} == {
        "10": "geonames_country", "20": "geonames_feature", "30": "geonames_feature",
        "31": "geonames_feature",
    }  # fmt: skip
    # 31: its ADM row gives the parent 20; the ADM rows with an unknown parent or child and the
    # row of another type are dropped. 30: no row, so the admin1 feature.
    assert got["31"].parents == ["20"]
    assert got["30"].parents == ["20"]
    assert got["20"].parents == ["10"]
    assert got["10"].parents == []
    assert [(n.text, n.kind, n.lang) for n in got["30"].names] == [
        ("Town", "geonames_name", None),
        ("town", "geonames_ascii", None),
        ("Townie", "geonames_alt_preferred", "en"),
    ]
    assert [(n.text, n.kind, n.lang) for n in got["10"].names] == [
        ("Xland", "geonames_name", None),
        ("xland", "geonames_ascii", None),
        ("XXX", "geonames_code_iata", None),
        ("XX", "iso3166_code", None),
        ("XXX", "iso3166_code", None),
    ]
    assert got["10"].attributes == {
        "feature_code": "A.PCLI", "iso_alpha2": "XX", "iso_alpha3": "XXX", "country": "XX",
    }  # fmt: skip
    assert got["30"].attributes == {"country": "XX", "admin1": "01", "feature_code": "P.PPL"}


def test_a_country_that_allcountries_lacks_stops_the_load(tmp_path: Path) -> None:
    folder = write_release(tmp_path, "geonames", "v", files(FEATURES[1:], [], []))
    parsed = geonames.parse(folder)
    assert parsed.stream is not None
    with pytest.raises(LoaderError, match=r"names geonameids \['10'\] that allCountries does not"):
        list(parsed.stream)


def test_a_streamed_release_loads_and_counts(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(
        data, "geonames", "v1", files(FEATURES, [alt("30", "link", "http://x")], HIERARCHY)
    )
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r = load(env, "geonames", "v1")
        [(status, counts)] = query(
            ref_url, "SELECT status::text, counts FROM ref.authority_release"
        )
        [(n,)] = query(ref_url, "SELECT count(*) FROM ref.external_concept")
    assert r.returncode == 0, out(r)
    assert "4 concepts" in r.stdout
    assert (status, n) == ("active", 4)
    assert (counts["records"], counts["rows"], counts["excluded"]) == (4, 4, 1)
    assert counts["errors"] == []


def test_a_duplicate_geonameid_rejects_a_streamed_release(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(data, "geonames", "v1", files([*FEATURES, FEATURES[2]], [], []))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r = load(env, "geonames", "v1")
        [(status, counts)] = query(
            ref_url, "SELECT status::text, counts FROM ref.authority_release"
        )
        tables = query(ref_url, "SELECT relname FROM pg_class WHERE relname LIKE 'stage_%'")
    assert r.returncode == 1
    assert "duplicate external_id '30' of geonames (2 times)" in r.stderr
    assert status == "rejected" and tables == []
    assert counts["errors_count"] == 1


def test_a_blank_name_rejects_a_streamed_release(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(
        data, "geonames", "v1", files([*FEATURES, feature("40", " ", "P", "PPL", "XX", "")], [], [])
    )
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r = load(env, "geonames", "v1")
    assert r.returncode == 1
    assert "blank geonames_name name of '40' (geonames)" in r.stderr


def test_a_damaged_zip_rejects_a_streamed_release_with_the_fix(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    f = files(FEATURES, [], [])
    f["alternateNamesV2.zip"] = b"not a zip"
    write_release(data, "geonames", "v1", f)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r = load(env, "geonames", "v1")
        [(status,)] = query(ref_url, "SELECT status::text FROM ref.authority_release")
    assert r.returncode == 1 and status == "rejected"
    assert "BadZipFile" in r.stderr and "Fix: fetch the release again" in r.stderr
    assert "Traceback" not in out(r)
