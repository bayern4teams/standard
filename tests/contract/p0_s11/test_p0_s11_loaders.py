"""P0-S11 contract tests T01-T03: the CPE, linguist and ISO 639-3 loaders (10-phase-0.md P0-S11;
03 §9).

All three read the real release (`refdata`, #116), load it with `std refdata load` into a fresh
stdref (`p0_s07_refdata.fresh_stdref`) and compare the outcome, read with the test's own SQL, with
what the test reads from the same file. Facts the plan names are checked against the file first,
so the oracle itself is proven (L2).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from contract.p0_s07.p0_s07_refdata import RECORDS_SQL, fresh_stdref, load_first, names, records
from p0_s11_refdata import (
    CPE_FILE,
    CPE_FS_FIELDS,
    CPE_PRODUCT,
    CPE_TYPE,
    CPE_VENDOR,
    ISO639_CODE,
    ISO639_FILE,
    ISO639_REF_NAME,
    ISO639_TYPE,
    ISO639_VERSION,
    LINGUIST_ALIAS,
    LINGUIST_FILE,
    LINGUIST_NAME,
    LINGUIST_TYPE,
    TYPE_COUNT_SQL,
    cpe_chunks,
    iso639_codes,
    iso639_rows,
    linguist_languages,
    release,
    split_cpe_fs,
    type_counts,
    unquote_cpe,
)
from support.containers import PgServer, WorkDb
from support.evidence import save_json, save_sql

# --------------------------------------------------------------------------- T01


@pytest.mark.refdata
def test_P0_S11_T01_cpe_keys_and_one_concept_per_vendor_product(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    source = "cpe"
    folder, version = release(source)
    path = folder / CPE_FILE
    assert path.is_file(), f"{CPE_FILE} is not in {folder} (reference-data-setup §4.9)"

    # The keys of 10-phase-0.md P0-S11: products[].cpe.cpeName, titles[], deprecated,
    # deprecatedBy. cpeName is a CPE 2.3 formatted string (NISTIR 7695 §6.2).
    members = products = with_deprecated_by = 0
    pairs: set[tuple[str, str]] = set()
    for member, data in cpe_chunks(path):
        members += 1
        items = data.get("products")
        assert isinstance(items, list), f"{member}: no `products` list (keys {sorted(data)})"
        for i, item in enumerate(items):
            cpe = item.get("cpe") if isinstance(item, dict) else None
            assert isinstance(cpe, dict), f"{member}: products[{i}] has no `cpe` object"
            name = cpe.get("cpeName")
            assert isinstance(name, str), f"{member}: products[{i}].cpe.cpeName is {name!r}"
            titles = cpe.get("titles")
            assert isinstance(titles, list) and all(
                isinstance(t, dict) and isinstance(t.get("title"), str) for t in titles
            ), f"{member}: products[{i}].cpe.titles is not a list of {{title: str}}: {titles!r}"
            assert isinstance(cpe.get("deprecated"), bool), (
                f"{member}: products[{i}].cpe.deprecated is {cpe.get('deprecated')!r}"
            )
            if "deprecatedBy" in cpe:
                assert isinstance(cpe["deprecatedBy"], list), (
                    f"{member}: products[{i}].cpe.deprecatedBy is not a list"
                )
                with_deprecated_by += 1
            fields = split_cpe_fs(name)
            assert len(fields) == CPE_FS_FIELDS and fields[:2] == ["cpe", "2.3"], (
                f"{member}: products[{i}].cpe.cpeName is not a CPE 2.3 formatted string "
                f"({len(fields)} fields)"
            )
            # Pairs after NISTIR 7695 unescaping; `-` (NA) counts as a vendor or product (#213).
            pairs.add((unquote_cpe(fields[CPE_VENDOR]), unquote_cpe(fields[CPE_PRODUCT])))
            products += 1
    assert members and products, f"{CPE_FILE}: {members} JSON members, {products} products"
    assert with_deprecated_by, f"{CPE_FILE}: no products[].cpe.deprecatedBy in {products} products"
    save_json(
        "t01_cpe_file_counts",
        {
            "version": version,
            "json_members": members,
            "cpe_names": products,
            "with_deprecatedBy": with_deprecated_by,
            "distinct_vendor_product": len(pairs),
        },
    )

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, source, version)
        counts = type_counts(ref_url, source, release_id)
    save_sql("t01_cpe_concept_types", TYPE_COUNT_SQL, sorted(counts.items()))

    # One concept cpe_product per distinct vendor:product (#125); versions are dropped.
    assert counts == {CPE_TYPE: len(pairs)}, (
        f"concepts of the cpe release by type: {counts}; the feed has {len(pairs)} distinct "
        f"vendor:product pairs over {products} CPE names (one {CPE_TYPE} each, #125)"
    )


# --------------------------------------------------------------------------- T02


@pytest.mark.refdata
def test_P0_S11_T02_linguist_aliases_equal_the_yaml(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    source = "linguist"
    folder, version = release(source)
    langs = linguist_languages(folder / LINGUIST_FILE)
    expected: dict[str, set[str]] = {}
    for key, value in langs.items():
        aliases = value.get("aliases") or []
        assert isinstance(aliases, list) and all(isinstance(a, str) for a in aliases), (
            f"{LINGUIST_FILE}: aliases of {key!r} are not a list of strings: {aliases!r}"
        )
        expected[key] = set(aliases)
    assert "Python" in expected, f"{LINGUIST_FILE} has no top-level key 'Python'"
    file_has_python3 = "python3" in expected["Python"]
    save_json(
        "t02_linguist_file_counts",
        {
            "version": version,
            "languages": len(expected),
            "aliases": sum(len(a) for a in expected.values()),
            "python_lists_python3": file_has_python3,
        },
    )

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, source, version)
        found = records(ref_url, source, release_id)
    save_sql(
        "t02_linguist_records",
        RECORDS_SQL,
        [(len(found), sum(1 for r in found.values() if r["concept_type"] == LINGUIST_TYPE))],
    )

    # One concept linguist_language per top-level key; the key is its linguist_name.
    loaded: dict[str, set[str]] = {}
    for external_id, rec in found.items():
        assert rec["concept_type"] == LINGUIST_TYPE, (
            f"concept {external_id!r} has type {rec['concept_type']!r}, not {LINGUIST_TYPE!r}"
        )
        texts = names(rec)
        keys = [t for t, k in texts if k == LINGUIST_NAME]
        assert len(keys) == 1, (
            f"concept {external_id!r} has {len(keys)} {LINGUIST_NAME} names (one per top-level "
            f"key): {keys}"
        )
        assert keys[0] not in loaded, f"two concepts have the {LINGUIST_NAME} {keys[0]!r}"
        loaded[keys[0]] = {t for t, k in texts if k == LINGUIST_ALIAS}
    assert set(loaded) == set(expected), (
        f"{len(loaded)} concepts for {len(expected)} top-level keys; keys without a concept: "
        f"{sorted(set(expected) - set(loaded))[:20]}; concepts without a key: "
        f"{sorted(set(loaded) - set(expected))[:20]}"
    )

    # The plan's example: Python has the trusted alias python3 if languages.yml lists it.
    assert ("python3" in loaded["Python"]) == file_has_python3, (
        f"Python's {LINGUIST_ALIAS} names {sorted(loaded['Python'])}; languages.yml "
        f"{'lists' if file_has_python3 else 'does not list'} python3"
    )
    # The alias sets, exactly, for every language.
    differ = {
        key: {
            "missing": sorted(expected[key] - loaded[key]),
            "extra": sorted(loaded[key] - expected[key]),
        }
        for key in expected
        if loaded[key] != expected[key]
    }
    assert not differ, (
        f"{len(differ)} languages whose {LINGUIST_ALIAS} names differ from languages.yml "
        f"`aliases`: {dict(list(differ.items())[:10])}"
    )


# --------------------------------------------------------------------------- T03


@pytest.mark.refdata
def test_P0_S11_T03_iso639_deu_and_one_concept_per_row(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    source = "iso639_3"
    folder, version = release(source, ISO639_VERSION)
    _header, rows = iso639_rows(folder / ISO639_FILE)
    ids = [r["Id"] for r in rows]
    assert len(set(ids)) == len(rows), f"{ISO639_FILE}: {len(rows) - len(set(ids))} repeated Ids"
    deu = [r for r in rows if r["Id"] == "deu"]
    assert len(deu) == 1, f"{ISO639_FILE}: {len(deu)} rows with Id 'deu'"
    # The plan's example, checked against the file first.
    assert deu[0]["Ref_Name"] == "German", f"deu Ref_Name in the file: {deu[0]['Ref_Name']!r}"
    deu_codes = iso639_codes(deu[0])
    assert deu_codes == {"ger", "deu", "de"}, f"deu codes in the file: {sorted(deu_codes)}"
    save_json("t03_iso639_file_counts", {"version": version, "rows": len(rows)})

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, source, version)
        counts = type_counts(ref_url, source, release_id)
        found = records(ref_url, source, release_id)
    save_sql("t03_iso639_concept_types", TYPE_COUNT_SQL, sorted(counts.items()))

    # One concept iso639_3_language per Id: the concept count equals the file's rows.
    assert counts == {ISO639_TYPE: len(rows)}, (
        f"concepts of the iso639_3 release by type: {counts}; {ISO639_FILE} has {len(rows)} rows"
    )
    holders = [rec for rec in found.values() if ("deu", ISO639_CODE) in names(rec)]
    assert len(holders) == 1, f"{len(holders)} concepts have the {ISO639_CODE} 'deu'"
    texts = names(holders[0])
    ref_names = {t for t, k in texts if k == ISO639_REF_NAME}
    codes = {t for t, k in texts if k == ISO639_CODE}
    assert ref_names == {"German"}, f"deu's {ISO639_REF_NAME} names: {sorted(ref_names)}"
    assert codes == deu_codes, (
        f"deu's {ISO639_CODE} names {sorted(codes)}; the row's Id, Part2b, Part2t, Part1 give "
        f"{sorted(deu_codes)}"
    )
