"""Unit tests of standard.refdata.sources against reference-data-setup.md and the plan (P0-S06).

Expected values come from the documents: the `dl` lines of reference-data-setup.md §4, the §6
table and the authority list of 10-phase-0.md P0-S06 (L2). The registry is imported inside the
tests, so the first import happens in the contract test T01, which the mutation gate needs to see
reach the module (03 §6).
"""

from __future__ import annotations

import re
from urllib.parse import unquote

import pytest
from support.evidence import REPO

SETUP = (REPO / "docs" / "reference-data-setup.md").read_text(encoding="utf-8")
MIGRATION = REPO / "src" / "standard" / "migrations" / "stdref" / "0002_authorities.sql"

# 10-phase-0.md P0-S06: the authority codes, in the plan's order.
AUTHORITIES = [
    "esco",
    "isco08",
    "onet",
    "cip2020",
    "cip2010",
    "statcan_cip_iscedf",
    "iscedf2013",
    "isced2011",
    "isic5",
    "isic4",
    "nace2",
    "nace21",
    "naics2022",
    "naics2017",
    "gleif",
    "gleif_elf",
    "ror",
    "geonames",
    "cpe",
    "linguist",
    "iso639_3",
    "psl",
    "wikidata",
    "std_vocab",
]

# §4 `dl <folder> <version> <url>`: the folder name of §4 and its source code. Since decision-log
# #186 the folder is the registry's source code, which is the authority code (§4 intro), so each
# key's folder equals its code; the map still lists every (folder, version) pair §4 may contain.
FOLDER_TO_CODE = {
    ("onet", "31.0"): "onet",
    ("isco08", "08-2021"): "isco08",
    ("isic5", "5"): "isic5",
    ("isic4", "4"): "isic4",
    ("naics2022", "2022"): "naics2022",
    ("cip2020", "2020"): "cip2020",
    ("iscedf2013", "2013-v2.3"): "iscedf2013",
    ("isced2011", "2011"): "isced2011",
    ("gleif_elf", "1.6"): "gleif_elf",
    ("ror", "2.14"): "ror",
    ("iso639_3", "2026-07-22"): "iso639_3",
}
DATED_FOLDER_TO_CODE = {"cpe": "cpe", "linguist": "linguist", "psl": "psl"}  # `$(date +%F)`


def section4_downloads() -> list[tuple[str, str, str]]:
    """(folder, version, url) of every `dl` line of §4, with the shell variables expanded."""
    section = SETUP.split("## 4. Download procedures")[1].split("## 5.")[0]
    variables: dict[str, str] = {}
    found = []
    for raw in section.splitlines():
        line = raw.split("   #")[0].strip()
        if m := re.fullmatch(r"([A-Z])=(\S+?);?( .*)?", line):
            variables[m[1]] = m[2].rstrip(";")
        if not line.startswith("dl "):
            continue
        folder, version, url = line[3:].replace("$(date +%F)", "DATE").split(" ", 2)
        url = url.split(" &&")[0].strip('"')
        url = re.sub(r"\$([A-Z])", lambda v: variables[v[1]], url)
        found.append((folder, version, url))
    return found


def test_section4_parser_finds_the_downloads() -> None:
    downloads = section4_downloads()

    assert len(downloads) >= 25
    assert ("psl", "DATE", "https://publicsuffix.org/list/public_suffix_list.dat") in downloads


def test_every_dl_url_of_section4_is_in_the_registry() -> None:
    from standard.refdata.sources import SOURCES

    for folder, version, url in section4_downloads():
        if folder in DATED_FOLDER_TO_CODE:
            code = DATED_FOLDER_TO_CODE[folder]
            assert SOURCES[code].version is None, code
        elif folder == "geonames":
            continue  # a `for` loop in §4, checked below
        else:
            code = FOLDER_TO_CODE[(folder, version)]
            assert SOURCES[code].version == version, (folder, version)
        assert folder == code == SOURCES[code].authority_code, (folder, code)  # §4 intro, #186
        assert url in SOURCES[code].files, f"{url} (§4 `dl {folder} {version}`) is not in {code}"


def test_registry_files_are_all_in_section4() -> None:
    from standard.refdata.sources import GLEIF_API, SOURCES

    listed = {url for _, _, url in section4_downloads()}
    geonames = [
        "allCountries.zip",
        "alternateNamesV2.zip",
        "hierarchy.zip",
        "admin1CodesASCII.txt",
        "admin2Codes.txt",
        "countryInfo.txt",
        "readme.txt",
    ]
    listed |= {f"https://download.geonames.org/export/dump/{f}" for f in geonames}
    listed.add(GLEIF_API)
    registry = {url for s in SOURCES.values() for url in s.files}

    assert registry == listed


def test_manual_sources_are_esco_nace_and_the_bls_crosswalk() -> None:
    from standard.refdata.sources import SOURCES

    manual = {code for code, s in SOURCES.items() if s.manual}

    assert manual == {"esco", "nace2", "nace21", "soc_isco"}
    assert all(not SOURCES[code].files for code in manual)
    assert SOURCES["esco"].manual == "https://esco.ec.europa.eu/en/use-esco/download"
    assert SOURCES["soc_isco"].manual == "https://www.bls.gov/soc/"


def test_cadence_and_probe_follow_the_table_of_section6() -> None:
    from standard.refdata.sources import SOURCES

    expected = {  # (cadence, probe), §6 "Check" and "How the app detects a new version"
        "gleif": ("daily", "gleif_api"),
        "geonames": ("daily", "listing_date"),
        "cpe": ("daily", "last_modified"),
        "ror": ("weekly", "github_release"),
        "onet": ("monthly", "last_modified"),
        "esco": ("monthly", "page_version"),
        "linguist": ("monthly", "etag"),
        "psl": ("monthly", "etag"),
        "wikidata": ("monthly", "last_modified"),
        "isco08": ("quarterly", "last_modified"),
        "isic5": ("quarterly", "last_modified"),
        "naics2022": ("quarterly", "last_modified"),
        "cip2020": ("quarterly", "last_modified"),
        "gleif_elf": ("quarterly", "last_modified"),
        "iso639_3": ("quarterly", "last_modified"),
    }
    for code, (cadence, probe) in expected.items():
        assert (SOURCES[code].cadence, SOURCES[code].version_probe) == (cadence, probe), code


def test_source_refuses_an_unknown_cadence_or_probe() -> None:
    from standard.refdata.sources import Source

    ok = {
        "code": "x",
        "authority_code": "psl",
        "files": (),
        "manual": None,
        "cadence": "daily",
        "version_probe": "etag",
        "license": "l",
        "attribution": "a",
    }
    Source(**ok)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="cadence"):
        Source(**{**ok, "cadence": "hourly"})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="probe"):
        Source(**{**ok, "version_probe": "md5"})  # type: ignore[arg-type]


def migration_rows() -> list[tuple[int, str, str, str, str]]:
    text = MIGRATION.read_text(encoding="utf-8")
    cell = r"'((?:[^']|'')*)'"
    pattern = rf"\((\d+), {cell}, {cell}, {cell}, {cell}\)"
    return [
        (int(m[1]), m[2], m[3].replace("''", "'"), m[4].replace("''", "'"), m[5].replace("''", "'"))
        for m in re.finditer(pattern, text)
    ]


def test_migration_inserts_the_24_authorities_in_the_plans_order() -> None:
    rows = migration_rows()

    assert [r[1] for r in rows] == AUTHORITIES
    assert [r[0] for r in rows] == list(range(1, 25))
    assert all(r[2] and r[3] and r[4] for r in rows)


def test_registry_licence_and_attribution_equal_the_authority_rows() -> None:
    from standard.refdata.sources import SOURCES

    rows = {r[1]: r for r in migration_rows()}
    for code, source in SOURCES.items():
        assert source.authority_code in rows, code
        if code == source.authority_code:  # soc_isco has its own licence text
            assert (source.license, source.attribution) == (rows[code][3], rows[code][4]), code


def test_every_planned_authority_without_a_download_is_still_an_authority() -> None:
    from standard.refdata.sources import SOURCES

    with_source = {s.authority_code for s in SOURCES.values()}

    assert with_source <= set(AUTHORITIES)
    assert set(AUTHORITIES) - with_source == {
        "cip2010",
        "statcan_cip_iscedf",
        "naics2017",
        "std_vocab",
    }


def test_file_names_decode_like_the_plans_loaders_expect() -> None:
    from standard.refdata.fetch import file_name
    from standard.refdata.sources import SOURCES

    isco = SOURCES["isco08"]
    naics = SOURCES["naics2022"]
    iscedf = SOURCES["iscedf2013"]

    assert file_name(isco, isco.files[0]) == "ISCO-08 EN.csv"  # 10-phase-0.md P0-S07 table
    assert file_name(naics, naics.files[0]) == "2-6 digit_2022_Codes.xlsx"
    assert file_name(iscedf, iscedf.files[0]) == "ISCEDF13.xml"  # §4.5 renames it
    assert unquote("a%20b") == "a b"
