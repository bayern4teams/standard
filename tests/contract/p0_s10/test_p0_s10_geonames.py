"""P0-S10 contract tests T01-T06: the GeoNames loader (10-phase-0.md P0-S10; 03 §9).

T01-T05 read the real release (`refdata`, #116). T01 compares the readme's column lists with the
loader's `COLUMNS` (#209). T02-T05 load with `std refdata load` into a fresh stdref
(`p0_s07_refdata.fresh_stdref`) and compare the outcome, read with the test's own SQL, with what the
test reads from the same files. Facts named by the plan are checked against the file first, so the
oracle itself is proven (L2). T06 (M, #205) loads a generated small release in GeoNames' format and
checks the alternate-name rules in their order and counts.excluded (#208, #210, #259).
"""

from __future__ import annotations

import subprocess
import sys
from collections import Counter
from pathlib import Path

import pycountry
import pytest
from contract.p0_s07.p0_s07_refdata import (
    fresh_stdref,
    load_first,
    names,
    out,
    parents,
    records,
    release_row,
)
from p0_s10_refdata import (
    CODE_ISOLANGUAGE,
    CONCEPTS_SQL,
    COUNTRY_TYPE,
    EXCLUDED_ISOLANGUAGE,
    FEATURE_TYPE,
    KIND_COUNT_SQL,
    PLAN_ALTERNATE_COLUMNS,
    SOURCE,
    all_countries,
    alternate_names,
    concepts,
    country_info,
    geonames_release,
    name_kind_counts,
    readme_columns,
    write_geonames_release,
)
from support.cli import REPO, TIMEOUT_S, child_env
from support.containers import PgServer, WorkDb
from support.evidence import save_json, save_sql
from support.gen import SEED, rng

# ground-truth-guide.md §6.3 (verified examples): Paris, FR and Paris, TX, US.
PARIS_FR = "2988507"
PARIS_US = "4717560"

# T04 (#207): the one countryInfo.txt code accepted without a pycountry match (Kosovo,
# user-assigned).
USER_ASSIGNED = "XK"

# T03: how many excluded alternate names (link, wkdt, post) are checked by text, drawn with the
# run seed (03 §1.3; the seed is in the evidence).
EXCLUDED_SAMPLE = 2000

# T05: "Peak RSS below 2 GB, as in P0-S09 T04" (#204: 2 GB = 2,000,000,000 bytes).
RSS_LIMIT_BYTES = 2_000_000_000

# T05 measures the load's peak RSS with a wrapper process that runs the command and reports
# getrusage(RUSAGE_CHILDREN).ru_maxrss (KiB on Linux): the kernel's peak RSS of the largest waited
# descendant, the number GNU time prints as "Maximum resident set size (kbytes)" (#204, which
# replaces `/usr/bin/time -v` in P0-S09 T04 and here; "2 GB" = 2,000,000,000 bytes).
RSS_WRAPPER = (
    "import resource, subprocess, sys\n"
    "rc = subprocess.run(sys.argv[1:]).returncode\n"
    "kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss\n"
    "print(f'MAXRSS_KB={kb}', file=sys.stderr)\n"
    "sys.exit(rc)\n"
)


# --------------------------------------------------------------------------- T01


@pytest.mark.refdata
def test_P0_S10_T01_readme_column_lists_match_the_parser() -> None:
    folder, version = geonames_release()
    readme = readme_columns(folder)

    # The readme itself, checked against the plan's list and the files (the oracle is proven).
    assert readme["alternateNamesV2"] == PLAN_ALTERNATE_COLUMNS, (
        f"readme.txt alternate-names columns {readme['alternateNamesV2']} differ from "
        f"10-phase-0.md P0-S10 {PLAN_ALTERNATE_COLUMNS}: stop and ask the owner"
    )
    widths = {
        "allCountries": Counter(len(r) for r in all_countries(folder)),
        "alternateNamesV2": Counter(len(r) for r in alternate_names(folder)),
    }
    save_json(
        "t01_columns",
        {
            "version": version,
            "readme_columns": readme,
            "field_counts": {k: dict(v) for k, v in widths.items()},
        },
    )
    for name, counts in widths.items():
        assert set(counts) == {len(readme[name])}, (
            f"{name}: rows with field counts {dict(counts)}, the readme lists "
            f"{len(readme[name])} columns"
        )

    # The loader's column lists (import inside the test body, 03 §2).
    from standard.refdata import stage

    # 02 §2: one module per source, `loaders/geonames.py`.
    assert stage.LOADER_MODULES.get(SOURCE) == "geonames", (
        f"no loader for {SOURCE} (02 §2: refdata/loaders/geonames.py): stage.LOADER_MODULES is "
        f"{stage.LOADER_MODULES}"
    )
    from standard.refdata.loaders import geonames

    parser = getattr(geonames, "COLUMNS", None)
    assert isinstance(parser, dict), (
        "standard.refdata.loaders.geonames has no COLUMNS dict ('allCountries' and "
        "'alternateNamesV2' -> the column names the parser reads, in file order)"
    )
    for name, columns in readme.items():
        assert list(parser.get(name) or []) == columns, (
            f"{name}: the parser's columns {parser.get(name)} differ from readme.txt {columns}"
        )


# --------------------------------------------------------------------------- T02


@pytest.mark.refdata
def test_P0_S10_T02_paris_fr_and_paris_us_without_population(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folder, version = geonames_release()
    in_file: dict[str, list[str]] = {}
    for row in all_countries(folder):
        if row[0] in (PARIS_FR, PARIS_US):
            in_file[row[0]] = row
            if len(in_file) == 2:
                break
    assert set(in_file) == {PARIS_FR, PARIS_US}, f"geonameids in the file: {sorted(in_file)}"
    # readme 'geoname' columns: 1 name, 8 country code, 14 population.
    assert in_file[PARIS_FR][1] == "Paris" and in_file[PARIS_FR][8] == "FR", in_file[PARIS_FR][:9]
    assert in_file[PARIS_US][8] == "US", in_file[PARIS_US][:9]

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, SOURCE, version)
        found = concepts(ref_url, release_id, [PARIS_FR, PARIS_US])
    save_sql("t02_paris", CONCEPTS_SQL, [(k, v["concept_type"]) for k, v in sorted(found.items())])

    assert set(found) == {PARIS_FR, PARIS_US}, f"loaded geonameids: {sorted(found)}"
    fr, us = found[PARIS_FR], found[PARIS_US]
    assert fr["concept_type"] == FEATURE_TYPE, fr["concept_type"]
    assert us["concept_type"] == FEATURE_TYPE, us["concept_type"]
    fr_names = {(n.get("text"), n.get("kind")) for n in fr["content"].get("names") or []}
    assert ("Paris", "geonames_name") in fr_names, f"names of {PARIS_FR}: {sorted(fr_names)[:50]}"
    fr_attrs = fr["content"].get("attributes") or {}
    us_attrs = us["content"].get("attributes") or {}
    assert fr_attrs.get("country") == "FR", fr_attrs
    assert us_attrs.get("country") == "US", us_attrs
    for gid, attrs in ((PARIS_FR, fr_attrs), (PARIS_US, us_attrs)):
        population = in_file[gid][14]
        keys = [k for k in attrs if "population" in k.casefold()]
        values = [k for k, v in attrs.items() if population not in ("", "0") and v == population]
        assert not keys and not values, (
            f"{gid}: attributes include the population (keys {keys}, values of {values}); "
            "population is stored in the record content only and never used for choosing (#9)"
        )


# --------------------------------------------------------------------------- T03


@pytest.mark.refdata
def test_P0_S10_T03_excluded_names_absent_and_colloquial_count_equals_file(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folder, version = geonames_release()

    # Pass 1: the colloquial rows, and a seeded sample of the excluded rows (reservoir sampling).
    # 10-phase-0.md P0-S10, the rules in their order, first match wins (#208): an empty
    # `alternate name` is excluded (#210), then link/wkdt/post rows (#125), then iata/icao/unlc/abbr
    # rows become codes, then isColloquial = 1 gives geonames_colloquial.
    r = rng("P0-S10-T03")
    colloquial: Counter[str] = Counter()
    sample: list[tuple[str, str]] = []
    excluded_rows = Counter[str]()
    for row in alternate_names(folder):
        lang, text = row[2], row[3]
        rule = (
            "excluded_empty"
            if text == ""
            else "excluded_isolanguage"
            if lang in EXCLUDED_ISOLANGUAGE
            else "code"
            if lang in CODE_ISOLANGUAGE
            else "colloquial"
            if row[6] == "1"
            else "later"
        )
        if rule.startswith("excluded"):
            excluded_rows[rule] += 1
            seen = excluded_rows.total()
            if len(sample) < EXCLUDED_SAMPLE:
                sample.append((row[1], text))
            elif (j := r.randrange(seen)) < EXCLUDED_SAMPLE:
                sample[j] = (row[1], text)
        if row[6] == "1":
            colloquial[rule] += 1

    # Pass 2: every text a sampled geonameid may carry from a row that is not excluded (its
    # name, asciiname and other alternate names, and a country's ISO codes). A sampled excluded
    # text found among those is not a sign of a leak, so it is not checked. An empty text is never
    # a name (#121, #210), so it is always checked.
    sampled = {gid for gid, _ in sample}
    allowed: dict[str, set[str]] = {gid: set() for gid in sampled}
    for row in all_countries(folder):
        if row[0] in sampled:
            allowed[row[0]].update((row[1], row[2]))
    for row in alternate_names(folder):
        if row[1] in sampled and row[2] not in EXCLUDED_ISOLANGUAGE and row[3] != "":
            allowed[row[1]].add(row[3])
    header, info = country_info(folder)
    gid_ix = header.index("geonameid")
    for row in info:
        if row[gid_ix] in sampled:
            allowed[row[gid_ix]].update((row[0], row[1]))
    forbidden = [(gid, text) for gid, text in sample if text == "" or text not in allowed[gid]]

    expected_colloquial = colloquial["colloquial"]
    evidence = {
        "version": version,
        "seed": SEED,
        "excluded_rows": dict(excluded_rows),
        "excluded_sampled": len(sample),
        "excluded_sampled_checked": len(forbidden),
        "isColloquial_rows": dict(colloquial),
        "expected_geonames_colloquial": expected_colloquial,
    }
    save_json("t03_file_counts", evidence)

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, SOURCE, version)
        kinds = name_kind_counts(ref_url, release_id)
        found = concepts(ref_url, release_id, sorted({gid for gid, _ in forbidden}))
    save_sql("t03_name_kinds", KIND_COUNT_SQL, sorted(kinds.items()))

    derived = {k: n for k, n in kinds.items() if any(x in k for x in EXCLUDED_ISOLANGUAGE)}
    assert not derived, f"names of kinds derived from {EXCLUDED_ISOLANGUAGE} (#125): {derived}"
    leaked = []
    for gid, text in forbidden:
        content = (found.get(gid) or {}).get("content") or {}
        texts = {n.get("text") for n in content.get("names") or []}
        if text in texts:
            leaked.append(gid)
    assert not leaked, (
        f"{len(leaked)} of {len(forbidden)} sampled excluded alternate names (empty, or link/wkdt/"
        f"post) were loaded as names (#125, #210 exclude them); geonameids: {leaked[:20]} "
        f"(seed {SEED})"
    )
    assert kinds.get("geonames_colloquial", 0) == expected_colloquial, (
        f"{kinds.get('geonames_colloquial', 0)} names of kind geonames_colloquial; "
        f"alternateNamesV2 has {expected_colloquial} rows that reach the colloquial rule in the "
        f"listed order (#208; all isColloquial=1 rows by the rule they reach: {dict(colloquial)})"
    )


# --------------------------------------------------------------------------- T04


@pytest.mark.refdata
def test_P0_S10_T04_every_country_info_row_has_a_country_concept(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folder, version = geonames_release()
    header, info = country_info(folder)
    iso_ix, iso3_ix, gid_ix = header.index("ISO"), header.index("ISO3"), header.index("geonameid")
    assert all(row[gid_ix] for row in info), "countryInfo.txt rows without a geonameid"

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, SOURCE, version)
        found = concepts(ref_url, release_id, [row[gid_ix] for row in info])
    save_sql("t04_countries", CONCEPTS_SQL, [(len(info), len(found))])

    mismatches: list[str] = []
    historic: list[str] = []
    exceptions: list[str] = []
    for row in info:
        iso2, iso3, gid = row[iso_ix], row[iso3_ix], row[gid_ix]
        concept = found.get(gid)
        if concept is None:
            mismatches.append(f"{iso2}: no concept for geonameid {gid}")
        elif concept["concept_type"] != COUNTRY_TYPE:
            mismatches.append(f"{iso2}: geonameid {gid} is a {concept['concept_type']}")
        elif (concept["content"].get("attributes") or {}).get("iso_alpha2") != iso2:
            attrs = concept["content"].get("attributes") or {}
            mismatches.append(f"{iso2}: iso_alpha2 is {attrs.get('iso_alpha2')!r}")
        # 02 §1.1: pycountry checks ISO 3166 alpha-2 <-> alpha-3, in tests only. #207: a withdrawn
        # code validates in pycountry.historic_countries when the alpha-3 matches (CS, AN); XK
        # (user-assigned) is the one named exception.
        country = pycountry.countries.get(alpha_2=iso2)
        if iso2 == USER_ASSIGNED:
            exceptions.append(iso2)
        elif country is not None:
            if country.alpha_3 != iso3:
                mismatches.append(
                    f"{iso2}: ISO3 {iso3} in the file, {country.alpha_3} in pycountry"
                )
        elif any(
            getattr(h, "alpha_2", None) == iso2 and h.alpha_3 == iso3
            for h in pycountry.historic_countries
        ):
            historic.append(iso2)
        else:
            mismatches.append(
                f"{iso2}: ISO3 {iso3} is neither an ISO 3166-1 code nor a withdrawn code with that "
                "alpha-3 in pycountry"
            )
    save_json(
        "t04_countries",
        {
            "version": version,
            "rows": len(info),
            "historic": sorted(historic),
            "exceptions": exceptions,
            "mismatches": mismatches,
        },
    )
    assert not mismatches, f"{len(mismatches)} countryInfo.txt rows do not match:\n" + "\n".join(
        mismatches
    )


# --------------------------------------------------------------------------- T05


@pytest.mark.refdata
def test_P0_S10_T05_geonames_load_peak_rss_below_2_gb(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folder, version = geonames_release()
    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        # The same command as support.cli.run_std (03 §1.1, the subprocess), under the wrapper.
        cmd = [sys.executable, "-I", "-c", RSS_WRAPPER]
        cmd += ["uv", "run", "--frozen", "--project", str(REPO), "std"]
        cmd += ["refdata", "load", "--source", SOURCE, "--version", version]
        r = subprocess.run(
            cmd,
            cwd=env.parent,
            env=child_env(),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
        lines = [ln for ln in (r.stderr or "").splitlines() if ln.startswith("MAXRSS_KB=")]
        assert lines, f"the RSS wrapper printed no MAXRSS_KB line:\n{out(r)[-3000:]}"
        rss_kb = int(lines[-1].split("=", 1)[1])
        save_json(
            "t05_geonames_load_rss",
            {"max_rss_kbytes": rss_kb, "limit_bytes": RSS_LIMIT_BYTES, "exit": r.returncode},
        )
        assert r.returncode == 0, (
            f"`std refdata load --source {SOURCE}` exited {r.returncode}:\n{out(r)[-3000:]}"
        )
        row = release_row(ref_url, SOURCE, version)
        assert row is not None and row["status"] == "active", f"geonames release after load: {row}"

    assert rss_kb * 1024 < RSS_LIMIT_BYTES, (
        f"peak RSS of `std refdata load --source {SOURCE}` is {rss_kb * 1024} bytes, not below "
        f"{RSS_LIMIT_BYTES} (10-phase-0.md P0-S10: records are written in batches)"
    )


# --------------------------------------------------------------------------- T06 (M)


def test_P0_S10_T06_generated_release_alternate_name_rules_in_order(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    r = rng("P0-S10-T06")
    data_dir = tmp_path / "data"
    version = f"2026-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}"
    gen = write_geonames_release(data_dir, version, r)

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        release_id = load_first(env, ref_url, SOURCE, version)
        got = records(ref_url, SOURCE, release_id)
        counts = (release_row(ref_url, SOURCE, version) or {}).get("counts") or {}

    # One concept per allCountries row, external_id = geonameid; the country's geonameid is a
    # geonames_country (10-phase-0.md P0-S10).
    assert set(got) == set(gen["concepts"]), (
        f"geonames external_ids {sorted(got)}, the generated geonameids {sorted(gen['concepts'])}"
    )
    wrong: list[tuple[str, str, object, object]] = []
    for gid, concept_type in gen["concepts"].items():
        if got[gid]["concept_type"] != concept_type:
            wrong.append((gid, "concept_type", got[gid]["concept_type"], concept_type))
        # name, asciiname and the alternate names by the rules in their order (excluded, codes,
        # colloquial, historic, preferred/short), one name per row and duplicates kept (#208);
        # the country also has its two ISO codes.
        stored, expected = Counter(names(got[gid])), gen["names"][gid]
        if stored != expected:
            wrong.append(
                (
                    gid,
                    "names",
                    sorted((stored - expected).items()),
                    sorted((expected - stored).items()),
                )
            )
    kinds_got = Counter(k for gid in got for _, k in names(got[gid]))
    kinds_want: Counter[str] = Counter()
    for found in gen["names"].values():
        for (_, kind), n in found.items():
            kinds_want[kind] += n
    save_json(
        "t06_generated_kinds",
        {
            "seed": SEED,
            "version": version,
            "kinds_expected": dict(kinds_want),
            "kinds_stored": dict(kinds_got),
            "excluded_empty": gen["excluded_empty"],
            "excluded_isolanguage": gen["excluded_isolanguage"],
            "both_flags": gen["both_flags"],
            "counts_excluded": counts.get("excluded"),
        },
    )
    assert not wrong, (
        f"{len(wrong)} generated GeoNames concepts differ from the rules (geonameid, what, stored "
        f"but not expected, expected but not stored; seed {SEED}): {wrong}"
    )
    assert kinds_got == kinds_want, f"name kinds stored {kinds_got}, expected {kinds_want}"
    # #259: a row with both isPreferredName and isShortName that reaches the last rule is one
    # name of kind geonames_alt_preferred (preferred wins). The first place carries such a row.
    assert gen["both_flags"], "the generated release has no row with both flags (generator bug)"
    # A repeated row (#208) is listed twice in both_flags; count its stored names once per pair.
    both_got = Counter(
        (gid, kind)
        for gid, text in set(gen["both_flags"])
        for t, kind in names(got[gid])
        if t == text
    )
    both_want = Counter((gid, "geonames_alt_preferred") for gid, _ in gen["both_flags"])
    assert both_got == both_want, (
        f"rows with both isPreferredName and isShortName stored as {sorted(both_got.items())}, "
        f"expected one geonames_alt_preferred name each {sorted(both_want.items())} (#259)"
    )
    # Parents (10-phase-0.md P0-S10): ADM rows of hierarchy.zip, each parent once even when the
    # file repeats the pair (red team F1); without a row the admin1 feature, else the country.
    parents_got = {gid: parents(got[gid]) for gid in got}
    dup_parents = {gid: ps for gid, ps in parents_got.items() if len(ps) != len(set(ps))}
    assert not dup_parents, f"concepts with a repeated parent (geonameid: parents): {dup_parents}"
    parents_diff = {
        gid: (sorted(parents_got[gid]), sorted(want))
        for gid, want in gen["parents"].items()
        if sorted(parents_got[gid]) != sorted(want)
    }
    assert not parents_diff, (
        f"parents differ from the parent rule (geonameid: stored, expected; seed {SEED}): "
        f"{parents_diff}"
    )
    # Attributes: country, admin1, feature_code = <class>.<code>; iso_alpha2/iso_alpha3 on the
    # country concept (countryInfo.txt).
    attrs_diff = {
        gid: (got[gid]["content"].get("attributes"), want)
        for gid, want in gen["attributes"].items()
        if got[gid]["content"].get("attributes") != want
    }
    assert not attrs_diff, (
        f"attributes differ from the plan (geonameid: stored, expected; seed {SEED}): {attrs_diff}"
    )
    # #210, #259: counts.excluded = the empty alternate names plus the link/wkdt/post rows.
    excluded = counts.get("excluded")
    want_excluded = gen["excluded_empty"] + gen["excluded_isolanguage"]
    assert excluded == want_excluded, (
        f"authority_release.counts.excluded is {excluded!r}; the release has "
        f"{gen['excluded_empty']} empty alternate names and {gen['excluded_isolanguage']} "
        f"link/wkdt/post rows, {want_excluded} in all (#210, #259)"
    )
