"""P2-S03 contract tests T01-T04 on the seeded world (30-phase-2.md P2-S03).

All run on `refdb_loaded` with every entity type seeded (`p2_s03_world.world_for`), as `std_app`.
They call `standard.match.tier1.retrieve` (API in `p2_s03_world`) and compare with the test's own
SQL over stdref. The plan's examples name a few entities; sets and shares always come from the
test's SQL and calculation, never from an assumption about the data.
"""

from __future__ import annotations

import random
import string
from typing import Any

import pytest
from p2_s03_world import (
    GEONAMES_MOSCOW,
    GEONAMES_PARIS_FR,
    LIMIT,
    MICROSOFT_LEI,
    SEED,
    World,
    countries_of,
    entity_of,
    ids_of,
    retrieve,
    world_for,
)
from support.containers import PgServer
from support.evidence import record_fact, save_json

SAMPLE = 500  # 30-phase-2.md T01
MIN_SHARE = 0.9  # T01: a sanity floor, not tuned
MIN_LENGTH = 5  # shorter names have no trigram left after one edit (a choice, see progress.md)

# The trusted, global, current names of active entities of the types with uses_vectors = %s, in
# a fixed pseudo-random order that depends on the seed (the test's own sampling, L6).
SAMPLE_SQL = (
    "SELECT n.entity_id, n.norm_name, n.entity_type FROM ref.entity_name n "
    "JOIN ref.entity e ON e.entity_id = n.entity_id "
    "JOIN ref.entity_type t ON t.code = n.entity_type "
    "WHERE t.uses_vectors = %s AND n.valid_to IS NULL AND n.trusted "
    "AND n.scope_binding_id IS NULL AND n.name_type <> 'code' AND e.status = 'active' "
    "AND length(n.norm_name) >= %s "
    "ORDER BY md5(n.name_id::text || %s::text) LIMIT %s"
)
ALPHABET = string.ascii_lowercase


@pytest.fixture(scope="module")
def world(refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory) -> World:
    return world_for(refdb_loaded, tmp_path_factory)


def one_edit(name: str, rng: random.Random) -> str:
    """One random character edit: a substitution, a deletion or an insertion."""
    pos = rng.randrange(len(name))
    op = rng.choice(["substitute", "delete", "insert"])
    letter = rng.choice([c for c in ALPHABET if c != name[pos]])
    if op == "substitute":
        return name[:pos] + letter + name[pos + 1 :]
    if op == "delete":
        return name[:pos] + name[pos + 1 :]
    return name[:pos] + letter + name[pos:]


# --------------------------------------------------------------------------- T01


def test_P2_S03_T01_a_one_character_edit_still_retrieves_the_original(world: World) -> None:
    rng = random.Random(SEED)
    print(f"P2-S03 T01 seed={SEED}")  # L6: a failure reruns with the same seed
    with world.ref() as ref, world.work() as work:
        sample: list[tuple[int, str, str, bool]] = []
        for vectors in (True, False):  # 250 names of vector types, 250 of the other types
            rows = ref.execute(SAMPLE_SQL, [vectors, MIN_LENGTH, str(SEED), SAMPLE // 2]).fetchall()
            sample += [(eid, name, etype, vectors) for eid, name, etype in rows]
        assert len(sample) == SAMPLE, (
            f"stdref has {len(sample)} usable trusted names for the sample, expected {SAMPLE}: "
            "load every active release (`std refdata load`) and seed (`std refdata seed`)"
        )
        found: dict[bool, int] = {True: 0, False: 0}
        missed: list[dict[str, Any]] = []
        for eid, name, etype, vectors in sample:
            query = one_edit(name, rng)
            assert query != name
            got = retrieve(ref, work, etype, query)
            assert len(got) <= LIMIT
            if eid in ids_of(got):
                found[vectors] += 1
            else:
                missed.append({"entity_id": eid, "type": etype, "name_length": len(name)})
        share = (found[True] + found[False]) / SAMPLE
        record_fact("p2s03_t01_recall", "share_at_50", share)
        save_json(
            "t01_recall",
            {
                "seed": SEED,
                "sample": SAMPLE,
                "found": found[True] + found[False],
                "share": share,
                "share_vector_types": found[True] / (SAMPLE // 2),
                "share_other_types": found[False] / (SAMPLE // 2),
                "missed_by_type": {
                    t: sum(1 for m in missed if m["type"] == t) for t in {m["type"] for m in missed}
                },
            },
        )
    assert share >= MIN_SHARE, (
        f"the original entity is among the {LIMIT} retrieved for {share:.3f} of {SAMPLE} names "
        f"with one character edit (seed {SEED}), below the sanity floor {MIN_SHARE}: stop and "
        "investigate, do not tune the threshold (see evidence t01_recall.json)"
    )


# --------------------------------------------------------------------------- T02


def test_P2_S03_T02_microsoft_corp_with_context_us_finds_the_lei_entity(world: World) -> None:
    with world.ref() as ref, world.work() as work:
        lei_entity = entity_of(ref, "gleif", MICROSOFT_LEI)
        got = retrieve(ref, work, "organization", "microsoft corp.", context={"country": "US"})
    assert lei_entity in ids_of(got), (
        f"the entity of LEI {MICROSOFT_LEI} ({lei_entity}) is not among the {len(got)} candidates "
        f"of 'microsoft corp.' with country US: {ids_of(got)[:10]}"
    )


# --------------------------------------------------------------------------- T03


def test_P2_S03_T03_a_known_country_blocks_other_countries(world: World) -> None:
    with world.ref() as ref, world.work() as work:
        paris_fr = entity_of(ref, "geonames", GEONAMES_PARIS_FR)
        free = retrieve(ref, work, "location", "paris")  # control: no context, no filter
        blocked = retrieve(ref, work, "location", "paris", context={"country": "FR"})
        free_countries = countries_of(ref, ids_of(free))
        blocked_countries = countries_of(ref, ids_of(blocked))
    outside = [e for e, c in free_countries.items() if "FR" not in c]
    assert outside, (
        "control: 'paris' without context has no candidate outside FR, so blocking is not shown"
    )
    assert blocked, "no candidate for 'paris' with country FR"
    wrong = {e: c for e, c in blocked_countries.items() if "FR" not in c}
    assert not wrong, f"candidates whose country attribute is not FR: {wrong}"
    assert paris_fr in ids_of(blocked), f"Paris, France ({paris_fr}) is not among the candidates"


# --------------------------------------------------------------------------- T04


def test_P2_S03_T04_cyrillic_moskva_finds_the_geonames_moscow(world: World) -> None:
    with world.ref() as ref, world.work() as work:
        moscow = entity_of(ref, "geonames", GEONAMES_MOSCOW)
        got = retrieve(ref, work, "location", "москва")
    assert moscow in ids_of(got), (
        f"the GeoNames feature {GEONAMES_MOSCOW} ({moscow}) is not among the {len(got)} candidates "
        f"of 'москва' (alternate names or the transliteration key 'moskva'): {ids_of(got)[:10]}"
    )
