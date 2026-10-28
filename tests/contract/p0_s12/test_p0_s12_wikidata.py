"""P0-S12 contract tests T01-T04: the Wikidata extract (10-phase-0.md P0-S12; reference-data-setup
§4.11; 03 §9).

T01 runs `std refdata fetch --source wikidata` into a temporary STD_DATA_DIR while the QLever terms
are not recorded (the gate). T02 checks the committed queries and reads the owner's fetched release
through the locked release fixture (`release wikidata/<date> missing`, 03 §9), then loads it. T03
and T04 load generated releases in the SPARQL TSV format into a fresh stdref
(`p0_s07_refdata.fresh_stdref`); they need no network and no gate.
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
    ENTITY_PREFIX,
    GATE_MESSAGE,
    PROPERTIES,
    QID,
    REFERENCE_SETUP,
    SOURCE,
    TSV_HEADER,
    WIKIDATA_KINDS,
    active_records,
    concepts_of,
    gen_items,
    gen_version,
    int_maps,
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


def _qlever_terms_line() -> str:
    """The line of reference-data-setup.md §4.11 that states the QLever usage terms."""
    text = REFERENCE_SETUP.read_text(encoding="utf-8")
    m = re.search(r"^### 4\.11 .*?(?=^##)", text, re.MULTILINE | re.DOTALL)
    assert m, f"{REFERENCE_SETUP.name} has no section 4.11 (Wikidata extract)"
    lines = [ln for ln in m.group(0).splitlines() if "QLever" in ln and "terms" in ln]
    assert lines, f"§4.11 of {REFERENCE_SETUP.name} has no line about the QLever usage terms"
    return lines[0]


def test_P0_S12_T01_fetch_wikidata_refused_while_qlever_terms_unverified(
    refdb: PgServer, tmp_path: Path
) -> None:
    # The Given: handoff 02 has not recorded the QLever terms, so §4.11 still marks them
    # UNVERIFIED (handoff 02 replaces the mark with the verified facts).
    line = _qlever_terms_line()
    assert "UNVERIFIED" in line, (
        "T01's Given does not hold: reference-data-setup.md §4.11 no longer marks the QLever "
        f"usage terms UNVERIFIED ({line.strip()!r}); the gate is open, ask the owner how T01 "
        "runs now (evidence/P0-S12/progress.md, test writer question 1)"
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
    # The plan says the row counts are stored per property in `counts`, without naming the key:
    # the test looks for a mapping keyed by the twelve property IDs at the top or one level down.
    maps = [m for m in int_maps(counts, 1) if set(PROPERTIES) <= set(m)]
    assert maps, (
        f"authority_release.counts has no mapping keyed by the {len(PROPERTIES)} properties: "
        f"{json.dumps(counts)[:2000]}"
    )
    stored = {p: maps[0][p] for p in PROPERTIES}
    assert stored == expected, (
        f"row counts per property in counts {stored} != the TSV data rows {expected}"
    )


# --------------------------------------------------------------------------- T03


def test_P0_S12_T03_malformed_qid_reported_not_loaded(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_items(rng, rng.randint(5, 15))
    bad = malformed_qid(rng)
    assert not QID.fullmatch(bad), f"generated malformed QID {bad!r} matches ItemId::PATTERN"
    prop = rng.choice(PROPERTIES)
    bad_row = tsv_row(bad, '"t03"' if prop != "P856" else "<https://t03.example/>", "T03", "en")
    data_dir = tmp_path / "data"
    version = gen_version(rng)
    write_wikidata_release(data_dir, version, items, {prop: [bad_row]})

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        r = load(env, SOURCE, version)
        row = release_row(ref_url, SOURCE, version)
        loaded = concepts_of(ref_url, SOURCE)

    # Reported: the malformed QID is named by the load, in its output or in the release counts.
    counts_text = json.dumps(row["counts"], ensure_ascii=False) if row else ""
    assert bad in out(r) or bad in counts_text, (
        f"the malformed QID {bad!r} ({ENTITY_PREFIX}{bad} in {tsv_name(prop)}) is not reported "
        f"(exit {r.returncode}; release row {row and row['status']!r}; counts "
        f"{counts_text[:1500]}):\n{out(r)[-2000:]}"
    )
    # Not loaded: no concept carries it, and every stored QID is well formed.
    ids = [external_id for external_id, _type, _status in loaded]
    assert bad not in ids, f"the malformed QID {bad!r} was loaded as a concept"
    wrong = [i for i in ids if not QID.fullmatch(i)]
    assert wrong == [], f"concepts of wikidata with malformed QIDs: {wrong[:10]}"
    # Nor under a repaired ID: every concept is one of the generated, well-formed items.
    extra = sorted(set(ids) - set(items))
    assert extra == [], f"concepts of wikidata that are not generated items: {extra[:10]}"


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
        got = {(text, lang) for text, lang, _kind in triples}
        assert got == set(item["names"]), (
            f"{qid} names {sorted(got)} != the TSV names {sorted(item['names'])}"
        )
