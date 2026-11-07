"""P0-S08 contract tests T01-T04 and T07: the ESCO loader (10-phase-0.md P0-S08; 03 §9, #116).

T01-T04 read the real ESCO v1.2.1 release (gate G-ESCO). T01 first checks the files (stop on any
difference from the plan), then, like T02-T04, loads `isco08`, `iscedf2013` and then `esco` with
`std refdata load` into a fresh stdref (`p0_s07_refdata.fresh_stdref`, #203) and compares the
stored ConceptRecords with what the test reads from the same files with `csv`.
`isco08` is loaded first because an ESCO occupation's parent is an ISCO-08 group
(`Rel(type='parent', target_authority='isco08', ...)`); `iscedf2013` because a skill's isced-f
parent is an ISCED-F field (ESCO-4, ESCO-7: `F` + digits). With both active the real release must
activate: skill-pillar rows with a skill group are skipped and counted (ESCO-5), isced-f parents
that iscedf2013 does not load (not-further-defined codes, #189) are counted (ESCO-6). Facts named
by the plan are checked against the file first, so the oracle itself is proven (L2).

T07 (M) writes a generated English-only ESCO release with one extra unknown column (03 §9), then
one with an occupation on two rows (ESCO-2, the later row wins), then one with an `iscoGroup` that
the real `isco08` release does not have (#261), then two with isced-f skill parents, resolved in
the real `iscedf2013` release, counted (an aggregate code, ESCO-6) or missing from it (ESCO-4).
T03 also checks the real Python skill's isced-f parent link (ESCO-4).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from random import Random

import pytest
from contract.p0_s07.p0_s07_refdata import (
    concept_snapshot,
    fresh_stdref,
    load,
    load_first,
    out,
    records,
    release_row,
    write_sums_and_manifest,
)
from p0_s08_refdata import (
    DISTINCT_NAMES_SQL,
    ESCO_CONCEPT_TYPES,
    ESCO_HEADERS,
    ISCED_F_URI,
    ISCEDF_FILE,
    ISCO_CODE,
    ISCO_URI,
    SKILL_PILLAR_FILE,
    VERSIONS,
    concept_count,
    concept_names,
    content,
    esco_files,
    esco_row,
    esco_row_names,
    esco_rows,
    iscedf_aggregate,
    iscedf_codes,
    isco08_codes,
    label_lines,
    latest_rows,
    link_release,
    read_csv,
    skill_pillar,
    write_esco_csv,
    write_esco_release,
)
from support.containers import PgServer, WorkDb, release_dir
from support.evidence import save_json
from support.gen import rand_name

# ground-truth-guide.md §6.3 (verified 2026-10-19).
OCC_URI = "http://data.europa.eu/esco/occupation/f2b15a0e-e65a-438a-affb-29b9d50b77d1"
SKILL_URI = "http://data.europa.eu/esco/skill/ccd0a1d9-afda-43d9-b901-96344886e14d"


def _load_esco(env: Path, ref_url: str) -> int:
    """Load isco08, iscedf2013, then esco, all as first loads. Returns the esco release_id."""
    load_first(env, ref_url, "isco08", VERSIONS["isco08"])
    load_first(env, ref_url, "iscedf2013", VERSIONS["iscedf2013"])
    return load_first(env, ref_url, "esco", VERSIONS["esco"])


def _values(value: object) -> list[object]:
    """Every value inside a JSON value (the value itself, and those of its lists and objects)."""
    if isinstance(value, dict):
        return [value, *(x for v in value.values() for x in _values(v))]
    if isinstance(value, list):
        return [value, *(x for v in value for x in _values(v))]
    return [value]


def _size(value: object) -> int | None:
    """A count as a number or as a list of items (bool is not a count)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return len(value) if isinstance(value, list) else None


def _isco_of(value: str) -> tuple[str, str] | None:
    """(form, 4-digit code) of an `iscoGroup` value, or None when it is neither form."""
    for form, pattern in (("code", ISCO_CODE), ("uri", ISCO_URI)):
        m = pattern.match(value.strip())
        if m:
            return form, m.group(1)
    return None


# --------------------------------------------------------------------------- T01


@pytest.mark.refdata
def test_P0_S08_T01_esco_headers_status_values_and_relation_files(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    release_dir("isco08", VERSIONS["isco08"])
    folder = release_dir("esco", VERSIONS["esco"])
    per_kind, others = esco_files(folder)
    problems: list[str] = []

    langs = {kind: sorted(files) for kind, files in per_kind.items()}
    if "en" not in langs["occupations"] or "en" not in langs["skills"]:
        problems.append(f"no occupations_en.csv or skills_en.csv; languages per file: {langs}")
    # ISCOGroups has its own language list (ESCO-1 (a): v1.2.1 has no ISCOGroups_ar.csv).
    if langs["occupations"] != langs["skills"]:
        problems.append(
            "the languages differ between occupations_<lang>.csv and skills_<lang>.csv "
            f"(reference-data-setup §4.1): {langs}"
        )

    statuses: dict[str, set[str]] = defaultdict(set)
    isco_forms: dict[str, int] = defaultdict(int)
    # What the rules derive from the files, for the load half: every conceptUri (status
    # `released` -> active) and, per occupation, the (form, 4-digit code) of its iscoGroup.
    uris: set[str] = set()
    skills: set[str] = set()
    isco_of: dict[str, set[tuple[str, str] | None]] = defaultdict(set)
    # naceCode values per occupation: read, never stored (ESCO-1 (a)).
    nace_of: dict[str, set[str]] = defaultdict(set)
    # Concepts on more than one row of a file (ESCO-2: one concept, the latest row wins): the
    # kept row's code and names per language, for the load half.
    duplicated: set[str] = set()
    code_of: dict[str, set[str]] = defaultdict(set)
    names_of: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    for kind in ESCO_HEADERS:
        for lang, path in sorted(per_kind[kind].items()):
            header, rows = read_csv(path)
            if header != ESCO_HEADERS[kind]:
                problems.append(f"{path.name} header {header} != the plan's {ESCO_HEADERS[kind]}")
                continue
            all_rows = list(rows)
            per_uri = Counter(row["conceptUri"] for row in all_rows)
            duplicated.update(u for u, n in per_uri.items() if n > 1)
            for row in latest_rows(all_rows, path.name):
                code_of[row["conceptUri"]].add(row.get("code", "").strip())
                names_of[row["conceptUri"]].update((lang, k, t) for k, t in esco_row_names(row))
                statuses[path.name].add(row["status"])
                uris.add(row["conceptUri"])
                if kind == "skills":
                    skills.add(row["conceptUri"])
                if kind == "occupations":
                    found = _isco_of(row["iscoGroup"])
                    isco_forms[found[0] if found else "neither code nor URI"] += 1
                    isco_of[row["conceptUri"]].add(found)
                    if row["naceCode"].strip():
                        nace_of[row["conceptUri"]].add(row["naceCode"].strip())

    other_status = {name: sorted(v - {"released"}) for name, v in statuses.items()}
    other_status = {name: v for name, v in other_status.items() if v}
    if other_status:
        problems.append(f"status values other than 'released': {other_status}")
    if len(isco_forms) != 1 or "neither code nor URI" in isco_forms:
        problems.append(
            "iscoGroup is not one form, a 4-digit code or http://data.europa.eu/esco/isco/C + 4 "
            f"digits: {dict(isco_forms)}"
        )
    differing = sorted(u for u, v in isco_of.items() if len(v) != 1)
    if differing:
        problems.append(
            f"{len(differing)} occupations with a different iscoGroup between the language files, "
            f"e.g. {differing[:5]}"
        )
    pillar = [n for n in others if n.startswith("broaderRelationsSkillPillar")]
    if any(not SKILL_PILLAR_FILE.match(n) for n in pillar):
        problems.append(
            f"skill-pillar relation files {pillar}, the plan names broaderRelationsSkillPillar.csv "
            "or broaderRelationsSkillPillar_<lang>.csv"
        )

    # T01 lists the relation files present, the languages and the iscoGroup form (file names
    # and counts only, B6).
    save_json(
        "esco_files",
        {
            "languages": langs,
            "relation_files": others,
            "isco_group_forms": dict(isco_forms),
            "concepts_on_more_than_one_row": len(duplicated),
        },
    )
    assert not problems, (
        "ESCO v1.2.1 differs from 10-phase-0.md P0-S08: stop and ask the owner; the loader is "
        "never adapted by guessing.\n"
        + "\n".join(f"- {p}" for p in problems)
        + f"\nrelation files present: {others}"
    )
    (form,) = isco_forms

    # The skill pillar (ESCO-4 to ESCO-7, owner 2026-11-07): skill -> skill pairs are parents,
    # skill -> isced-f pairs are parents in iscedf2013 (`F` + digits), rows with a skill group are
    # skipped and counted; isced-f codes that ISCEDF13.xml has as aggregate codes (#189) are
    # counted; any other code ISCEDF13.xml lacks would fail (#261), so the file must have none.
    iscedf = dict(iscedf_codes(release_dir("iscedf2013", VERSIONS["iscedf2013"]) / ISCEDF_FILE))
    kept, isced, skipped, skipped_rows, pillar_problems = skill_pillar(folder, skills)
    assert not pillar_problems, f"skill-pillar rows: {pillar_problems[:5]}: stop and ask"
    lost = sorted({c for _, c in isced if c not in iscedf})
    assert not lost, f"isced-f skill parents with no code in {ISCEDF_FILE}: {lost}: stop and ask"
    nfd = sorted({c for _, c in isced if iscedf_aggregate(c, iscedf[c])})
    want_parents: dict[str, set[str]] = defaultdict(set)
    for child, parent in kept:
        want_parents[child].add(parent)
    want_isced: dict[str, set[str]] = defaultdict(set)
    for child, code in isced:
        if code not in nfd:
            want_isced[child].add(code)

    # Then the rule-derived outcome (#203): load isco08, iscedf2013 and esco;
    # `attributes.isco_group` is in the form found above and names the same ISCO-08 group; every
    # `released` concept is active.
    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = _load_esco(env, ref_url)
        stored = records(ref_url, "esco", release_id)
        esco_row_ = release_row(ref_url, "esco", VERSIONS["esco"])
        dup_stored = {
            uri: (
                concept_count(ref_url, "esco", release_id, uri),
                {
                    (lang, kind, text)
                    for _, _, lang, kind, text in concept_names(ref_url, "esco", release_id, uri)
                },
            )
            for uri in sorted(duplicated)
        }

    assert esco_row_ is not None
    esco_counts = esco_row_["counts"]
    # ESCO-5: the skipped rows are counted, as a number or a list, per row or per distinct pair.
    counted = [v for v in _values(esco_counts) if _size(v) in (len(skipped), skipped_rows)]
    assert counted, (
        f"authority_release.counts of esco has no count of the {len(skipped)} distinct "
        f"skill-pillar pairs ({skipped_rows} rows) with a skill group (ESCO-5: skipped, counted): "
        f"{json.dumps(esco_counts)[:2000]}"
    )
    # ESCO-6: the isced-f parents iscedf2013 does not load are named in the counts.
    text = json.dumps(esco_counts, ensure_ascii=False)
    not_named = [c for c in nfd if c not in text and f"isced-f/{c[1:]}" not in text]
    assert not not_named, (
        f"isced-f parents {not_named} (aggregate codes iscedf2013 does not load) are not named in "
        f"authority_release.counts of esco (ESCO-6): {text[:2000]}"
    )
    wrong_parents = []
    for uri in sorted(skills):
        content_ = stored[uri]["content"] if uri in stored else {}
        got_parents = set(content_.get("parents") or [])
        got_isced = {
            str(r.get("target_external_id"))
            for r in content_.get("relations") or []
            if r.get("type") == "parent" and r.get("target_authority") == "iscedf2013"
        } - set(nfd)
        if got_parents != want_parents[uri] or got_isced != want_isced[uri]:
            wrong_parents.append((uri, sorted(got_parents ^ want_parents[uri])[:3], got_isced))
    assert not wrong_parents, (
        f"{len(wrong_parents)} of {len(skills)} skills whose stored parents or iscedf2013 parents "
        f"differ from the skill-pillar files (skill -> skill and skill -> isced-f pairs, ESCO-4/5);"
        f" (uri, differing skill parents, stored iscedf2013 parents): {wrong_parents[:5]}"
    )

    missing = sorted(uris - set(stored))
    assert not missing, (
        f"{len(missing)} of the {len(uris)} released ESCO concepts are not in the esco release, "
        f"e.g. {missing[:5]}"
    )
    inactive = sorted((u, stored[u]["status"]) for u in uris if stored[u]["status"] != "active")
    assert not inactive, (
        f"{len(inactive)} released ESCO concepts are not active (status released -> active), "
        f"e.g. {inactive[:5]}"
    )
    wrong: list[tuple[str, object, tuple[str, str] | None]] = []
    for uri, found_set in sorted(isco_of.items()):
        (want,) = found_set
        attributes = stored[uri]["content"].get("attributes")
        value = attributes.get("isco_group") if isinstance(attributes, dict) else None
        got = _isco_of(value) if isinstance(value, str) else None
        if got != want:
            wrong.append((uri, value, want))
    assert not wrong, (
        f"{len(wrong)} of {len(isco_of)} ESCO occupations whose attributes.isco_group is not "
        f"iscoGroup in the form found ({form!r}); (uri, stored, (form, code) of the file): "
        f"{wrong[:5]}"
    )
    # ESCO-2: a concept on two rows is stored once, with the latest row's code and names.
    for uri, (count, got_names) in dup_stored.items():
        assert count == 1, f"{uri} (on more than one row of a file) stored {count} times, not once"
        assert len(code_of[uri]) == 1, f"{uri}: code differs between language files {code_of[uri]}"
        (want_code,) = code_of[uri]
        attributes = stored[uri]["content"].get("attributes")
        got_code = attributes.get("esco_code") if isinstance(attributes, dict) else None
        if stored[uri]["concept_type"] == "esco_occupation":
            assert got_code == want_code, (
                f"{uri}: attributes.esco_code {got_code!r} != {want_code!r} of its latest row"
            )
        assert got_names == names_of[uri], (
            f"{uri}: stored names differ from its latest rows (ESCO-2); only stored: "
            f"{sorted(got_names - names_of[uri])[:5]}, missing: "
            f"{sorted(names_of[uri] - got_names)[:5]}"
        )
    stored_nace = sorted(
        (uri, nace)
        for uri, values in nace_of.items()
        for nace in values
        if nace in json.dumps(stored[uri]["content"], ensure_ascii=False)
    )
    assert not stored_nace, (
        f"{len(stored_nace)} naceCode values stored in an ESCO ConceptRecord; ESCO-1 (a): read, "
        f"not stored (a NACE link is a separate decision, G-NACE); (uri, naceCode): "
        f"{stored_nace[:5]}"
    )


# --------------------------------------------------------------------------- T02


@pytest.mark.refdata
def test_P0_S08_T02_software_developer_names_and_isco_parent(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    release_dir("isco08", VERSIONS["isco08"])
    folder = release_dir("esco", VERSIONS["esco"])
    row = esco_row(folder, "occupations", "en", OCC_URI)
    assert row["preferredLabel"].strip() == "software developer", row["preferredLabel"]
    assert "software engineer" in label_lines(row["altLabels"]), (
        f"occupations_en.csv: 'software engineer' is not an altLabels line of {OCC_URI}"
    )
    isco = _isco_of(row["iscoGroup"])
    assert isco is not None and isco[1] == "2512", f"iscoGroup of {OCC_URI} is {row['iscoGroup']}"

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = _load_esco(env, ref_url)
        found = concept_names(ref_url, "esco", release_id, OCC_URI)
        record = content(ref_url, "esco", release_id, OCC_URI)

    assert record is not None and found, f"ESCO occupation {OCC_URI} not loaded"
    assert {t for _, t, _, _, _ in found} == {"esco_occupation"}, found[:1]
    names = {(lang, kind, text) for _, _, lang, kind, text in found}
    wanted = [
        ("en", "esco_preferred", "software developer"),
        ("en", "esco_alt", "software engineer"),
    ]
    for want in wanted:
        assert want in names, (
            f"{OCC_URI} has no name (lang, kind, text) = {want}; its English names: "
            f"{sorted(n for n in names if n[0] == 'en')[:40]}"
        )
    relations = record.get("relations")
    assert isinstance(relations, list), f"ConceptRecord without relations: {record}"
    isco_parents = [
        r.get("target_external_id")
        for r in relations
        if r.get("type") == "parent" and r.get("target_authority") == "isco08"
    ]
    assert isco_parents == ["2512"], (
        f"{OCC_URI} parent relations to isco08 {isco_parents} != ['2512']; relations: {relations}"
    )


# --------------------------------------------------------------------------- T03


@pytest.mark.refdata
def test_P0_S08_T03_python_skill_english_preferred_name(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    release_dir("isco08", VERSIONS["isco08"])
    folder = release_dir("esco", VERSIONS["esco"])
    row = esco_row(folder, "skills", "en", SKILL_URI)
    want = "Python (computer programming)"
    assert row["preferredLabel"].strip() == want, row["preferredLabel"]
    # ESCO-4 (owner, 2026-11-07): the skill's isced-f parents in broaderRelationsSkillPillar_en.csv
    # become parents in iscedf2013, code `F` + the URI's digits, checked here by the English name
    # of that code in ISCEDF13.xml (ESCO-7). iscedf2013 is active, so the link resolves (#261).
    iscedf = release_dir("iscedf2013", VERSIONS["iscedf2013"])
    iscedf_en = {code: en for code, en in iscedf_codes(iscedf / ISCEDF_FILE)}
    header, pillar = read_csv(folder / "broaderRelationsSkillPillar_en.csv")
    assert {"conceptUri", "broaderUri", "broaderLabel"} <= set(header), (
        f"broaderRelationsSkillPillar_en.csv header {header}: stop and ask"
    )
    want_isced: set[str] = set()
    for r in pillar:
        m = ISCED_F_URI.match(r["broaderUri"])
        if r["conceptUri"] != SKILL_URI or m is None:
            continue
        code = f"F{m.group(1)}"
        label = r["broaderLabel"].strip().casefold()
        assert label in {n.strip().casefold() for n in iscedf_en.get(code, [])}, (
            f"{r['broaderUri']} ({r['broaderLabel']!r}) is not {code} of {ISCEDF_FILE} "
            f"({iscedf_en.get(code)}): the isced-f to iscedf2013 code reading fails, stop and ask"
        )
        want_isced.add(code)
    assert want_isced, f"{SKILL_URI} has no isced-f parent in broaderRelationsSkillPillar_en.csv"

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = _load_esco(env, ref_url)
        found = concept_names(ref_url, "esco", release_id, SKILL_URI)
        record = content(ref_url, "esco", release_id, SKILL_URI)

    assert found, f"ESCO skill {SKILL_URI} not loaded"
    assert {t for _, t, _, _, _ in found} == {"esco_skill"}, found[:1]
    names = {(lang, kind, text) for _, _, lang, kind, text in found}
    assert ("en", "esco_preferred", want) in names, (
        f"{SKILL_URI} has no English esco_preferred name {want!r}: "
        f"{sorted(n for n in names if n[1] == 'esco_preferred')[:40]}"
    )
    relations = record.get("relations") if record else None
    assert isinstance(relations, list), f"ConceptRecord without relations: {record}"
    isced_parents = {
        r.get("target_external_id")
        for r in relations
        if r.get("type") == "parent" and r.get("target_authority") == "iscedf2013"
    }
    assert isced_parents == want_isced, (
        f"{SKILL_URI} parent relations to iscedf2013 {sorted(isced_parents, key=str)} != "
        f"{sorted(want_isced)} of broaderRelationsSkillPillar_en.csv (ESCO-4); relations: "
        f"{relations}"
    )


# --------------------------------------------------------------------------- T04


@pytest.mark.refdata
def test_P0_S08_T04_distinct_names_equal_the_files(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    import psycopg

    release_dir("isco08", VERSIONS["isco08"])
    folder = release_dir("esco", VERSIONS["esco"])
    per_kind, _ = esco_files(folder)
    # The test's count: distinct (conceptUri, lang, kind, text) over every occupations_<lang>.csv
    # and skills_<lang>.csv, lang from the file name, alt and hidden labels split on newlines by
    # the test. Tuples of different languages never coincide, so the count is summed per language.
    expected = 0
    per_lang: dict[str, int] = {}
    for lang in sorted(set(per_kind["occupations"]) | set(per_kind["skills"])):
        seen: set[tuple[str, str, str]] = set()
        for kind in ESCO_CONCEPT_TYPES:
            path = per_kind[kind].get(lang)
            if path is None:
                continue
            header, rows = read_csv(path)
            assert header == ESCO_HEADERS[kind], f"{path.name} header {header}: see T01"
            for row in latest_rows(rows, path.name):
                seen.update((row["conceptUri"], k, t) for k, t in esco_row_names(row))
        per_lang[lang] = len(seen)
        expected += len(seen)
    assert expected > 0, f"no ESCO names in {folder}"

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = _load_esco(env, ref_url)
        with psycopg.connect(ref_url, autocommit=True) as conn:
            got = conn.execute(DISTINCT_NAMES_SQL, ["esco", release_id]).fetchone()

    assert got is not None
    assert got[0] == expected, (
        f"{got[0]} distinct (conceptUri, lang, kind, text) names loaded != {expected} computed "
        f"from the files (per language: {per_lang})"
    )


# --------------------------------------------------------------------------- T07


@pytest.mark.refdata
def test_P0_S08_T07_extra_unknown_column_stops_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    isco = [f"{rng.randrange(1000, 10000):04d}" for _ in range(3)]
    rows = {kind: esco_rows(rng, kind, isco) for kind in ESCO_HEADERS}
    target = rng.choice(sorted(ESCO_HEADERS))
    extra = f"extraColumn{rng.getrandbits(32):08x}"
    headers = {kind: list(h) for kind, h in ESCO_HEADERS.items()}
    headers[target].insert(rng.randint(0, len(headers[target])), extra)
    for row in rows[target]:
        row[extra] = rand_name(rng)
    version = f"1.2.1-t{rng.getrandbits(32):08x}"
    data_dir = tmp_path / "data"
    write_esco_release(data_dir, version, headers, rows)

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        r = load(env, "esco", version)
        row = release_row(ref_url, "esco", version)
        after = concept_snapshot(ref_url)

    assert extra in out(r), (
        f"load of an ESCO release whose {target}_en.csv has the extra column {extra!r} did not "
        f"name it (exit {r.returncode}):\n{out(r)[-2000:]}"
    )
    assert row is None or row["status"] not in ("validated", "active"), (
        f"the release reached status {row['status'] if row else None!r} with an unknown column"
    )
    assert after["external_concept"] == [], (
        f"{len(after['external_concept'])} rows inserted into ref.external_concept although the "
        "load stopped"
    )

    # ESCO-2 (owner, 2026-11-05: "One occupation, latest wins"): a generated release without the
    # extra column, one occupation on two rows in random order; the later row differs in its
    # labels and code. It loads, and the occupation is stored once with the later row's data.
    rows = {kind: esco_rows(rng, kind, isco) for kind in ESCO_HEADERS}
    later = rng.choice(rows["occupations"])
    later["modifiedDate"] = "2025-11-26T10:02:16.164Z"
    earlier = dict(
        later,
        modifiedDate="2025-07-31T09:38:59.122Z",
        preferredLabel=rand_name(rng),
        altLabels=rand_name(rng),
        hiddenLabels=rand_name(rng),
        code=f"{later['code']}.{rng.randint(1, 9)}",
    )
    rows["occupations"].insert(rng.randint(0, len(rows["occupations"])), earlier)
    version = f"1.2.1-d{rng.getrandbits(32):08x}"
    write_esco_release(data_dir, version, {k: list(h) for k, h in ESCO_HEADERS.items()}, rows)
    uri = later["conceptUri"]

    with fresh_stdref(refdb, work_db, tmp_path / "env-dup", data_dir) as (env, ref_url):
        release_id = load_first(env, ref_url, "esco", version)
        count = concept_count(ref_url, "esco", release_id, uri)
        found = concept_names(ref_url, "esco", release_id, uri)
        record = content(ref_url, "esco", release_id, uri)

    assert count == 1, f"{uri} (on two rows) stored {count} times, not once"
    want = {("en", kind, text) for kind, text in esco_row_names(later)}
    got = {(lang, kind, text) for _, _, lang, kind, text in found}
    assert got == want, (
        f"{uri}: stored names {sorted(got)} != the later row's {sorted(want)} (ESCO-2: the row "
        "with the latest modifiedDate wins)"
    )
    attributes = record.get("attributes") if record else None
    got_code = attributes.get("esco_code") if isinstance(attributes, dict) else None
    assert got_code == later["code"], (
        f"{uri}: attributes.esco_code {got_code!r} != the later row's {later['code']!r} (ESCO-2)"
    )

    # #261 (owner, 2026-10-29): a parent in another authority. A generated release whose
    # occupations have 4-digit ISCO-08 codes of the real isco08 release as iscoGroup, except one
    # with a 4-digit code that release does not have (the test reads `ISCO-08 EN.csv`). While
    # isco08 has no active release the parent link is deferred and esco loads; with isco08 active
    # the load fails validation naming the code. What "loaded when it activates" stores is not
    # asserted here (lead question in progress.md).
    isco_folder = release_dir("isco08", VERSIONS["isco08"])
    known = isco08_codes(isco_folder)
    groups = sorted(c for c in known if len(c) == 4)
    missing = f"{rng.randrange(10000):04d}"
    while missing in known:
        missing = f"{rng.randrange(10000):04d}"
    rows = {kind: esco_rows(rng, kind, groups) for kind in ESCO_HEADERS}
    orphan = rng.choice(rows["occupations"])
    orphan["iscoGroup"] = missing
    version = f"1.2.1-p{rng.getrandbits(32):08x}"
    data_dir = tmp_path / "data-parent"
    link_release(isco_folder, data_dir, "isco08", VERSIONS["isco08"])
    write_esco_release(data_dir, version, {k: list(h) for k, h in ESCO_HEADERS.items()}, rows)

    with fresh_stdref(refdb, work_db, tmp_path / "env-deferred", data_dir) as (env, ref_url):
        load_first(env, ref_url, "esco", version)  # isco08 not active: deferred, not a failure

    with fresh_stdref(refdb, work_db, tmp_path / "env-parent", data_dir) as (env, ref_url):
        load_first(env, ref_url, "isco08", VERSIONS["isco08"])
        r = load(env, "esco", version)
        row = release_row(ref_url, "esco", version)

    assert row is not None, f"no esco release row after the load:\n{out(r)[-2000:]}"
    assert row["status"] == "rejected", (
        f"esco with occupation {orphan['conceptUri']} whose iscoGroup {missing} is not in the "
        f"active isco08 release ended {row['status']!r}, not 'rejected' (#261):\n{out(r)[-2000:]}"
    )
    assert missing in json.dumps(row["counts"]), (
        f"authority_release.counts of the rejected esco release does not name {missing}: "
        f"{json.dumps(row['counts'])[:2000]}"
    )
    assert missing in out(r), (
        f"the load's message does not name the missing isco08 parent {missing}:\n{out(r)[-2000:]}"
    )

    # ESCO-4 (owner, 2026-11-07: "Link to iscedf2013") with the #261 rule. A generated release
    # whose skills have isced-f parents (`broaderRelationsSkillPillar_en.csv`, header read from the
    # real release, #262) with field codes of the real ISCEDF13.xml (not aggregate codes, #189):
    # with iscedf2013 active it loads and stores each link as a parent in iscedf2013 (`F` + the
    # digits). A second release gives one skill an isced-f code that ISCEDF13.xml does not have:
    # with iscedf2013 active the load fails validation naming it. One skill of both has an
    # aggregate code of ISCEDF13.xml (not loaded by iscedf2013, #189): it is counted, named in the
    # counts, and the load succeeds (ESCO-6). Without iscedf2013 active the links are deferred and
    # the first release loads (#261 rule).
    iscedf_folder = release_dir("iscedf2013", VERSIONS["iscedf2013"])
    iscedf = iscedf_codes(iscedf_folder / ISCEDF_FILE)
    fields = sorted(c for c, en in iscedf if not iscedf_aggregate(c, en))
    nfd_fields = sorted(  # aggregate codes of the form F + 2-4 digits, e.g. F0410
        c
        for c, en in iscedf
        if iscedf_aggregate(c, en)
        and c.startswith("F")
        and ISCED_F_URI.match(f"http://data.europa.eu/esco/isced-f/{c[1:]}")
    )
    assert nfd_fields, f"{ISCEDF_FILE} has no aggregate code of the form F + 2-4 digits"
    pillar_header, _ = read_csv(
        release_dir("esco", VERSIONS["esco"]) / "broaderRelationsSkillPillar_en.csv"
    )
    lost = f"{rng.randrange(10000):04d}"
    while f"F{lost}" in {c for c, _ in iscedf}:
        lost = f"{rng.randrange(10000):04d}"
    rows = {kind: esco_rows(rng, kind, isco) for kind in ESCO_HEADERS}
    linked = {s["conceptUri"]: rng.choice(fields) for s in rows["skills"]}
    nfd_uri = rng.choice(sorted(linked))
    nfd_code = rng.choice(nfd_fields)
    linked[nfd_uri] = nfd_code
    data_dir = tmp_path / "data-isced"
    link_release(iscedf_folder, data_dir, "iscedf2013", VERSIONS["iscedf2013"])

    def isced_release(version: str, codes: dict[str, str]) -> None:
        folder = write_esco_release(
            data_dir, version, {k: list(h) for k, h in ESCO_HEADERS.items()}, rows
        )
        pairs = [
            {
                "conceptType": "KnowledgeSkillCompetence",
                "conceptUri": uri,
                "broaderType": "SkillGroup",
                "broaderUri": f"http://data.europa.eu/esco/isced-f/{code[1:]}",
                "broaderLabel": rand_name(rng),
            }
            for uri, code in codes.items()
        ]
        write_esco_csv(folder / "broaderRelationsSkillPillar_en.csv", pillar_header, pairs)
        write_sums_and_manifest(folder, "esco", version)

    good = f"1.2.1-i{rng.getrandbits(32):08x}"
    isced_release(good, linked)
    orphan_uri = rng.choice(sorted(u for u in linked if u != nfd_uri))
    broken = f"1.2.1-j{rng.getrandbits(32):08x}"
    isced_release(broken, {**linked, orphan_uri: f"F{lost}"})

    with fresh_stdref(refdb, work_db, tmp_path / "env-isced-deferred", data_dir) as (env, ref_url):
        load_first(env, ref_url, "esco", good)  # iscedf2013 not active: deferred, not a failure

    with fresh_stdref(refdb, work_db, tmp_path / "env-isced", data_dir) as (env, ref_url):
        load_first(env, ref_url, "iscedf2013", VERSIONS["iscedf2013"])
        release_id = load_first(env, ref_url, "esco", good)
        stored = records(ref_url, "esco", release_id)
        good_row = release_row(ref_url, "esco", good)

    assert good_row is not None
    good_counts = json.dumps(good_row["counts"], ensure_ascii=False)
    assert nfd_code in good_counts or f"isced-f/{nfd_code[1:]}" in good_counts, (
        f"the isced-f parent {nfd_code} of {nfd_uri}, an aggregate code iscedf2013 does not load, "
        f"is not named in authority_release.counts (ESCO-6): {good_counts[:2000]}"
    )
    wrong_links = []
    for uri, code in sorted(linked.items()):
        if uri == nfd_uri:
            continue
        relations = stored[uri]["content"].get("relations") if uri in stored else None
        got_links = sorted(
            str(r.get("target_external_id"))
            for r in (relations if isinstance(relations, list) else [])
            if r.get("type") == "parent" and r.get("target_authority") == "iscedf2013"
        )
        if got_links != [code]:
            wrong_links.append((uri, got_links, code))
    assert not wrong_links, (
        f"{len(wrong_links)} generated skills whose iscedf2013 parent relations are not their "
        f"isced-f parent (ESCO-4); (uri, stored, expected): {wrong_links[:5]}"
    )

    with fresh_stdref(refdb, work_db, tmp_path / "env-isced-lost", data_dir) as (env, ref_url):
        load_first(env, ref_url, "iscedf2013", VERSIONS["iscedf2013"])
        r = load(env, "esco", broken)
        row = release_row(ref_url, "esco", broken)

    names_of_lost = (f"F{lost}", f"http://data.europa.eu/esco/isced-f/{lost}")
    assert row is not None, f"no esco release row after the load:\n{out(r)[-2000:]}"
    assert row["status"] == "rejected", (
        f"esco with skill {orphan_uri} whose isced-f parent {lost} is not in the active "
        f"iscedf2013 release ended {row['status']!r}, not 'rejected' (ESCO-4, #261):\n"
        f"{out(r)[-2000:]}"
    )
    assert any(n in json.dumps(row["counts"]) for n in names_of_lost), (
        f"authority_release.counts of the rejected esco release names neither of {names_of_lost}: "
        f"{json.dumps(row['counts'])[:2000]}"
    )
    assert any(n in out(r) for n in names_of_lost), (
        f"the load's message names neither of {names_of_lost} (the missing iscedf2013 parent):\n"
        f"{out(r)[-2000:]}"
    )
