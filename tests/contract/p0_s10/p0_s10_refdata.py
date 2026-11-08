"""Shared helpers of the P0-S10 contract tests (10-phase-0.md P0-S10, GeoNames).

The staging-flow helpers of P0-S07 are reused, not copied (F5): a fresh migrated stdref per test,
`std refdata load` in a subprocess, the test's own SQL on `ref.*`
(`tests/contract/p0_s07/p0_s07_refdata.py`). This module adds the test's own readers of the
GeoNames dump files: `readme.txt`, `allCountries.zip`, `alternateNamesV2.zip` and `countryInfo.txt`.

The M test T06 (#205) uses a generated small release in GeoNames' real format (03 §9: generated,
never copied from real data) and the test's own statement of the alternate-name rules
(`alternate_kind`).

The real release comes from `STD_DATA_DIR/releases/geonames/<version>/` through the locked
`support.containers.release_dir` (03 §9), which fails with `release geonames/<version> missing`.
The GeoNames version is the fetch date (reference-data-setup §4.8, `V=$(date +%F)`), so it is not
fixed: the tests use the newest GeoNames folder with a `MANIFEST.json` (ISO dates sort as text).

Nothing here imports `standard.*`. Expected values come from the plan text and the release files,
read with the test's own minimal parsers (`zipfile`, `str.split`) (L2). The dump is tab-delimited
UTF-8 text without quoting (readme.txt), so a row is `line.split("\t")`, never `csv` (names may
hold quote characters). The two large files are streamed line by line over the zip member, never
read fully.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from random import Random
from typing import Any

import psycopg
import pycountry
from contract.p0_s07.p0_s07_refdata import write_sums_and_manifest
from support.containers import release_dir, std_data_dir
from support.gen import rand_name

SOURCE = "geonames"

# 10-phase-0.md P0-S10: the concept types.
FEATURE_TYPE = "geonames_feature"
COUNTRY_TYPE = "geonames_country"

# 10-phase-0.md P0-S10: the columns of alternateNamesV2, as the plan lists them.
PLAN_ALTERNATE_COLUMNS = [
    "alternateNameId",
    "geonameid",
    "isolanguage",
    "alternate name",
    "isPreferredName",
    "isShortName",
    "isColloquial",
    "isHistoric",
    "from",
    "to",
]

# 10-phase-0.md P0-S10 (#125): alternate names with these `isolanguage` values are excluded.
EXCLUDED_ISOLANGUAGE = ("link", "wkdt", "post")


def geonames_version() -> str:
    """The newest GeoNames version folder with a MANIFEST.json, or the placeholder `<date>` (then
    `release_dir` fails with `release geonames/<date> missing`)."""
    data_dir = std_data_dir()
    base = data_dir / "releases" / SOURCE if data_dir else None
    found = (
        sorted(p.name for p in base.iterdir() if (p / "MANIFEST.json").is_file())
        if base is not None and base.is_dir()
        else []
    )
    return found[-1] if found else "<date>"


def geonames_release() -> tuple[Path, str]:
    """(folder, version) of the GeoNames release, through the locked release_dir (03 §9)."""
    version = geonames_version()
    return release_dir(SOURCE, version), version


# --------------------------------------------------------------------------- readme.txt

_FIELD = re.compile(r"^([A-Za-z][A-Za-z0-9 ]*?)\s*:")


def _readme_fields(lines: list[str], heading: str) -> list[str]:
    """The field names of the readme table under the line that starts with `heading`: after the
    `---` underline, one `name : description` line per field up to the first blank line."""
    starts = [i for i, ln in enumerate(lines) if ln.strip().startswith(heading)]
    assert len(starts) == 1, f"readme.txt: expected one line starting {heading!r}, found {starts}"
    i = starts[0] + 1
    assert i < len(lines) and set(lines[i].strip()) == {"-"}, (
        f"readme.txt: no `---` underline below {heading!r}"
    )
    fields: list[str] = []
    for ln in lines[i + 1 :]:
        if not ln.strip():
            break
        m = _FIELD.match(ln)
        assert m, f"readme.txt: a line under {heading!r} is not `name : description`: {ln!r}"
        fields.append(m.group(1).strip())
    return fields


def readme_columns(folder: Path) -> dict[str, list[str]]:
    """{"allCountries": [...], "alternateNamesV2": [...]}: the column lists of readme.txt, in file
    order. allCountries uses the main 'geoname' table ("allCountries.zip : all countries combined
    in one file, see 'geoname' table for columns"); alternateNamesV2 uses 'alternate names'."""
    lines = (folder / "readme.txt").read_text(encoding="utf-8").splitlines()
    return {
        "allCountries": _readme_fields(lines, "The main 'geoname' table has the following fields"),
        "alternateNamesV2": _readme_fields(lines, "The table 'alternate names'"),
    }


# --------------------------------------------------------------------------- the dump files


def tsv_rows(zip_path: Path, member: str) -> Iterator[list[str]]:
    """The rows of `member` in `zip_path`, streamed: one `split("\\t")` per line, UTF-8, the line
    end removed. Empty lines are not rows."""
    with zipfile.ZipFile(zip_path) as zf:
        names = [i.filename for i in zf.infolist() if not i.is_dir()]
        assert member in names, f"{zip_path.name}: no member {member!r}; members are {names}"
        with zf.open(member) as raw:
            for line in io.TextIOWrapper(raw, encoding="utf-8", newline="\n"):
                line = line.rstrip("\n").rstrip("\r")
                if line:
                    yield line.split("\t")


def all_countries(folder: Path) -> Iterator[list[str]]:
    return tsv_rows(folder / "allCountries.zip", "allCountries.txt")


def alternate_names(folder: Path) -> Iterator[list[str]]:
    return tsv_rows(folder / "alternateNamesV2.zip", "alternateNamesV2.txt")


def country_info(folder: Path) -> tuple[list[str], list[list[str]]]:
    """(header, data rows) of countryInfo.txt. Comment lines start with `#`; the header is the last
    comment line (`#ISO<TAB>ISO3<TAB>...`), without its `#`."""
    header: list[str] = []
    rows: list[list[str]] = []
    for line in (folder / "countryInfo.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            header = line[1:].split("\t")
        elif line.strip():
            rows.append(line.split("\t"))
    assert header[:3] == ["ISO", "ISO3", "ISO-Numeric"] and "geonameid" in header, (
        f"countryInfo.txt: the last comment line is not the column header: {header}"
    )
    assert all(len(r) == len(header) for r in rows), (
        f"countryInfo.txt: rows with a field count other than the header's {len(header)}: "
        f"{sorted({len(r) for r in rows})}"
    )
    return header, rows


# --------------------------------------------------------------------------- SQL

CONCEPTS_SQL = (
    "SELECT ec.external_id, ec.concept_type, v.content "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "WHERE a.code = %s AND v.release_id = %s AND ec.external_id = ANY(%s)"
)

# Names of the release's concepts per kind, read from the stored ConceptRecord (P0-S07).
KIND_COUNT_SQL = (
    "SELECT n.value->>'kind' AS kind, count(*) "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') AS n(value) "
    "WHERE a.code = %s AND v.release_id = %s "
    "GROUP BY 1 ORDER BY 1"
)


def concepts(ref_url: str, release_id: int, external_ids: list[str]) -> dict[str, dict[str, Any]]:
    """external_id -> {concept_type, content (the stored ConceptRecord)} of a GeoNames release."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(CONCEPTS_SQL, [SOURCE, release_id, external_ids]).fetchall()
    found: dict[str, dict[str, Any]] = {}
    for external_id, concept_type, content in rows:
        assert isinstance(content, dict), (
            f"external_concept_version.content of {external_id!r} is not a JSON object "
            "(a ConceptRecord, P0-S07)"
        )
        found[external_id] = {"concept_type": concept_type, "content": content}
    return found


def name_kind_counts(ref_url: str, release_id: int) -> dict[str, int]:
    """kind -> number of names of that kind over every concept of the release."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(KIND_COUNT_SQL, [SOURCE, release_id]).fetchall()
    return {str(k): int(n) for k, n in rows}


# --------------------------------------------------------------------------- generated (T06)

# readme.txt: the columns of the 'geoname' table (allCountries), as the readme spells them.
GEONAME_COLUMNS = [
    "geonameid",
    "name",
    "asciiname",
    "alternatenames",
    "latitude",
    "longitude",
    "feature class",
    "feature code",
    "country code",
    "cc2",
    "admin1 code",
    "admin2 code",
    "admin3 code",
    "admin4 code",
    "population",
    "elevation",
    "dem",
    "timezone",
    "modification date",
]

# countryInfo.txt: the column header (its last comment line, without the `#`).
COUNTRY_INFO_COLUMNS = [
    "ISO",
    "ISO3",
    "ISO-Numeric",
    "fips",
    "Country",
    "Capital",
    "Area(in sq km)",
    "Population",
    "Continent",
    "tld",
    "CurrencyCode",
    "CurrencyName",
    "Phone",
    "Postal Code Format",
    "Postal Code Regex",
    "Languages",
    "geonameid",
    "neighbours",
    "EquivalentFipsCode",
]

# 10-phase-0.md P0-S10: the codes that become `geonames_code_<x>` names.
CODE_ISOLANGUAGE = ("iata", "icao", "unlc", "abbr")
_PLAIN_LANGS = ("", "en", "de", "fr", "ja", "ru", "ar", "zh-CN", "fr_1793")


def alternate_kind(
    lang: str, text: str, pref: str, short: str, colloq: str, hist: str
) -> str | None:
    """The kind of an alternateNamesV2 row by 10-phase-0.md P0-S10, the rules in their listed order,
    first match wins (#208); None = excluded. A row with both isPreferredName and isShortName that
    reaches the last rule is `geonames_alt_preferred` (#259, preferred wins)."""
    if text == "":
        return None  # #210, counted in counts.excluded
    if lang in EXCLUDED_ISOLANGUAGE:
        return None  # #125
    if lang in CODE_ISOLANGUAGE:
        return f"geonames_code_{lang}"
    if colloq == "1":
        return "geonames_colloquial"
    if hist == "1":
        return "geonames_historic"
    if pref == "1":
        return "geonames_alt_preferred"
    if short == "1":
        return "geonames_alt_short"
    return "geonames_alt"


# One generated alternate-name case per rule boundary: (isolanguage, or None for a random plain
# language; the text maker of `_text`; the flags pref/short/colloq/hist, None = random).
_CASES: list[tuple[str | None, str, tuple[str | None, str | None, str | None, str | None]]] = [
    (None, "empty", ("", "", "1", "")),  # empty and colloquial: excluded first (#210)
    (None, "empty", (None, None, None, None)),
    ("link", "url", (None, None, "1", None)),  # excluded before colloquial (#125)
    ("wkdt", "qid", (None, None, None, "1")),
    ("post", "postal", ("1", None, None, None)),
    ("iata", "code3", (None, None, "1", None)),  # a code before colloquial
    ("icao", "code4", (None, None, None, "1")),  # a code before historic
    ("unlc", "unlocode", ("1", "", None, None)),
    ("abbr", "abbr", ("", "1", None, None)),
    (None, "name", (None, None, "1", "1")),  # colloquial before historic
    (None, "name", ("1", None, "1", "")),  # colloquial before preferred
    (None, "name", ("1", "", "", "1")),  # historic before preferred
    (None, "name", ("", "1", "", "1")),  # historic before short
    (None, "name", ("1", "", "", "")),
    (None, "name", ("", "1", "", "")),
    (None, "name", ("", "", "", "")),
    (None, "name", ("1", "1", "", "")),  # both flags: preferred wins (#259)
]

_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _text(r: Random, maker: str, cc: str) -> str:
    if maker == "empty":
        return ""
    if maker == "url":
        return f"https://en.wikipedia.org/wiki/{rand_name(r).replace(' ', '_')}"
    if maker == "qid":
        return f"Q{r.randint(1, 130_000_000)}"
    if maker == "postal":
        return f"{r.randint(1000, 99999)}"
    if maker == "code3":
        return "".join(r.choice(_UPPER) for _ in range(3))
    if maker == "code4":
        return "".join(r.choice(_UPPER) for _ in range(4))
    if maker == "unlocode":
        return cc + "".join(r.choice(_UPPER) for _ in range(3))
    if maker == "abbr":
        return "".join(r.choice(_UPPER) for _ in range(r.randint(2, 4)))
    return rand_name(r)


def _flag(r: Random, forced: str | None) -> str:
    return forced if forced is not None else r.choice(("1", "", "", ""))


def _ascii(r: Random) -> str:
    return " ".join(
        "".join(r.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(r.randint(3, 9))).capitalize()
        for _ in range(r.randint(1, 3))
    )


def write_geonames_release(data_dir: Path, version: str, r: Random) -> dict[str, Any]:
    """A generated geonames release in the real dump format (readme.txt column tables;
    allCountries.zip and alternateNamesV2.zip with their `.txt` members, tab-separated UTF-8 with
    LF; hierarchy.zip; admin1CodesASCII.txt; admin2Codes.txt; countryInfo.txt with `#` comment lines
    and CRLF), plus `SHA256SUMS` and `MANIFEST.json`.

    One country (a random ISO 3166-1 code from pycountry) with a PCLI feature, an ADM1 and an ADM2
    feature and a few populated places. Every case of `_CASES` occurs on the first place, the other
    features get random cases; one row is repeated with a new alternateNameId (duplicates kept,
    #208). Returns {"country": geonameid, "iso": (alpha2, alpha3), "concepts": {geonameid:
    concept_type}, "names": {geonameid: Counter((text, kind))}, "both_flags": [(geonameid, text)]
    of the rows with both isPreferredName and isShortName that reach the last rule (#259),
    "excluded_empty": n, "excluded_isolanguage": n, "parents": {geonameid: [parent geonameid]},
    "attributes": {geonameid: {country, admin1, feature_code, and iso_alpha2/iso_alpha3 on the
    country}}} by the plan's rules (`alternate_kind`, the parent rule), the test's own oracle."""
    folder = data_dir / "releases" / SOURCE / version
    folder.mkdir(parents=True)
    country = r.choice(list(pycountry.countries))
    cc, cc3 = country.alpha_2, country.alpha_3
    gids = r.sample(range(1, 13_000_000), 8)
    c_gid, a1_gid, a2_gid, places = gids[0], gids[1], gids[2], gids[3:]
    features = [(c_gid, "A", "PCLI", "00", ""), (a1_gid, "A", "ADM1", "01", "")]
    features += [(a2_gid, "A", "ADM2", "01", "001")]
    features += [(g, "P", "PPL", "01", "") for g in places[:-1]]
    features += [(places[-1], "P", "PPL", "02", "")]  # no admin1 row for 02: parent = country

    alt_rows: list[list[str]] = []
    names: dict[str, Counter[tuple[str, str]]] = {}
    excluded = Counter[str]()
    both_flags: list[tuple[str, str]] = []
    alt_id = r.randint(1, 1_000_000)
    for i, (gid, *_rest) in enumerate(features):
        cases = list(_CASES) if i == 3 else [r.choice(_CASES) for _ in range(r.randint(2, 8))]
        for lang, maker, forced in cases:
            lang = lang if lang is not None else r.choice(_PLAIN_LANGS)
            pref, short, colloq, hist = (_flag(r, f) for f in forced)
            text = _text(r, maker, cc)
            frm, to = (str(r.randint(1500, 1900)), str(r.randint(1901, 2000))) if hist else ("", "")
            alt_id += r.randint(1, 50)
            alt_rows.append([str(alt_id), str(gid), lang, text, pref, short, colloq, hist, frm, to])
    # A repeated name: a loaded row again under a new alternateNameId (one name per row, #208).
    loaded = [x for x in alt_rows if alternate_kind(*x[2:8]) is not None]
    alt_rows.append([str(alt_id + 1), *r.choice(loaded)[1:]])
    r.shuffle(alt_rows)

    ac_rows: list[list[str]] = []
    for gid, fclass, fcode, a1, a2 in features:
        name, ascii_name = rand_name(r) + " é", _ascii(r)
        found = Counter({(name, "geonames_name"): 1})
        found[(ascii_name, "geonames_ascii")] += 1
        own = [x for x in alt_rows if x[1] == str(gid)]
        for x in own:
            kind = alternate_kind(x[2], x[3], x[4], x[5], x[6], x[7])
            if kind is None:
                excluded["excluded_empty" if x[3] == "" else "excluded_isolanguage"] += 1
            else:
                found[(x[3], kind)] += 1
                if kind == "geonames_alt_preferred" and x[5] == "1":
                    both_flags.append((str(gid), x[3]))
        if gid == c_gid:
            found[(cc, "iso3166_code")] += 1
            found[(cc3, "iso3166_code")] += 1
        names[str(gid)] = found
        shown = ",".join(x[3] for x in own if x[3] and x[2] not in EXCLUDED_ISOLANGUAGE)
        ac_rows.append(
            [
                str(gid),
                name,
                ascii_name,
                shown,
                f"{r.uniform(-80, 80):.5f}",
                f"{r.uniform(-170, 170):.5f}",
                fclass,
                fcode,
                cc,
                "",
                a1,
                a2,
                "",
                "",
                str(r.randint(0, 3_000_000)),
                r.choice(("", str(r.randint(0, 3000)))),
                str(r.randint(0, 3000)),
                "Etc/UTC",
                f"2026-{r.randint(1, 9):02d}-{r.randint(1, 28):02d}",
            ]
        )
    r.shuffle(ac_rows)

    def tsv(rows: list[list[str]], end: str = "\n") -> bytes:
        return "".join("\t".join(row) + end for row in rows).encode("utf-8")

    with zipfile.ZipFile(folder / "allCountries.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("allCountries.txt", tsv(ac_rows))
    with zipfile.ZipFile(folder / "alternateNamesV2.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        langs = [["ISO 639-3", "ISO 639-2", "ISO 639-1", "Language Name"]]
        langs += [["eng", "eng", "en", "English"], ["deu", "ger", "de", "German"]]
        zf.writestr("iso-languagecodes.txt", tsv(langs, "\r\n"))
        zf.writestr("alternateNamesV2.txt", tsv(alt_rows))
    hierarchy = [[str(c_gid), str(a1_gid), "ADM"], [str(a1_gid), str(a2_gid), "ADM"]]
    hierarchy += [[str(a1_gid), str(places[0]), "ADM"], [str(places[1]), str(places[2]), ""]]
    # places[0] has a second ADM parent, and its first ADM pair is repeated (the real file repeats
    # 323 ADM pairs, red team F1): the parents are a1 and a2, each once.
    hierarchy += [[str(a2_gid), str(places[0]), "ADM"], [str(a1_gid), str(places[0]), "ADM"]]
    with zipfile.ZipFile(folder / "hierarchy.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("hierarchy.txt", tsv(hierarchy))
    (folder / "admin1CodesASCII.txt").write_bytes(
        tsv([[f"{cc}.01", rand_name(r), _ascii(r), str(a1_gid)]])
    )
    (folder / "admin2Codes.txt").write_bytes(
        tsv([[f"{cc}.01.001", rand_name(r), _ascii(r), str(a2_gid)]])
    )
    info = [cc, cc3, country.numeric, cc, rand_name(r), rand_name(r), "1000", "100000"]
    info += ["EU", f".{cc.lower()}", "EUR", "Euro", "33", "#####", "^(\\d{5})$", "fr-FR"]
    info += [str(c_gid), "", ""]
    comments = ["# GeoNames countryInfo (generated by tests/contract/p0_s10)", "#", "#"]
    lines = [*comments, "#" + "\t".join(COUNTRY_INFO_COLUMNS), "\t".join(info)]
    (folder / "countryInfo.txt").write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))

    def table(heading: str, columns: list[str]) -> list[str]:
        return [heading, "-" * len(heading), *(f"{c:<17} : column {c}" for c in columns), ""]

    readme = ["Readme for GeoNames Gazetteer extract (generated by tests/contract/p0_s10)", ""]
    readme += table("The main 'geoname' table has the following fields :", GEONAME_COLUMNS)
    readme += ["", "AdminCodes:", "generated", "", ""]
    readme += table("The table 'alternate names' :", PLAN_ALTERNATE_COLUMNS)
    (folder / "readme.txt").write_text("\n".join(readme) + "\n", encoding="utf-8")
    write_sums_and_manifest(folder, SOURCE, version)

    adm_parents: dict[str, list[str]] = {}
    for parent, child, kind in hierarchy:
        if kind == "ADM" and parent != child and parent not in adm_parents.get(child, []):
            adm_parents.setdefault(child, []).append(parent)
    expected_parents: dict[str, list[str]] = {}
    expected_attributes: dict[str, dict[str, str]] = {}
    for gid, fclass, fcode, a1, _a2 in features:
        # Plan: ADM rows give the parents (each once); without a row the admin1 feature of
        # `<country>.<admin1 code>`, else the country (never the concept itself).
        fallback = a1_gid if a1 == "01" else c_gid
        derived = [] if fallback == gid else [str(fallback)]
        expected_parents[str(gid)] = adm_parents.get(str(gid)) or derived
        expected_attributes[str(gid)] = {
            "country": cc,
            "admin1": a1,
            "feature_code": f"{fclass}.{fcode}",
        }
    expected_attributes[str(c_gid)] |= {"iso_alpha2": cc, "iso_alpha3": cc3}

    concept_types = {str(g): FEATURE_TYPE for g, *_ in features}
    concept_types[str(c_gid)] = COUNTRY_TYPE
    return {
        "country": str(c_gid),
        "iso": (cc, cc3),
        "concepts": concept_types,
        "names": names,
        "both_flags": both_flags,
        "parents": expected_parents,
        "attributes": expected_attributes,
        **{k: excluded[k] for k in ("excluded_empty", "excluded_isolanguage")},
    }
