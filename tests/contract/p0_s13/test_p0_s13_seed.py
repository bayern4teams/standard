"""P0-S13 contract tests T04-T10 (10-phase-0.md P0-S13: seeding, trust, ID allocation).

All run on the module's **world** (`p0_s13_refdata.world_context`): real small releases and
generated releases loaded by `std refdata load`, then seeded once by `std refdata seed`. T09 also
builds a second, small stdref whose ISIC correspondence table has a generated n:m hop. T02 and T03
(full data) are in `test_p0_s13_full.py`, T01 in `test_p0_s13_crosswalk.py`.

Expected values come from the plan's tables, copied into `p0_s13_refdata` (the trust table, the seed
table, the chains), and from the test's own reading of the loaded rows (L2). Where the plan is
silent the test says so and asserts nothing beyond the plan (the payload key `id_ranges` of the
`entity.seed` event is this suite's reading of "a range list": inclusive `[first, last]` pairs).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import fresh_stdref, load_first
from contract.p0_s08.p0_s08_refdata import link_release, spec_norm
from p0_s13_refdata import (
    CHAINS,
    CONCEPTS_SQL,
    MAPS_SQL,
    REAL_RELEASES,
    SEED_TYPES,
    World,
    assert_seeded,
    break_one_hop,
    concept_id,
    expand_ranges,
    expected_attach,
    oriented_crosswalks,
    query,
    seed_events,
    seed_ok,
    table_counts,
    trust_of,
    world_context,
)
from support import gen
from support.containers import PgServer, WorkDb, release_dir


@pytest.fixture(scope="module")
def world(refdb: PgServer, tmp_path_factory: pytest.TempPathFactory) -> Any:
    with world_context(refdb, tmp_path_factory.mktemp("s13-world")) as w:
        yield w


def _maps_by_concept(w: World) -> dict[int, list[tuple[Any, ...]]]:
    by: dict[int, list[tuple[Any, ...]]] = {}
    for cid, *rest in query(w.ref_url, MAPS_SQL):
        by.setdefault(cid, []).append(tuple(rest))
    return by


# --------------------------------------------------------------------------- T04


def test_P0_S13_T04_every_seed_concept_has_exactly_one_current_exact_map_row(world: World) -> None:
    assert_seeded(world)
    concepts = {r[0]: r[1:] for r in query(world.ref_url, CONCEPTS_SQL)}
    maps = _maps_by_concept(world)
    seen_types = {ctype for _, ctype, _, _ in concepts.values()}
    assert len(seen_types & set(SEED_TYPES)) >= 15, (
        f"the world holds only these seed types: {sorted(seen_types & set(SEED_TYPES))}"
    )

    for cid, (ext, ctype, authority, content) in concepts.items():
        rows = maps.get(cid, [])
        if ctype not in SEED_TYPES:
            # wikidata_item (#125: not attached in v1), cip2010_code (chain only), isced_level (no
            # entity type in v1): no entity, so no map row.
            assert not rows, f"{authority} {ext} ({ctype}) has an entity, the seed table has no row"
            continue
        assert len(rows) == 1, (
            f"{authority} {ext} ({ctype}) has {len(rows)} current exact map rows, want exactly 1"
        )
        entity_type, subtype = SEED_TYPES[ctype]
        _, via, got_type, got_subtype, seed_cid = rows[0]
        assert got_type == entity_type, (
            f"{authority} {ext}: entity type {got_type}, want {entity_type}"
        )
        if via != "seed":  # attached to the entity of another concept (1:1 chain)
            assert seed_cid != cid, f"{authority} {ext} is attached to an entity it seeded itself"
            continue
        assert seed_cid == cid, f"{authority} {ext}: entity.seed_concept_id {seed_cid} != {cid}"
        if subtype is not None:
            assert got_subtype == subtype, (
                f"{authority} {ext}: subtype {got_subtype}, want {subtype}"
            )
        if ctype == "geonames_feature":
            want = content["attributes"].get("feature_code")
            assert got_subtype == want, f"{ext}: subtype {got_subtype}, feature code {want}"

    # The unique index (0001_core.sql entity_external_map_current): a second current exact row for
    # a concept is refused by the database.
    cid = next(iter(maps))
    entity_id = maps[cid][0][0]
    with (
        psycopg.connect(world.ref_url, autocommit=True) as conn,
        pytest.raises(psycopg.errors.UniqueViolation),
    ):
        conn.execute(
            "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, "
            "event_id) VALUES (%s, %s, 'exact', 'test', 1)",
            [entity_id, cid],
        )


# --------------------------------------------------------------------------- T05


def test_P0_S13_T05_entity_name_kinds_are_in_the_trust_table_with_its_flags(world: World) -> None:
    assert_seeded(world)
    rows = query(
        world.ref_url,
        "SELECT DISTINCT source_kind, name_type, trusted FROM ref.entity_name ORDER BY 1, 2, 3",
    )
    assert rows, "ref.entity_name is empty after the seed"
    for kind, name_type, trusted in rows:
        want = trust_of(kind)
        assert want is not None, f"source_kind {kind!r} is not in the trust table (#115, #125)"
        assert (name_type, trusted) == want, (
            f"{kind}: name_type/trusted {(name_type, trusted)}, the table says {want}"
        )
    kinds = {r[0] for r in rows}
    assert len(kinds) >= 15, f"the world covers only these name kinds: {sorted(kinds)}"
    assert {t for _, _, t in rows} == {True, False}, "the world has no trusted/untrusted pair"

    # The names are the concept's names: every (concept, normalized text, lang, kind) of a seeded
    # concept appears in entity_name with the entity of its current exact map row, nothing more
    # (the generated releases contain no wikidata concept that an entity could take names from).
    maps = {cid: rows_[0][0] for cid, rows_ in _maps_by_concept(world).items()}
    want_names: set[tuple[int, str, str | None, str]] = set()
    for cid, _ext, _ctype, _authority, content in query(world.ref_url, CONCEPTS_SQL):
        if cid in maps:
            for n in content["names"]:
                want_names.add((cid, spec_norm(n["text"]), n.get("lang") or None, n["kind"]))
    got = query(
        world.ref_url,
        "SELECT source_concept_id, norm_name, lang, source_kind, entity_id, name, entity_type "
        "FROM ref.entity_name",
    )
    assert {(r[0], r[1], r[2], r[3]) for r in got} == want_names
    for cid, norm_name, _lang, _kind, entity_id, name, _entity_type in got:
        assert entity_id == maps[cid], f"concept {cid}: name on entity {entity_id}, map {maps[cid]}"
        assert norm_name == spec_norm(name), f"norm_name {norm_name!r} != norm({name!r})"
    (mismatched,) = query(
        world.ref_url,
        "SELECT count(*) FROM ref.entity_name n JOIN ref.entity e USING (entity_id) "
        "WHERE n.entity_type <> e.entity_type",
    )[0]
    assert mismatched == 0, (
        f"{mismatched} entity_name rows with another entity_type than their entity"
    )


# --------------------------------------------------------------------------- T06


def test_P0_S13_T06_countries_are_country_entities_with_iso_attributes(world: World) -> None:
    assert_seeded(world)
    concepts = query(
        world.ref_url,
        "SELECT c.concept_id, c.external_id, v.content->'attributes' "
        "FROM ref.external_concept c JOIN ref.external_concept_version v USING (concept_id) "
        "WHERE c.concept_type = 'geonames_country'",
    )
    assert concepts, "the generated GeoNames release has no geonames_country concept"
    maps = _maps_by_concept(world)
    for cid, ext, attributes in concepts:
        ((entity_id, via, entity_type, _, _),) = maps[cid]
        assert (via, entity_type) == ("seed", "country"), f"{ext}: via {via}, type {entity_type}"
        got = dict(
            query(
                world.ref_url,
                "SELECT key, value FROM ref.entity_attribute WHERE entity_id = %s "
                "AND key IN ('iso_alpha2', 'iso_alpha3') AND valid_to IS NULL",
                [entity_id],
            )
        )
        want = {k: attributes[k] for k in ("iso_alpha2", "iso_alpha3")}
        assert got == want, f"country {ext}: attributes {got}, want {want} (from the concept)"
    ids = [c[0] for c in concepts]
    (as_location,) = query(
        world.ref_url,
        "SELECT count(*) FROM ref.entity WHERE entity_type = 'location' "
        "AND seed_concept_id = ANY(%s)",
        [ids],
    )[0]
    assert as_location == 0, f"{as_location} geonames_country concepts are also location entities"
    # All other GeoNames features are locations.
    others = query(
        world.ref_url,
        "SELECT DISTINCT e.entity_type FROM ref.external_concept c "
        "JOIN ref.entity e ON e.seed_concept_id = c.concept_id "
        "WHERE c.concept_type = 'geonames_feature'",
    )
    assert others == [("location",)], f"geonames_feature entity types: {others}"


# --------------------------------------------------------------------------- T07


def test_P0_S13_T07_a_second_seed_changes_nothing(world: World) -> None:
    assert_seeded(world)
    before = table_counts(world.ref_url)
    assert before == world.counts_after_first, "the tables changed between the seed and this test"
    assert before["entity"] > 0 and before["entity_name"] > 0 and before["entity_relation"] > 0
    events_before = seed_events(world.work)
    seed_ok(world.env)
    after = table_counts(world.ref_url)
    assert after == before, (
        f"a second `std refdata seed` changed the row counts: {before} -> {after}"
    )
    new = seed_events(world.work)[len(events_before) :]
    for event_id, release_id, payload in new:
        counts = payload.get("counts")
        assert isinstance(counts, dict) and counts, (
            f"entity.seed event {event_id} (release {release_id}) of a no-op run has no counts"
        )
        assert all(v == 0 for v in counts.values()), (
            f"the no-op run recorded entity.seed event {event_id} with counts {counts}"
        )


# --------------------------------------------------------------------------- T08


def test_P0_S13_T08_wikidata_names_are_not_on_entities(world: World) -> None:
    assert_seeded(world)
    (loaded,) = query(
        world.ref_url,
        "SELECT count(*) FROM ref.external_concept WHERE concept_type = 'wikidata_item'",
    )[0]
    assert loaded > 0, "the world has no wikidata_item concept, so the check below proves nothing"
    (names,) = query(
        world.ref_url,
        "SELECT count(*) FROM ref.entity_name WHERE source_kind LIKE 'wikidata%'",
    )[0]
    assert names == 0, f"{names} entity_name rows have a wikidata source_kind (#125: untrusted)"


# --------------------------------------------------------------------------- T09


def test_P0_S13_T09_attached_industry_concepts_record_their_chain_in_via(world: World) -> None:
    assert_seeded(world)
    types = dict(
        query(
            world.ref_url,
            "SELECT concept_id, concept_type FROM ref.external_concept "
            "WHERE concept_type = ANY(%s)",
            [list(CHAINS)],
        )
    )
    want: dict[int, tuple[int, str]] = {}
    for start in CHAINS:
        want.update(expected_attach(start, types, oriented_crosswalks(world.ref_url, start)))
    got = {
        cid: (seed_cid, via)
        for cid, (_, via, _, _, seed_cid) in ((c, r[0]) for c, r in _maps_by_concept(world).items())
        if cid in types and via != "seed"
    }
    assert want, "no industry concept of the real ISIC and NAICS releases has a 1:1 chain"
    assert got == want, (
        f"attached industry concepts differ from the test's own walk of the crosswalk rows: "
        f"{len(got)} attached, {len(want)} expected; "
        f"only attached {sorted(set(got) - set(want))[:5]}, only expected "
        f"{sorted(set(want) - set(got))[:5]}"
    )


def test_P0_S13_T09_an_nm_hop_in_a_generated_crosswalk_prevents_attachment(
    world: World, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    assert_seeded(world)
    r = gen.rng("P0-S13-T09")
    data_dir = tmp_path / "data"
    code4, code5 = break_one_hop(tmp_path / "work", data_dir, r)
    link_release(release_dir("isic4", REAL_RELEASES["isic4"]), data_dir, "isic4", "4")

    # Unbroken (the world): the Rev.4 class is 1:1 with its Rev.5 class and attaches to it.
    base4, base5 = (
        concept_id(world.ref_url, "isic4", code4),
        concept_id(world.ref_url, "isic5", code5),
    )
    base_maps = _maps_by_concept(world)
    base_entity = base_maps[base5][0][0]
    assert len(base_maps[base4]) == 1, f"isic4 {code4}: {base_maps[base4]}"
    attached = base_maps[base4][0]
    assert (attached[0], attached[1], attached[4]) == (
        base_entity,
        "crosswalk:isic4_isic5",
        base5,
    ), (
        f"isic4 {code4} in the unbroken world: {attached}, want attached to the entity of isic5 "
        f"{code5} ({base_entity}) via crosswalk:isic4_isic5"
    )

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, "isic4", "4")
        load_first(env, ref_url, "isic5", "5-broken")
        seed_ok(env)
        c4, c5 = concept_id(ref_url, "isic4", code4), concept_id(ref_url, "isic5", code5)
        rows = query(ref_url, MAPS_SQL)
        by = {cid: (eid, via, seed_cid) for cid, eid, via, _, _, seed_cid in rows}
        assert by[c4][1:] == ("seed", c4), (
            f"isic4 {code4} has an n:m hop in isic4_isic5 and must have its own entity: {by[c4]}"
        )
        assert by[c4][0] != by[c5][0], f"isic4 {code4} and isic5 {code5} share an entity"
        # Its pairs become crosswalk relations, one row per direction (Attach algorithm step 5).
        for subject, obj in ((by[c4][0], by[c5][0]), (by[c5][0], by[c4][0])):
            (n,) = query(
                ref_url,
                "SELECT count(*) FROM ref.entity_relation WHERE relation_type = 'crosswalk' "
                "AND match_type IS NULL AND source_code = 'isic4_isic5' AND subject_id = %s "
                "AND object_id = %s AND valid_to IS NULL",
                [subject, obj],
            )[0]
            assert n == 1, f"{n} crosswalk relations {subject} -> {obj}, want 1"


# --------------------------------------------------------------------------- T10


def test_P0_S13_T10_entity_ids_follow_the_ids_recorded_in_the_events(world: World) -> None:
    assert_seeded(world)
    events = seed_events(world.work)
    assert events, "no entity.seed event was recorded"
    assert len({release for _, release, _ in events}) == len(events), (
        "more than one entity.seed event for one release in a single run (one per authority and "
        "release)"
    )
    previous_max = 0
    allocated = 0
    for event_id, release_id, payload in events:
        ids = expand_ranges(payload["id_ranges"])
        assert len(ids) == len(set(ids)), f"event {event_id}: an ID is listed twice"
        created = {
            r[0]
            for r in query(
                world.ref_url,
                "SELECT entity_id FROM ref.entity WHERE created_event_id = %s",
                [event_id],
            )
        }
        assert created == set(ids), (
            f"event {event_id} (release {release_id}) lists {len(ids)} IDs; the entities it "
            "created "
            f"are {len(created)}; only listed {sorted(set(ids) - created)[:5]}, only created "
            f"{sorted(created - set(ids))[:5]}"
        )
        if ids:
            assert min(ids) > previous_max, (
                f"event {event_id} allocates {min(ids)}, not above {previous_max} of earlier "
                "events "
                "(D33: IDs are never reused)"
            )
            previous_max = max(ids)
        allocated += len(ids)
    ((total, biggest),) = query(world.ref_url, "SELECT count(*), max(entity_id) FROM ref.entity")
    assert total == allocated, f"{total} entities, {allocated} IDs in the events"
    ((last, called),) = query(world.ref_url, "SELECT last_value, is_called FROM ref.entity_id_seq")
    assert called and last >= biggest, (
        f"ref.entity_id_seq at {last}, the biggest entity_id {biggest}"
    )
