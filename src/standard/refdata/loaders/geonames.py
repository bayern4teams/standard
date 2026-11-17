"""GeoNames loader (10-phase-0.md P0-S10): `allCountries.zip`, `alternateNamesV2.zip`,
`hierarchy.zip`, `admin1CodesASCII.txt`, `countryInfo.txt` and `readme.txt` of one release folder.

The dump has 13M features and 19M alternate names, so the loader streams: `parse` returns a
`Parsed` with a record stream (see `stage.Parsed.stream`). The alternate names are not sorted by
feature, so the first pass stores them in a temporary SQLite file keyed by geonameid, and the
second pass reads `allCountries` and looks each feature's names up there. Memory stays flat.

Reading order: 1. `hierarchy` and the small files; 2. `allCountries` (first column only), to know
which parents exist; 3. `alternateNamesV2` into SQLite; 4. `allCountries` again, one record per row.
"""

from __future__ import annotations

import io
import sqlite3
import tempfile
import zipfile
from collections.abc import Generator, Iterable, Iterator
from pathlib import Path

from standard.refdata.loaders import LoaderError, columns
from standard.refdata.stage import ConceptRecord, Delta, Name, Parsed

AUTHORITY = "geonames"

# The column lists of readme.txt, in file order, names as the readme spells them (#209). `parse`
# compares them with the readme of the release; T01 compares them too.
COLUMNS = {
    "allCountries": [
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
    ],
    "alternateNamesV2": [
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
    ],
}
# The heading above each table in readme.txt.
README_HEADINGS = {
    "allCountries": "The main 'geoname' table has the following fields",
    "alternateNamesV2": "The table 'alternate names'",
}

EXCLUDED_LANGUAGES = ("link", "wkdt", "post")  # #125
CODE_LANGUAGES = ("iata", "icao", "unlc", "abbr")
BATCH = 50_000


def alternate_kind(
    lang: str, text: str, pref: str, short: str, colloq: str, hist: str
) -> str | None:
    """The kind of one alternateNamesV2 row; None = excluded. The rules apply in their listed
    order, first match wins (#208)."""
    if text == "" or lang in EXCLUDED_LANGUAGES:  # an empty name is a documented exclusion (#210)
        return None
    if lang in CODE_LANGUAGES:
        return f"geonames_code_{lang}"
    if colloq == "1":
        return "geonames_colloquial"
    if hist == "1":
        return "geonames_historic"
    # ponytail: the plan gives no rule for a row with both flags; preferred wins (owner question
    # P0-S10-b, recommended answer). Upgrade path: two names, or the owner's rule.
    if pref == "1":
        return "geonames_alt_preferred"
    if short == "1":
        return "geonames_alt_short"
    return "geonames_alt"


def alternate_fields(row: list[str]) -> tuple[str, str, str | None, str] | None:
    """(geonameid, kind, lang, text) of one alternateNamesV2 row; None = excluded. A code is not in
    a language."""
    _, gid, lang, text, pref, short, colloq, hist, _, _ = row
    kind = alternate_kind(lang, text, pref, short, colloq, hist)
    if kind is None:
        return None
    return gid, kind, None if kind.startswith("geonames_code_") else lang or None, text


def name_of(text: str, kind: str, lang: str | None = None) -> Name:
    """ponytail: `model_construct` skips pydantic's validation, which costs 30 of the 70 us a record
    takes (13.5M records); every value here is a str by construction. Upgrade path: validate."""
    return Name.model_construct(text=text, lang=lang, kind=kind)


def missing(path: Path) -> LoaderError:
    return LoaderError(
        f"{path.name} is missing from the release. Fix: run `std refdata fetch` again or ask the "
        "owner to register the file"
    )


def split_rows(lines: Iterable[str], member: str, width: int | None) -> Iterator[list[str]]:
    """The rows of tab-separated text lines (UTF-8, LF; names may hold quote characters, so no csv
    module). Empty lines are not rows. With `width`, a row with another field count stops the
    load."""
    for line in lines:
        line = line.rstrip("\n").rstrip("\r")
        if not line:
            continue
        row = line.split("\t")
        if width is not None and len(row) != width:
            raise LoaderError(
                f"{member} has a row with {len(row)} fields, not {width}: {row[:3]}. "
                "Fix: stop and ask the owner; the file format changed"
            )
        yield row


def zip_rows(folder: Path, archive: str, member: str, width: int | None) -> Iterator[list[str]]:
    """The rows of a tab-separated text member of a zip, streamed (see `split_rows`)."""
    path = folder / archive
    if not path.is_file():
        raise missing(path)
    with zipfile.ZipFile(path) as zf:
        if member not in zf.namelist():
            raise LoaderError(
                f"{archive} has no member {member!r} (it has {zf.namelist()}). Fix: stop and ask "
                "the owner; the file format changed"
            )
        with zf.open(member) as raw:
            yield from split_rows(
                io.TextIOWrapper(raw, encoding="utf-8", newline="\n"), member, width
            )


def text_rows(path: Path) -> list[list[str]]:
    """The non-comment, non-empty tab-separated lines of a small text file."""
    if not path.is_file():
        raise missing(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ln.split("\t") for ln in lines if ln.strip() and not ln.startswith("#")]


def check_readme(folder: Path) -> None:
    """The column layout comes from readme.txt (10-phase-0.md P0-S10): the release's readme must
    list the columns the parser reads."""
    path = folder / "readme.txt"
    if not path.is_file():
        raise missing(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    for name, heading in README_HEADINGS.items():
        starts = [i for i, ln in enumerate(lines) if ln.strip().startswith(heading)]
        found: list[str] = []
        if len(starts) == 1 and starts[0] + 1 < len(lines):
            for ln in lines[starts[0] + 2 :]:  # skip the `---` underline
                if not ln.strip() or ":" not in ln:
                    break
                found.append(ln.split(":", 1)[0].strip())
        if found != COLUMNS[name]:
            raise LoaderError(
                f"readme.txt lists the columns {found} for {name}, not the verified "
                f"{COLUMNS[name]}. Fix: stop and ask the owner; the file format changed"
            )


def country_info(folder: Path) -> dict[str, tuple[str, str]]:
    """geonameid -> (ISO alpha-2, ISO alpha-3) of countryInfo.txt. The header is its last
    comment line; the columns are found by header text."""
    path = folder / "countryInfo.txt"
    if not path.is_file():
        raise missing(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    header = [ln[1:].split("\t") for ln in lines if ln.startswith("#")][-1]
    iso2, iso3, gid = columns(header, "countryInfo.txt", "ISO", "ISO3", "geonameid")
    out: dict[str, tuple[str, str]] = {}
    for row in text_rows(path):
        if len(row) != len(header):
            raise LoaderError(
                f"countryInfo.txt has a row with {len(row)} fields, not {len(header)}: {row[:3]}. "
                "Fix: stop and ask the owner; the file format changed"
            )
        out[row[gid]] = (row[iso2], row[iso3])
    return out


def existing(folder: Path, wanted: set[str]) -> set[str]:
    """The ids of `wanted` that are geonameids of allCountries (first column only)."""
    found: set[str] = set()
    for row in zip_rows(folder, "allCountries.zip", "allCountries.txt", None):
        if row[0] in wanted:
            found.add(row[0])
    return found


def stage_alternates(folder: Path, db: sqlite3.Connection) -> int:
    """alternateNamesV2 rows that are names -> table `alt(geonameid, kind, lang, text)`, indexed by
    geonameid, in file order. Returns the number of excluded rows."""
    db.execute("PRAGMA journal_mode = OFF")
    db.execute("PRAGMA synchronous = OFF")
    db.execute("PRAGMA cache_size = -65536")
    db.execute(
        "CREATE TABLE alt (geonameid INTEGER NOT NULL, kind TEXT NOT NULL, lang TEXT, text TEXT)"
    )
    excluded = 0
    batch: list[tuple[int, str, str | None, str]] = []
    width = len(COLUMNS["alternateNamesV2"])
    for row in zip_rows(folder, "alternateNamesV2.zip", "alternateNamesV2.txt", width):
        fields = alternate_fields(row)
        if fields is None:
            excluded += 1
            continue
        gid, kind, lang, text = fields
        batch.append((int(gid), kind, lang, text))
        if len(batch) >= BATCH:
            db.executemany("INSERT INTO alt VALUES (?, ?, ?, ?)", batch)
            batch.clear()
    db.executemany("INSERT INTO alt VALUES (?, ?, ?, ?)", batch)
    db.execute("CREATE INDEX alt_geonameid ON alt (geonameid)")
    db.commit()
    return excluded


def main_fields(row: list[str]) -> tuple[list[Name], dict[str, str | list[str]]]:
    """The names and attributes that one allCountries row (or modifications row) carries."""
    cls, code, cc, a1 = row[6], row[7], row[8], row[10]
    names = [name_of(row[1], "geonames_name"), name_of(row[2], "geonames_ascii")]
    attributes: dict[str, str | list[str]] = {}
    if cc:
        attributes["country"] = cc
    if a1:
        attributes["admin1"] = a1
    if cls or code:
        attributes["feature_code"] = f"{cls}.{code}"
    return names, attributes


def derived_parent(
    gid: str, cc: str, a1: str, admin1: dict[str, str], country_of: dict[str, str]
) -> list[str]:
    """The parent of a feature with no ADM hierarchy row: the admin1 feature of
    `<country>.<admin1 code>`; for a feature without one (or the admin1 feature itself) its
    country. readme.txt: the hierarchy "can instead be built from the admincodes of the toponym".
    ponytail: only admin1 is derived, as the plan says (not admin2-4)."""
    parent = admin1.get(f"{cc}.{a1}")
    if parent is None or parent == gid:
        parent = country_of.get(cc)
    return [parent] if parent is not None and parent != gid else []


def records(folder: Path, parsed: Parsed) -> Generator[ConceptRecord]:
    countries = country_info(folder)
    admin1 = {row[0]: row[3] for row in text_rows(folder / "admin1CodesASCII.txt")}
    adm: dict[str, list[str]] = {}  # child -> parents, hierarchy rows of type ADM
    for parent, child, kind in zip_rows(folder, "hierarchy.zip", "hierarchy.txt", 3):
        if kind == "ADM" and parent != child and parent not in adm.get(child, ()):
            adm.setdefault(child, []).append(parent)  # a repeated pair counts once (red team F1)
    # ponytail: hierarchy rows whose parent or child is not a feature of allCountries are dropped
    # (the 2026-10 dump has some); an unknown parent would reject the whole release.
    wanted = set(adm) | {p for ps in adm.values() for p in ps} | set(admin1.values())
    present = existing(folder, wanted | set(countries))
    country_of = {iso2: gid for gid, (iso2, _) in countries.items() if gid in present}
    adm = {c: [p for p in ps if p in present] for c, ps in adm.items() if c in present}
    admin1 = {code: gid for code, gid in admin1.items() if gid in present}

    with tempfile.TemporaryDirectory(prefix="std-geonames-") as tmp:
        db = sqlite3.connect(Path(tmp) / "alt.sqlite")
        try:
            parsed.excluded = stage_alternates(folder, db)
            width = len(COLUMNS["allCountries"])
            seen_countries: set[str] = set()
            rows = 0
            for row in zip_rows(folder, "allCountries.zip", "allCountries.txt", width):
                rows += 1
                gid, cc, a1 = row[0], row[8], row[10]
                names, attributes = main_fields(row)
                for kind, lang, text in db.execute(
                    "SELECT kind, lang, text FROM alt WHERE geonameid = ? ORDER BY rowid",
                    (int(gid),),
                ):
                    names.append(name_of(text, kind, lang))
                concept_type = "geonames_feature"
                if gid in countries:
                    seen_countries.add(gid)
                    concept_type = "geonames_country"
                    attributes["iso_alpha2"], attributes["iso_alpha3"] = countries[gid]
                    names += [name_of(iso, "iso3166_code") for iso in countries[gid] if iso]
                parents = adm.get(gid) or derived_parent(gid, cc, a1, admin1, country_of)
                yield ConceptRecord.model_construct(
                    authority=AUTHORITY,
                    external_id=gid,
                    concept_type=concept_type,
                    names=names,
                    parents=parents,
                    attributes=attributes,
                )
            if lost := sorted(set(countries) - seen_countries):
                raise LoaderError(
                    f"countryInfo.txt names geonameids {lost[:5]} "
                    "that allCountries does not have. Fix: stop and ask the owner; the files are "
                    "from different dates"
                )
            parsed.rows = parsed.expected = rows
        finally:
            db.close()


def parse(folder: Path) -> Parsed:
    check_readme(folder)
    parsed = Parsed(records=[], crosswalks=[], rows=0, expected=0)
    parsed.stream = records(folder, parsed)
    return parsed


def delta_rows(folder: Path, prefix: str, width: int | None) -> list[list[str]]:
    """The rows of the one `<prefix>-<date>.txt` file of a daily delta (plain text, as GeoNames
    publishes it); a missing file means the fetch was incomplete."""
    found = sorted(folder.glob(f"{prefix}-*.txt"))
    if len(found) != 1:
        raise LoaderError(
            f"{folder.name} must hold one {prefix}-<date>.txt file, it has "
            f"{[p.name for p in found]}. Fix: fetch the daily delta again"
        )
    with found[0].open(encoding="utf-8", newline="\n") as lines:
        return list(split_rows(lines, found[0].name, width))


def parse_delta(folder: Path) -> Delta:
    """A daily delta (readme.txt, "daily modifications"): `modifications-<date>.txt` (the
    allCountries columns), `deletes-<date>.txt`, `alternateNamesModifications-<date>.txt` and
    `alternateNamesDeletes-<date>.txt`. A feature's parents are not in the delta files.
    ponytail: a modified alternate name is added as a new name (the old spelling stays unless a
    delete row names it); a new feature has no parents. Upgrade: key names by alternateNameId."""
    records = []
    for row in delta_rows(folder, "modifications", len(COLUMNS["allCountries"])):
        names, attributes = main_fields(row)
        records.append(
            ConceptRecord.model_construct(
                authority=AUTHORITY,
                external_id=row[0],
                concept_type="geonames_feature",
                names=names,
                attributes=attributes,
            )
        )
    delta = Delta(
        records,
        frozenset({"geonames_name", "geonames_ascii"}),
        [r[0] for r in delta_rows(folder, "deletes", None)],
    )
    for row in delta_rows(folder, "alternateNamesModifications", len(COLUMNS["alternateNamesV2"])):
        if (fields := alternate_fields(row)) is not None:
            gid, kind, lang, text = fields
            delta.names_added.setdefault(gid, []).append(name_of(text, kind, lang))
    for row in delta_rows(folder, "alternateNamesDeletes", None):
        delta.names_deleted.setdefault(row[1], []).append(row[2])
    return delta


PARSERS = {"geonames": parse}
DELTAS = {"geonames": parse_delta}
