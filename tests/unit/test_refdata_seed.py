"""Unit tests of the pure parts of `refdata/seed.py` and `refdata/crosswalk.py` (P0-S13)."""

from __future__ import annotations

from standard.refdata import crosswalk, seed
from standard.refdata.loaders.vocab import KINDS as VOCAB_KINDS


def test_to_ranges_joins_runs_and_sorts() -> None:
    assert seed.to_ranges([5, 3, 4, 9, 1, 2]) == [[1, 5], [9, 9]]
    assert seed.to_ranges([]) == []
    assert seed.to_ranges([7]) == [[7, 7]]


def test_trust_of_reads_the_plan_table() -> None:
    assert seed.trust_of("esco_hidden") == ("alias", False)
    assert seed.trust_of("gleif_legal") == ("legal", True)
    assert seed.trust_of("gleif_translit_AUTO_ASCII_TRANSLITERATED_LEGAL_NAME") == ("legal", True)
    assert seed.trust_of("geonames_historic") == ("former", False)
    assert seed.trust_of("made_up") is None
    assert seed.trust_of("gleif_translit") is None


def test_every_trust_name_type_fits_the_entity_name_check() -> None:
    allowed = {"legal", "common", "short", "full", "former", "alias", "abbreviation", "code"}
    assert {name_type for name_type, _ in seed.TRUST.values()} <= allowed


def test_seed_table_covers_the_vocabulary_kinds_and_orders_its_chains() -> None:
    # #291 owner 2026-12-03 Q3: employment_type third axis — VOCAB_KINDS is a CLOSED set of
    # exactly these three kinds (no fourth without an owner decision), and `seed.SEED` carries a
    # row (entity type) for each of them.
    assert set(VOCAB_KINDS) == {"seniority", "job_function", "employment_type"}
    assert set(VOCAB_KINDS) <= set(seed.SEED)
    for start, (types, codes) in seed.CHAINS.items():
        assert types[0] == start and types[-1] in seed.SEED and len(types) == len(codes) + 1
        assert seed.SEED[types[-1]][0] == seed.SEED[start][0]  # a chain stays inside one type


def test_chain_attach_follows_one_to_one_hops_only() -> None:
    first = {("n1", "i1"), ("n2", "i2"), ("n2", "i3")}
    second = {("i1", "s1"), ("i2", "s2"), ("i3", "s2")}
    assert crosswalk.one_to_one(first) == {("n1", "i1")}
    assert crosswalk.chain_attach([first, second]) == {"n1": "s1"}
    assert crosswalk.chain_attach([[("a", "b")], []]) == {}


def test_slices_cover_the_rows_exactly_once() -> None:
    # 7 rows in slices of 3, counted from 1: 1-3, 4-6, 7-7
    assert seed.slices(7, 3, first=1) == [(1, 3), (4, 6), (7, 7)]
    assert seed.slices(6, 3) == [(0, 2), (3, 5)]
    assert seed.slices(0, 3) == []
    assert seed.slices(2, 250_000, first=1) == [(1, 2)]
