"""P0-S11 contract test T06 (M, #205, #212): generated small `cpe`, `linguist` and `psl` releases
(10-phase-0.md P0-S11; 03 §9 edge cases).

The test writes the three releases in their real formats from the run seed
(`p0_s11_refdata.write_cpe_release`, `write_linguist_release`, `psl_text`), loads them with
`std refdata load` into a fresh stdref (`p0_s07_refdata.fresh_stdref`) and reads the outcome with
its own SQL (D1). Expected values follow from the plan's rules applied to the generated input:

- CPE: one `cpe_product` per distinct vendor:product; names `cpe_derived_title` (each title with
  the version token removed) and `cpe_derived_key` (`product` with `_` -> space); attributes
  `vendor` and `product` (quoted values stored unescaped, #263); status `deprecated` only if all
  of the product's CPE names are deprecated, else `active`.
- linguist: one `linguist_language` per top-level key, found by its `linguist_name` (#213), with the
  attribute `type`.
- PSL: not concepts; the load validates `// ===BEGIN ICANN DOMAINS===` and records
  `counts.icann_rules` and `counts.private_rules` (#263). A
  file without that line fails the load (P0-S07: a release that fails validation ends `rejected`).

ISO 639-3 retirements and name-index tests come with their files (handoff 02, #212); T03 covers
the ISO 639-3 rules the real file has.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import (
    fresh_stdref,
    load,
    load_first,
    names,
    out,
    records,
    release_row,
)
from p0_s11_refdata import (
    CPE_DERIVED_KEY,
    CPE_DERIVED_TITLE,
    CPE_TYPE,
    ICANN_BEGIN,
    LINGUIST_NAME,
    LINGUIST_TYPE,
    psl_rules,
    psl_text,
    write_cpe_release,
    write_linguist_release,
    write_psl_release,
)
from support.containers import PgServer, WorkDb
from support.evidence import save_json
from support.gen import SEED, rng

CONCEPT_COUNT_SQL = (
    "SELECT count(*) FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id WHERE a.code = %s"
)


def _concept_count(ref_url: str, source: str) -> int:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        row = conn.execute(CONCEPT_COUNT_SQL, [source]).fetchone()
    assert row is not None
    return int(row[0])


def test_P0_S11_T06_generated_releases_cpe_linguist_psl_rules(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    r = rng("P0-S11-T06")
    start = date(2026, 1, 1).toordinal()
    bad_version, version = (
        date.fromordinal(start + d).isoformat() for d in sorted(r.sample(range(300), 2))
    )
    data_dir = tmp_path / "data"
    cpe_want = write_cpe_release(data_dir, version, r)
    linguist_want = write_linguist_release(data_dir, version, r)
    psl_good, psl_good_counts = psl_text(r, co_uk=r.random() < 0.5)
    psl_bad, _ = psl_text(r, co_uk=True, icann_marker=False)
    # The test's own reading of its two PSL files: the marker is in one and not in the other.
    assert ICANN_BEGIN in psl_good.splitlines() and psl_rules(psl_good)[0], "generated PSL"
    assert ICANN_BEGIN not in psl_bad.splitlines(), "generated PSL without the marker"
    write_psl_release(data_dir, bad_version, psl_bad)
    write_psl_release(data_dir, version, psl_good)
    statuses = sorted(w["status"] for w in cpe_want.values())
    # The generated release has quoted CPE values (#263): their unquoted forms hold `@`, `:`, `+`.
    quoted_pairs = sorted(p for p in cpe_want if any(c in "@:+" for c in "".join(p)))
    assert any(":" in v for v, _ in quoted_pairs) and any("+" in p for _, p in quoted_pairs), (
        f"generated CPE pairs with quoted values {quoted_pairs}"
    )
    assert "deprecated" in statuses and "active" in statuses, f"generated CPE statuses {statuses}"

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        cpe_id = load_first(env, ref_url, "cpe", version)
        cpe_got = records(ref_url, "cpe", cpe_id)
        linguist_id = load_first(env, ref_url, "linguist", version)
        linguist_got = records(ref_url, "linguist", linguist_id)
        bad = load(env, "psl", bad_version)
        bad_row = release_row(ref_url, "psl", bad_version)
        load_first(env, ref_url, "psl", version)
        psl_row = release_row(ref_url, "psl", version) or {}
        psl_concepts = _concept_count(ref_url, "psl")
    save_json(
        "t06_generated_releases",
        {
            "seed": SEED,
            "version": version,
            "cpe_pairs": len(cpe_want),
            "cpe_names": sum(w["cpe_names"] for w in cpe_want.values()),
            "cpe_deprecated_pairs": statuses.count("deprecated"),
            "linguist_languages": len(linguist_want),
            "psl_rules": psl_good_counts,
            "psl_counts_stored": psl_row.get("counts"),
            "psl_without_marker": {"exit": bad.returncode, "status": (bad_row or {}).get("status")},
        },
    )

    # CPE: one cpe_product per vendor:product, found by its vendor and product attributes.
    by_pair: dict[tuple[Any, Any], dict[str, Any]] = {}
    for rec in cpe_got.values():
        attrs = rec["content"].get("attributes") or {}
        pair = (attrs.get("vendor"), attrs.get("product"))
        assert rec["concept_type"] == CPE_TYPE, f"CPE concept {pair} has type {rec['concept_type']}"
        assert pair not in by_pair, f"two CPE concepts have vendor/product attributes {pair}"
        by_pair[pair] = rec
    assert set(by_pair) == set(cpe_want), (
        f"CPE concepts by (vendor, product) attribute: {sorted(map(str, by_pair))}; the release "
        f"has the pairs {sorted(cpe_want)} (seed {SEED})"
    )
    wrong: list[tuple[object, ...]] = []
    for pair, want in cpe_want.items():
        rec = by_pair[pair]
        expected_names = {(t, CPE_DERIVED_TITLE) for t in want["titles"]} | {
            (want["key"], CPE_DERIVED_KEY)
        }
        stored = set(names(rec))
        if stored != expected_names:
            wrong.append(
                (pair, "names", sorted(stored - expected_names), sorted(expected_names - stored))
            )
        if rec["status"] != want["status"]:
            wrong.append(
                (
                    pair,
                    "status",
                    rec["status"],
                    want["status"],
                    want["deprecated_names"],
                    want["cpe_names"],
                )
            )
    assert not wrong, (
        f"{len(wrong)} CPE concepts differ from the rules ((vendor, product), what, stored, "
        f"expected; for names: stored but not expected, expected but not stored; for status: "
        f"deprecated names of all names; seed {SEED}): {wrong}"
    )

    # linguist: one linguist_language per top-level key, with the attribute `type`.
    types: dict[str, object] = {}
    for rec in linguist_got.values():
        keys = [t for t, k in names(rec) if k == LINGUIST_NAME]
        assert rec["concept_type"] == LINGUIST_TYPE and len(keys) == 1, (
            f"linguist concept of type {rec['concept_type']} with {LINGUIST_NAME} names {keys}"
        )
        assert keys[0] not in types, f"two linguist concepts have the {LINGUIST_NAME} {keys[0]!r}"
        types[keys[0]] = (rec["content"].get("attributes") or {}).get("type")
    assert types == linguist_want, (
        f"linguist `type` attributes by {LINGUIST_NAME}: {types}; languages.yml gives "
        f"{linguist_want} (seed {SEED})"
    )

    # PSL: a file without the ICANN marker fails the load; the valid one loads no concepts and
    # records its counts.
    assert bad.returncode != 0, (
        f"`std refdata load --source psl --version {bad_version}` of a file without "
        f"{ICANN_BEGIN!r} exited 0:\n{out(bad)[-2000:]}"
    )
    assert bad_row is not None and bad_row["status"] == "rejected", (
        f"the psl release without {ICANN_BEGIN!r} has the row {bad_row}, not status 'rejected'"
    )
    assert psl_concepts == 0, f"the psl loads made {psl_concepts} concepts (PSL: not concepts)"
    counts = psl_row.get("counts")
    assert isinstance(counts, dict) and counts, (
        f"the psl release recorded no counts: authority_release.counts = {counts!r}"
    )
    # #263: the rule counts of the two sections, one per rule line (wildcard and exception rules
    # included), from the test's own reading of the file and from the generator's lists.
    own = {"icann_rules": len(psl_rules(psl_good)[0]), "private_rules": len(psl_rules(psl_good)[1])}
    assert own == psl_good_counts, f"generated PSL counts {psl_good_counts}, read back {own}"
    got = {k: counts.get(k) for k in own}
    assert got == own, (
        f"authority_release.counts of the psl release has {got} for counts.icann_rules / "
        f"counts.private_rules; the file has {own} (#263, seed {SEED}); counts = {counts}"
    )
