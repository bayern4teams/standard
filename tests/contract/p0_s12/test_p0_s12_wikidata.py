"""P0-S12 contract tests T01-T04 and T08: the Wikidata extract (10-phase-0.md P0-S12;
reference-data-setup §4.11; 03 §9; owner answers #214-#220, #225).

T01 runs `std refdata fetch --source wikidata` into a temporary STD_DATA_DIR while §4.11 has no
line `QLever terms: verified <date>, <URL>` (the gate, #214). T02 checks the committed queries
statically (#215) and reads the owner's fetched release through the locked release fixture
(`release wikidata/<date> missing`, 03 §9), then loads it. T03, T04 and T08 load generated
releases in the SPARQL TSV format into a fresh stdref (`p0_s07_refdata.fresh_stdref`); they need
no network and no gate.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from random import Random

import pytest
from contract.p0_s06.p0_s06_refdata import data_env
from contract.p0_s07.p0_s07_refdata import fresh_stdref, load, load_first, out, release_row
from contract.p0_s11.p0_s11_refdata import release
from p0_s12_refdata import (
    ATTRIBUTES,
    ENTITY_PREFIX,
    GATE_MESSAGE,
    GATE_RECORD,
    PROPERTIES,
    QID,
    REFERENCE_SETUP,
    SOURCE,
    SRC_KINDS,
    TSV_HEADER,
    WIKIDATA_KINDS,
    active_records,
    concepts_of,
    gen_items,
    gen_version,
    malformed_qid,
    name_triples,
    query_files,
    tsv_data_rows,
    tsv_name,
    tsv_row,
    write_wikidata_release,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb
from support.evidence import save_json

# --------------------------------------------------------------------------- T01


def _gate_records() -> list[str]:
    """The lines of reference-data-setup.md §4.11 that record the QLever terms as verified (the
    line `QLever terms: verified <date>, <URL>` of #214, not the prose that quotes it)."""
    text = REFERENCE_SETUP.read_text(encoding="utf-8")
    m = re.search(r"^### 4\.11 .*?(?=^##)", text, re.MULTILINE | re.DOTALL)
    assert m, f"{REFERENCE_SETUP.name} has no section 4.11 (Wikidata extract)"
    return [ln for ln in m.group(0).splitlines() if GATE_RECORD.search(ln)]


def test_P0_S12_T01_fetch_wikidata_refused_while_qlever_terms_unverified(
    refdb: PgServer, tmp_path: Path
) -> None:
    # The Given (#214): handoff 02 has not yet added the line `QLever terms: verified <date>,
    # <URL>` to reference-data-setup.md §4.11, so the gate is closed.
    records = _gate_records()
    assert records == [], (
        "T01's Given does not hold: reference-data-setup.md §4.11 records the QLever terms "
        f"({records[0].strip()!r}); the gate is open, so T01 is rewritten in a `TEST` commit (#214)"
    )
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = data_env(refdb, tmp_path / "env", data_dir)

    r = run_std(["refdata", "fetch", "--source", SOURCE], env)

    assert r.returncode != 0, f"`std refdata fetch --source wikidata` exited 0:\n{out(r)[-2000:]}"
    assert GATE_MESSAGE in out(r), (
        f"`std refdata fetch --source wikidata` did not say {GATE_MESSAGE!r}:\n{out(r)[-2000:]}"
    )
    # The loader runs only after the gate (P0-S12): nothing is written into the data folder.
    written = sorted(str(p.relative_to(data_dir)) for p in data_dir.rglob("*") if p.is_file())
    assert written == [], f"the refused fetch wrote files: {written[:20]}"


# --------------------------------------------------------------------------- T02


@pytest.mark.refdata
def test_P0_S12_T02_every_query_returns_tsv_and_counts_per_property(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    queries = query_files()  # one checked `.rq` per property, before any data is read
    assert sorted(queries) == sorted(PROPERTIES)

    folder, version = release(SOURCE)  # `release wikidata/<date> missing` until the owner fetched
    expected: dict[str, int] = {}
    for prop in PROPERTIES:
        path = folder / tsv_name(prop)
        assert path.is_file(), (
            f"{path.name} (the result of {queries[prop].name}) is not in {folder}: every query "
            "runs and returns TSV (P0-S12 T02)"
        )
        header, rows = tsv_data_rows(path)
        assert header == TSV_HEADER, f"{path.name} header {header!r} != {TSV_HEADER!r}"
        expected[prop] = rows
    save_json("t02_tsv_rows", {"version": version, "rows": expected})

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        load_first(env, ref_url, SOURCE, version)
        row = release_row(ref_url, SOURCE, version)

    assert row is not None
    counts = row["counts"]
    # #217: the row counts per property are `counts.per_property = {"P4652": n, …}`.
    stored = counts.get("per_property") if isinstance(counts, dict) else None
    assert isinstance(stored, dict), (
        f"authority_release.counts has no mapping `per_property` (#217): "
        f"{json.dumps(counts)[:2000]}"
    )
    assert stored == expected, (
        f"counts.per_property {stored} != the TSV data rows per property {expected}"
    )


# --------------------------------------------------------------------------- T03


def test_P0_S12_T03_malformed_qid_reported_not_loaded(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_items(rng, rng.randint(5, 15))
    bad = malformed_qid(rng)
    assert not QID.fullmatch(bad), f"generated malformed QID {bad!r} matches ItemId::PATTERN"
    prop = rng.choice(PROPERTIES)
    value = '"t03"' if prop != "P856" else "<https://t03.example/>"
    bad_row = tsv_row(bad, value, "T03", "en", rng.choice(sorted(SRC_KINDS)))
    data_dir = tmp_path / "data"
    version = gen_version(rng)
    write_wikidata_release(data_dir, version, items, {prop: [bad_row]})

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        r = load(env, SOURCE, version)
        row = release_row(ref_url, SOURCE, version)
        loaded = concepts_of(ref_url, SOURCE)

    # #220: the rest of the release loads.
    assert r.returncode == 0, (
        f"`std refdata load` of a release with one malformed QID ({ENTITY_PREFIX}{bad} in "
        f"{tsv_name(prop)}) exited {r.returncode}; the rest loads (#220):\n{out(r)[-2000:]}"
    )
    assert row is not None and row["status"] == "active", (
        f"release {SOURCE}/{version} is {row and row['status']!r}, not active (#220)"
    )
    # Reported (#220): a documented exclusion in `counts.excluded` naming the QID.
    counts = row["counts"]
    assert isinstance(counts, dict) and "excluded" in counts, (
        f"authority_release.counts has no `excluded`: {json.dumps(counts)[:2000]}"
    )
    excluded_text = json.dumps(counts["excluded"], ensure_ascii=False)
    assert bad in excluded_text, (
        f"counts.excluded does not name the malformed QID {bad!r} ({ENTITY_PREFIX}{bad} in "
        f"{tsv_name(prop)}): {excluded_text[:1500]}"
    )
    # Not loaded: no concept carries it, and every stored QID is well formed.
    ids = [external_id for external_id, _type, _status in loaded]
    assert bad not in ids, f"the malformed QID {bad!r} was loaded as a concept"
    wrong = [i for i in ids if not QID.fullmatch(i)]
    assert wrong == [], f"concepts of wikidata with malformed QIDs: {wrong[:10]}"
    # Nor under a repaired ID, and nothing else is lost: the concepts are the generated items.
    extra = sorted(set(ids) - set(items))
    assert extra == [], f"concepts of wikidata that are not generated items: {extra[:10]}"
    missing = sorted(set(items) - set(ids))
    assert missing == [], f"{len(missing)} generated items are no concept, e.g. {missing[:5]}"


# --------------------------------------------------------------------------- T04


def test_P0_S12_T04_every_wikidata_name_has_an_untrusted_kind(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_items(rng, rng.randint(5, 15))
    data_dir = tmp_path / "data"
    version = gen_version(rng)
    write_wikidata_release(data_dir, version, items)

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, SOURCE, version)
        stored = active_records(ref_url, SOURCE)

    missing = sorted(set(items) - set(stored))
    assert not missing, f"{len(missing)} generated items are no concept, e.g. {missing[:5]}"
    for qid, item in items.items():
        triples = name_triples(stored[qid])
        kinds = {kind for _text, _lang, kind in triples}
        # #125 and the P0-S13 trust table: wikidata_label and wikidata_alias are untrusted, so
        # seeding gives them `trusted = false` (P0-S13 T08 checks the entity side).
        assert kinds <= WIKIDATA_KINDS, (
            f"{qid} has name kinds {sorted(kinds - WIKIDATA_KINDS)} outside "
            f"{sorted(WIKIDATA_KINDS)}"
        )
        # Its TSV names, each with the kind its `?src` gives (P0-S12, #218, #219).
        want = {(text, lang, SRC_KINDS[src]) for text, lang, src in item["names"]}
        got = set(triples)
        assert got == want, (
            f"{qid} names differ from its TSV names: missing {sorted(want - got)}, extra "
            f"{sorted(got - want)}"
        )


# --------------------------------------------------------------------------- T08


def test_P0_S12_T08_attribute_names_per_property_match_the_plan(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_items(rng, rng.randint(12, 24))
    data_dir = tmp_path / "data"
    version = gen_version(rng)
    write_wikidata_release(data_dir, version, items)

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, SOURCE, version)
        stored = active_records(ref_url, SOURCE)

    missing = sorted(set(items) - set(stored))
    assert not missing, f"{len(missing)} generated items are no concept, e.g. {missing[:5]}"
    seen: set[str] = set()
    for qid, item in items.items():
        # #225: the attributes are the external IDs found, under the plan's name per property.
        want = {ATTRIBUTES[prop] for prop in item["props"]}
        attrs = stored[qid].get("attributes") or {}
        assert isinstance(attrs, dict), f"{qid} attributes are not a mapping: {attrs!r}"
        assert set(attrs) == want, (
            f"{qid} (in {', '.join(sorted(tsv_name(p) for p in item['props']))}) has attribute "
            f"names {sorted(attrs)}, expected {sorted(want)} (P0-S12, #225)"
        )
        empty = sorted(name for name in want if attrs[name] in (None, "", []))
        assert empty == [], f"{qid} attributes without a value: {empty}"
        seen |= set(item["props"])
    assert seen == set(PROPERTIES), f"the generated items miss {sorted(set(PROPERTIES) - seen)}"
