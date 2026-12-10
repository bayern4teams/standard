"""Unit tests of `standard.refdata.seed` for the P0-S07 gate widening (#297/#299, 2026-12-08).

The owner widened `tests/contract/p0_s07/MUTATE.txt` to gate `refdata/seed.py` (core, 02 §2,
threshold 0.90) and `loaders/skos.py`. The wt2 gate run (evidence/P0-S07/mutation.json) killed
276 + 4 timeout of seed.py's 402 mutants; the survivors sit in `_run`, `_seed_release`,
`_attachments`, `_write_names`, `_allocate`, `_register`, `_seed_types` and
`_backfill_translit_batch` — paths no *selected* test drove against a database. This file is
the survivor cycle for that class (03 §6): in-process tests over a real stdref/stdwork
(`stage_db.fresh_stdref`, the same setup as the staging unit tests and the step's contract
tests), tiny real-format releases from `release_files.py`, the real CLI through
`support.cli.run_std` (in-process under mutmut, #143), the payload-only handler surface driven
through `standard.events.record`, and state read back with real SQL. No mocks (03 §4, #100).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import psycopg
from release_files import cip_files, isic4_files, isic5_files, write_release
from stage_db import fresh_stdref, load, out, query
from support.cli import run_std
from support.containers import PgServer, WorkDb

from standard import events
from standard.norm import norm_value, translit_key
from standard.refdata import seed

# --------------------------------------------------------------------------- helpers


def app_url_of(refdb: PgServer, admin_url: str) -> str:
    """The std_app URL of the same stdref database (what STD_REF_URL points at)."""
    return refdb.app_url(urlparse(admin_url).path.lstrip("/"))


def active_release_id(url: str, authority: str) -> int:
    rows = query(
        url,
        "SELECT r.release_id FROM ref.authority_release r "
        "JOIN ref.authority a USING (authority_id) "
        "WHERE a.code = %s AND r.status = 'active'",
        [authority],
    )
    assert len(rows) == 1, f"{authority} has {len(rows)} active releases"
    return int(rows[0][0])


def external_ids(url: str, *external_ids: str) -> dict[str, int]:
    rows = query(
        url,
        "SELECT external_id, concept_id FROM ref.external_concept WHERE external_id = ANY(%s)",
        [list(external_ids)],
    )
    return {r[0]: int(r[1]) for r in rows}


def exec_sql(url: str, text: str, params: list[Any] | None = None) -> None:
    """Run one statement for effect (the `query` helper insists on rows)."""
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(text, params)


def put_names(url: str, concept_id: int, names: list[dict[str, Any]]) -> None:
    """Append entries to the staged `names` of one concept (the loader wrote the rest)."""
    exec_sql(
        url,
        "UPDATE ref.external_concept_version "
        "SET content = jsonb_set(content, '{names}', (content->'names') || %s::jsonb) "
        "WHERE concept_id = %s",
        [json.dumps(names), concept_id],
    )


def insert_concept(
    url: str, authority: str, external_id: str, concept_type: str, release_id: int, kind: str
) -> int:
    """A staged-looking concept of `authority` with one `kind` name in `release_id` (real SQL)."""
    ((cid,),) = query(
        url,
        "INSERT INTO ref.external_concept (authority_id, external_id, concept_type, status) "
        "SELECT authority_id, %s, %s, 'active' FROM ref.authority WHERE code = %s "
        "RETURNING concept_id",
        [external_id, concept_type, authority],
    )
    exec_sql(
        url,
        "INSERT INTO ref.external_concept_version (concept_id, release_id, content, content_hash) "
        "VALUES (%s, %s, %s::jsonb, %s)",
        [
            cid,
            release_id,
            json.dumps(
                {
                    "names": [{"kind": kind, "text": f"name {external_id}", "lang": "en"}],
                    "attributes": {},
                    "parents": [],
                }
            ),
            "unit-test",
        ],
    )
    return int(cid)


def insert_release(url: str, authority: str, version: str) -> int:
    """An active `ref.authority_release` row for a concept set staged directly in SQL."""
    ((rid,),) = query(
        url,
        "INSERT INTO ref.authority_release "
        "(authority_id, version, retrieved_at, local_path, sha256, status) "
        "SELECT authority_id, %s, now(), '/unit-test', 'sha', 'active' "
        "FROM ref.authority WHERE code = %s RETURNING release_id",
        [version, authority],
    )
    return int(rid)


def insert_crosswalk(
    url: str, source_code: str, from_concept: int, to_concept: int, release_id: int
) -> None:
    exec_sql(
        url,
        "INSERT INTO ref.concept_crosswalk "
        "(source_code, from_concept, to_concept, match_type, source_release_id) "
        "VALUES (%s, %s, %s, 'exact', %s)",
        [source_code, from_concept, to_concept, release_id],
    )


def maps_of(url: str, concept_ids: list[int]) -> list[tuple[int, int, str, str]]:
    """(concept_id, entity_id, match_type, via) of the live entity maps of these concepts."""
    return [
        (int(c), int(e), m, v)
        for c, e, m, v in query(
            url,
            "SELECT concept_id, entity_id, match_type, via FROM ref.entity_external_map "
            "WHERE concept_id = ANY(%s::bigint[]) AND valid_to IS NULL",
            [concept_ids],
        )
    ]


# --------------------------------------------------------------------------- std refdata seed


def test_seed_command_builds_entities_names_and_the_event_for_a_cip_release(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`std refdata seed` on a loaded cip2020: the run line, the event payload, the entities,
    the names (trust table, D22 dedup, empty lang -> NULL, norm and translit keys) and the
    idempotent second run. Each fact pins a mutant class of `_run`/`_seed_release`/`_write_names`
    that the wt2 survivors sat on."""
    data = tmp_path / "data"
    write_release(
        data,
        "cip2020",
        "2020",
        cip_files(
            [
                ["01", "01", "New", "Agri A", "d1"],
                ["01", "01.01", "New", "Agri B", "d2"],
                ["01", "01.02", "New", "Agri C", "d3"],
            ]
        ),
    )
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "cip2020", "2020").returncode == 0
        rid = active_release_id(ref_url, "cip2020")
        ids = external_ids(ref_url, "01", "01.01", "01.02")
        # write_names rules on staged content (D22 dedup NOT at the end of the list for 0101 —
        # a name after a duplicate is still written; lang is stored verbatim, "" -> NULL).
        put_names(
            ref_url,
            ids["01"],
            [
                {"kind": "cip_title", "text": "Agri A", "lang": "en"},
                {"kind": "cip_title", "text": "Agri A2", "lang": "en"},
            ],
        )
        put_names(ref_url, ids["01.01"], [{"kind": "cip_title", "text": "Agri B two", "lang": ""}])
        put_names(
            ref_url, ids["01.02"], [{"kind": "cip_title", "text": "Agri C alt", "lang": "en"}]
        )
        first = run_std(["refdata", "seed"], env)
        second = run_std(["refdata", "seed"], env)
        assert first.returncode == 0, out(first)
        assert first.stdout == "std refdata seed:\ncip2020: 3 entities, 0 attached\n"
        assert second.returncode == 0, out(second)
        assert second.stdout == "std refdata seed:\nnothing to seed\n"
        entities = query(
            ref_url, "SELECT entity_type, subtype, status, count(*) FROM ref.entity GROUP BY 1,2,3"
        )
        assert entities == [("field_of_study", "cip", "active", 3)]
        events_rows = query(
            work_db.admin_url(),
            "SELECT event_id, subject_kind, subject_id, payload FROM work.decision_event "
            "WHERE action = 'entity.seed'",
        )
        assert len(events_rows) == 1
        event_id, subject_kind, subject_id, payload = events_rows[0]
        assert (subject_kind, subject_id) == ("release", str(rid))  # the event's subject line
        assert payload["authority"] == "cip2020"
        assert payload["release_id"] == rid
        assert payload["concept_types"] == list(seed.SEED)
        assert payload["counts"] == {"entities": 3, "attached": 0}
        ent_ids = [int(r[0]) for r in query(ref_url, "SELECT entity_id FROM ref.entity ORDER BY 1")]
        assert payload["id_ranges"] == [[ent_ids[0], ent_ids[-1]]]
        assert payload["id_ranges"][0][1] - payload["id_ranges"][0][0] == 2
        assert maps_of(ref_url, list(ids.values())) == sorted(
            [(c, ent_ids[i], "exact", "seed") for i, c in enumerate(sorted(ids.values()))]
        )
        names = query(
            ref_url,
            "SELECT c.external_id, n.name, n.norm_name, n.lang, n.name_type, n.source_kind, "
            "n.trusted, n.translit_name, n.event_id FROM ref.entity_name n "
            "JOIN ref.external_concept c ON c.concept_id = n.source_concept_id "
            "ORDER BY c.external_id, n.source_kind, n.name",
        )
        title_0101 = [r for r in names if r[0] == "01" and r[5] == "cip_title"]
        assert [r[1] for r in title_0101] == ["Agri A", "Agri A2"]  # D22: the duplicate was
        # skipped and the name AFTER it (Agri A2) was still written (dedup must not break)
        by_key = {(r[0], r[5]): r for r in names}
        assert by_key[("01.01", "cip_title")][3] is None  # lang "" -> NULL
        assert by_key[("01.01", "cip_title")][1] == "Agri B two"
        assert by_key[("01", "cip_title")][3] == "en"  # a real lang survives (never NULLed)
        langs = {r[1]: r[3] for r in names if r[0] == "01.02"}
        assert langs["Agri C alt"] == "en"  # per-row lang, not the first row's
        assert by_key[("01", "cip_title")][4] == "common" and by_key[("01", "cip_title")][6]
        assert by_key[("01", "cip_code")][4] == "code" and by_key[("01", "cip_code")][6]
        for ext, name, norm, _lang, _t, kind, _tr, translit, _e in names:
            assert norm == norm_value(name)
            assert translit == translit_key(name)
            assert ext in ("01", "01.01", "01.02")
            assert kind in ("cip_title", "cip_code")
        assert all(int(r[8]) == int(event_id) for r in names)


def test_seed_type_flag_selects_the_seed_rows_by_entity_type(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`--type` filters `seed_types` on the seed table's *entity type* (row[0]), not the
    subtype: `occupation` seeds nothing here, `field_of_study` seeds exactly the cip codes."""
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri A", "d"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "cip2020", "2020").returncode == 0
        none_run = run_std(["refdata", "seed", "--type", "occupation"], env)
        field_run = run_std(["refdata", "seed", "--type", "field_of_study"], env)
        assert none_run.returncode == 0, out(none_run)
        assert none_run.stdout == "std refdata seed:\nnothing to seed\n"
        assert field_run.returncode == 0, out(field_run)
        assert field_run.stdout == "std refdata seed:\ncip2020: 1 entities, 0 attached\n"
        assert query(ref_url, "SELECT count(*) FROM ref.entity") == [(1,)]


def test_seed_release_handler_seeds_only_the_payload_concept_ids(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The `entity.seed` handler's P3-S04 surface (`concept_ids`), the counts it must not be
    wrong about, and its coded error message when the payload lists a wrong ID count."""
    data = tmp_path / "data"
    write_release(
        data,
        "cip2020",
        "2020",
        cip_files(
            [
                ["01", "01", "New", "Agri A", "d1"],
                ["01", "01.01", "New", "Agri B", "d2"],
                ["01", "01.02", "New", "Agri C", "d3"],
            ]
        ),
    )
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "cip2020", "2020").returncode == 0
        rid = active_release_id(ref_url, "cip2020")
        ids = external_ids(ref_url, "01", "01.01", "01.02")
        with (
            psycopg.connect(app_url_of(refdb, ref_url)) as ref,
            psycopg.connect(work_db.app_url()) as work,
        ):
            assert seed.attachments(ref, rid, seed.seed_types(None)) == {}
            ranges = seed.allocate(ref, 2)
            ref.commit()
            events.record(
                work,
                seed.ACTOR,
                "entity.seed",
                "release",
                str(rid),
                payload={
                    "authority": "cip2020",
                    "release_id": rid,
                    "concept_types": list(seed.SEED),
                    "id_ranges": ranges,
                    "counts": {"entities": 2, "attached": 0},
                    "concept_ids": [ids["01"], ids["01.02"]],  # 0102 waits
                },
            )
            work.commit()
        applied = run_std(["events", "apply"], env)
        assert applied.returncode == 0, out(applied)
        assert "1 applied" in applied.stdout
        assert sorted(m[0] for m in maps_of(ref_url, list(ids.values()))) == [
            ids["01"],
            ids["01.02"],
        ]
        assert query(ref_url, "SELECT count(*) FROM ref.entity") == [(2,)]
        # a payload listing 2 IDs for the 1 candidate left fails with the coded message
        with (
            psycopg.connect(app_url_of(refdb, ref_url)) as ref,
            psycopg.connect(work_db.app_url()) as work,
        ):
            bad_ranges = seed.allocate(ref, 2)
            ref.commit()
            events.record(
                work,
                seed.ACTOR,
                "entity.seed",
                "release",
                str(rid),
                payload={
                    "authority": "cip2020",
                    "release_id": rid,
                    "concept_types": list(seed.SEED),
                    "id_ranges": bad_ranges,
                    "counts": {"entities": 2, "attached": 0},
                    "concept_ids": [ids["01.01"]],
                },
            )
            work.commit()
        failed = run_std(["events", "apply"], env)
        assert failed.returncode == 1
        fix = "have no entity. Fix: run `std refdata seed` again; do not edit events"
        assert "lists 2 entity IDs, but 1 concepts of release" in out(failed)
        assert fix in out(failed)
        assert query(ref_url, "SELECT count(*) FROM ref.entity") == [(2,)]  # rolled back


# --------------------------------------------------------------------------- attach chains


def test_seed_attaches_chain_concepts_through_crosswalks_end_to_end(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The attach path on real data: isic4 concepts attach to the isic5 entities through the
    correspondence table (`crosswalk:isic4_isic5`), a hand-staged NACE 2.1 concept reaches isic5
    over the two-hop chain (`chain:nace2_isic4+isic4_isic5`), a concept crosswalked against the
    chain direction still attaches (the file runs against the chain), and an `entity.seed`
    event with `concept_ids` seeds exactly that subset (and links the crosswalk partner)."""
    data = tmp_path / "data"
    write_release(
        data,
        "isic5",
        "2025",
        isic5_files(
            [
                ("A", "Agriculture"),
                ("01", "Crop"),
                ("011", "Growing"),
                ("0111", "Cereals"),
                ("0112", "Rice"),
                ("0113", "Sorghum"),
            ],
            [("2111", "0111"), ("2112", "0112")],
        ),
    )
    write_release(
        data,
        "isic4",
        "2014",
        isic4_files([("B", "B"), ("21", "x"), ("211", "y"), ("2111", "t1"), ("2112", "t2")]),
    )
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "isic5", "2025").returncode == 0, "load isic5"
        assert load(env, "isic4", "2014").returncode == 0, "load isic4"
        rid5 = active_release_id(ref_url, "isic5")
        rid4 = active_release_id(ref_url, "isic4")
        five = external_ids(ref_url, "0111", "0112", "0113")
        four = external_ids(ref_url, "2111", "2112")
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, out(seeded)
        assert seeded.stdout == (
            "std refdata seed:\nisic5: 6 entities, 0 attached\nisic4: 3 entities, 2 attached\n"
        )
        own = {c: e for c, e, m, v in maps_of(ref_url, list(five.values())) if v == "seed"}
        assert maps_of(ref_url, list(four.values())) == [
            (four["2111"], own[five["0111"]], "exact", "crosswalk:isic4_isic5"),
            (four["2112"], own[five["0112"]], "exact", "crosswalk:isic4_isic5"),
        ]
        # hand-staged concepts: X3 (isic4) crosswalked against the chain direction,
        # N1 (nace2) reaching isic5 over nace2_isic4 -> isic4_isic5, and X4 (naics2022)
        # with a crosswalk row only for the entity_relation links.
        x3 = insert_concept(ref_url, "isic4", "X3", "isic4_code", rid4, "isic_title")
        insert_crosswalk(ref_url, "isic4_isic5", five["0113"], x3, rid5)
        ridn = insert_release(ref_url, "nace2", "unit-2026")
        n1 = insert_concept(ref_url, "nace2", "N1", "nace2_code", ridn, "nace_title")
        insert_crosswalk(ref_url, "nace2_isic4", n1, four["2111"], ridn)
        with psycopg.connect(app_url_of(refdb, ref_url)) as ref:
            m4 = seed.attachments(ref, rid4, seed.seed_types(None))
            mn = seed.attachments(ref, ridn, seed.seed_types(None))
            m_wrong_type = seed.attachments(ref, rid4, ["naics2022_code"])
            m_one_type = seed.attachments(ref, rid4, ["isic4_code"])
        assert m4 == {x3: (five["0113"], "crosswalk:isic4_isic5")}
        assert mn == {n1: (five["0111"], "chain:nace2_isic4+isic4_isic5")}
        assert m_wrong_type == {}
        assert m_one_type == {x3: (five["0113"], "crosswalk:isic4_isic5")}
        # an event with concept_ids = [X4] seeds only X4 (a naics2022 concept whose attach
        # partner N1 is *not* in the subset: it must stay unseeded by this event)
        with psycopg.connect(app_url_of(refdb, ref_url)) as ref:
            x4 = insert_concept(ref_url, "naics2022", "X4", "naics2022_code", ridn, "naics_code")
        insert_crosswalk(ref_url, "isic4_isic5", x4, five["0113"], ridn)
        with (
            psycopg.connect(app_url_of(refdb, ref_url)) as ref,
            psycopg.connect(work_db.app_url()) as work,
        ):
            attach = {
                c: a
                for c, a in seed.attachments(ref, ridn, seed.seed_types(None)).items()
                if c == x4
            }
            covered = len(
                query(
                    app_url_of(refdb, ref_url),
                    "SELECT c.concept_id FROM ref.external_concept c "
                    "JOIN ref.external_concept_version v ON v.concept_id = c.concept_id "
                    "AND v.release_id = %s WHERE c.concept_type = ANY(%s) "
                    "AND c.concept_id = ANY(%s::bigint[]) "
                    "AND NOT EXISTS (SELECT 1 FROM ref.entity_external_map m "
                    "WHERE m.concept_id = c.concept_id AND m.valid_to IS NULL "
                    "AND m.match_type = 'exact')",
                    [ridn, list(seed.seed_types(None)), [x4]],
                )
            )
            ranges = seed.allocate(ref, covered - len(attach))
            ref.commit()
            events.record(
                work,
                seed.ACTOR,
                "entity.seed",
                "release",
                str(ridn),
                payload={
                    "authority": "nace2",
                    "release_id": ridn,
                    "concept_types": list(seed.SEED),
                    "id_ranges": ranges,
                    "counts": {"entities": covered - len(attach), "attached": len(attach)},
                    "concept_ids": [x4],
                },
            )
            work.commit()
        applied = run_std(["events", "apply"], env)
        assert applied.returncode == 0, out(applied)
        assert maps_of(ref_url, [n1, x3]) == []  # the subset event mapped X4 only
        x4_map = query(
            ref_url,
            "SELECT e.entity_type, e.subtype, m.via FROM ref.entity_external_map m "
            "JOIN ref.entity e ON e.entity_id = m.entity_id "
            "WHERE m.concept_id = %s AND m.valid_to IS NULL",
            [x4],
        )
        assert x4_map == [("industry", "naics2022", "seed")]
        x4_ent = int(
            query(
                ref_url,
                "SELECT entity_id FROM ref.entity_external_map WHERE concept_id = %s",
                [x4],
            )[0][0]
        )
        links = query(
            ref_url,
            "SELECT subject_id, object_id, source_code FROM ref.entity_relation "
            "WHERE relation_type = 'crosswalk' AND (subject_id = %s OR object_id = %s)",
            [x4_ent, x4_ent],
        )
        c_ent = own[five["0113"]]
        assert sorted(links) == sorted(
            [(x4_ent, c_ent, "isic4_isic5"), (c_ent, x4_ent, "isic4_isic5")]
        )
        rest = run_std(["refdata", "seed"], env)
        assert rest.returncode == 0, out(rest)
        assert rest.stdout == (
            "std refdata seed:\nisic4: 0 entities, 1 attached\nnace2: 0 entities, 1 attached\n"
        )
        assert maps_of(ref_url, [n1]) == [
            (n1, own[five["0111"]], "exact", "chain:nace2_isic4+isic4_isic5")
        ]
        assert maps_of(ref_url, [x3]) == [(x3, own[five["0113"]], "exact", "crosswalk:isic4_isic5")]
        done = run_std(["refdata", "seed"], env)
        assert done.stdout == "std refdata seed:\nnothing to seed\n"
        names = query(
            ref_url,
            "SELECT e.subtype, n.source_kind, n.name_type, n.trusted, count(*) "
            "FROM ref.entity_name n JOIN ref.entity e ON e.entity_id = n.entity_id "
            "WHERE n.source_kind IN ('nace_title', 'isic_title') "
            "GROUP BY 1,2,3,4 ORDER BY 1,2",
        )
        assert names == [
            ("isic4", "isic_title", "common", True, 3),  # own B/21/211 of the isic4 release
            ("isic5", "isic_title", "common", True, 9),  # own 6 + attached 2111/2112/X3 rows
            ("isic5", "nace_title", "common", True, 1),  # attached N1 lands on the isic5 entity
        ]


# --------------------------------------------------------------------------- pure and shallow


def test_allocate_takes_the_requested_ids_and_returns_contiguous_runs(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`allocate` takes exactly n IDs from the sequence as inclusive runs, allocates nothing for
    n = 0 (and not the single leftover ID of an `n > 1` loop bound), and advances the sequence."""
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (_env, ref_url):
        with psycopg.connect(app_url_of(refdb, ref_url)) as ref:
            zero = seed.allocate(ref, 0)
            five = seed.allocate(ref, 5)
            one = seed.allocate(ref, 1)
            ref.commit()
        assert zero == []
        assert len(five) == 1 and five[0][1] - five[0][0] == 4
        assert len(one) == 1 and one[0][0] - one[0][1] == 0
        assert one[0][0] == five[0][1] + 1


def test_allocate_merges_contiguous_runs_across_chunk_boundaries(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """n above `ID_CHUNK` forces two `allocate_entity_ids` chunks (real seam: no test ever
    patches the constant); `allocate` must still return the single run [first, last] — the
    coalesce across chunk boundaries is the whole point of the ranges loop (an unmerged or
    mis-merged range would leak IDs into the seed payload)."""
    n = seed.ID_CHUNK + seed.ID_CHUNK // 2  # chunks of ID_CHUNK and ID_CHUNK / 2
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (_env, ref_url):
        with psycopg.connect(app_url_of(refdb, ref_url)) as ref:
            first_small = seed.allocate(ref, 3)  # the run the big allocation must continue
            ranges = seed.allocate(ref, n)
            ref.commit()
        assert len(first_small) == 1 and first_small[0][1] - first_small[0][0] == 2
        assert len(ranges) == 1 and ranges[0][1] - ranges[0][0] == n - 1
        assert ranges[0][0] == first_small[0][1] + 1  # the sequence was taken in order
        assert query(ref_url, "SELECT last_value FROM ref.entity_id_seq")[0][0] == ranges[0][1]


def test_seed_types_and_the_registered_handler_match_the_plan_tables() -> None:
    """`seed_types` filters the seed table by *entity type*; `register` binds the handler under
    the exact action name `entity.seed` — read back from the real registry, whose key IS the
    name argument (a mutated name lands under a different key and `entity.seed` is unknown)."""
    assert seed.seed_types(None) == list(seed.SEED)
    assert seed.seed_types("occupation") == ["esco_occupation", "isco_group", "onet_occupation"]
    assert seed.seed_types("employment_type") == ["employment_type"]
    assert seed.seed_types("isco_group") == []  # a subtype is not an entity type
    assert seed.seed_types("no-such-entity-type") == []
    # read the registry WITHOUT the entry an earlier import may have left: pop the real
    # key, register, and only the exact name can put `entity.seed` back (wt4 attempt#5
    # verdict: register mutants None/XX..XX/ENTITY.SEED survived the bare read-back
    # because the import-time registration had already filled the key).
    snapshot = dict(events._HANDLERS)
    try:
        events._HANDLERS.pop("entity.seed", None)
        seed.register()
        assert events._HANDLERS.get("entity.seed") is seed.seed_release
    finally:
        events._HANDLERS.clear()
        events._HANDLERS.update(snapshot)


def test_backfill_translit_batches_walk_the_names_and_fill_the_keys(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`backfill_translit_batch` returns (last name_id read, count), moves the cursor on every
    non-empty batch and reports 0 exactly once every name has its key."""
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri A", "d1"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "cip2020", "2020").returncode == 0
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, out(seeded)
        total_names = int(query(ref_url, "SELECT count(*) FROM ref.entity_name")[0][0])
        assert total_names == 2  # cip_title + cip_code of the one code
        # names seeded before stdref/0009 have no key: emulate that state
        exec_sql(ref_url, "UPDATE ref.entity_name SET translit_name = NULL")
        name_ids = [
            int(r[0])
            for r in query(ref_url, "SELECT name_id FROM ref.entity_name ORDER BY name_id")
        ]
        seen, after, n = 0, 0, -1
        with psycopg.connect(app_url_of(refdb, ref_url)) as ref:
            while n != 0:
                after, n = seed.backfill_translit_batch(ref, after, 1)
                ref.commit()
                assert n in (0, 1)
                if n:
                    # the cursor must move to the LAST name_id this batch read (no stuck cursor)
                    seen += n
                    assert after == name_ids[seen - 1]
                    assert seen <= total_names + 1  # a stuck cursor trips this before it spins
        assert seen == total_names
        assert after == name_ids[-1]  # the final cursor is the last name read, not `after`
        assert query(
            ref_url, "SELECT count(*) FROM ref.entity_name WHERE translit_name IS NULL"
        ) == [(0,)]
        pair = query(ref_url, "SELECT name, translit_name FROM ref.entity_name ORDER BY name_id")
        assert [(name, translit) for name, translit in pair] == [
            (name, translit_key(name)) for name, _ in pair
        ]


def test_seed_attaches_nothing_through_a_reverse_pair_off_the_chain(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The reverse-pair branch of `_attachments` matches the *next* type of the chain only. A
    row in the LAST hop's file that runs against the chain but whose types fit `chain[i],
    chain[i-1]` (not `chain[i], chain[i+1]`) is off-chain data: it must not open a path, so the
    naics2022 concept whose only full-chain route uses that bogus row stays unattached."""
    data = tmp_path / "data"
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (_env, ref_url):
        rid = insert_release(ref_url, "nace2", "unit-offchain")
        n22 = insert_concept(ref_url, "naics2022", "N22", "naics2022_code", rid, "naics_code")
        a17 = insert_concept(ref_url, "naics2022", "A17", "naics2017_code", rid, "naics_code")
        k4 = insert_concept(ref_url, "isic4", "K4", "isic4_code", rid, "isic_title")
        m17 = insert_concept(ref_url, "naics2022", "M17", "naics2017_code", rid, "naics_code")
        # K4 and M17 already have entities (WITH_ENTITY_SQL demands an exact live map):
        for concept in (k4, m17):
            ((eid,),) = query(
                ref_url,
                "INSERT INTO ref.entity (entity_id, entity_type, subtype, status, "
                "created_event_id) VALUES (nextval('ref.entity_id_seq'), 'occupation', "
                "'naics2017', 'active', 1) RETURNING entity_id",
            )
            exec_sql(
                ref_url,
                "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, "
                "via, event_id) VALUES (%s, %s, 'exact', 'unit-test', 1)",
                [eid, concept],
            )
        # the honest hops: N22 -> A17 -> K4; the last hop's file (isic4_isic5) holds ONLY the
        # reversed off-chain row M17 -> K4 (types naics2017 -> isic4): fits chain[2],chain[1],
        # but not chain[2],chain[3] (isic4 -> isic5) — off-chain, must not open a path.
        insert_crosswalk(ref_url, "naics2022_naics2017", n22, a17, rid)
        insert_crosswalk(ref_url, "naics2017_isic4", a17, k4, rid)
        insert_crosswalk(ref_url, "isic4_isic5", m17, k4, rid)
        with psycopg.connect(app_url_of(refdb, ref_url)) as ref:
            assert seed.attachments(ref, rid, seed.seed_types(None)) == {}


def test_seed_stops_on_an_unknown_name_kind_with_the_trust_table_message(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """A kind missing from the trust table stops the seeding with the coded message, inside the
    `std refdata seed cip2020` failure line, and the event's transaction rolls back."""
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri A", "d1"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "cip2020", "2020").returncode == 0
        cid = external_ids(ref_url, "01")["01"]
        exec_sql(
            ref_url,
            "UPDATE ref.external_concept_version SET content = jsonb_set("
            "content, '{names}', %s::jsonb) WHERE concept_id = %s",
            [json.dumps([{"kind": "bogus_kind", "text": "X", "lang": "en"}]), cid],
        )
        failed = run_std(["refdata", "seed"], env)
        assert failed.returncode == 1
        assert "unknown name kind 'bogus_kind': add it to the trust table " in out(failed)
        assert "add it to the trust table after owner decision" in out(failed)  # no padding
        assert "XX" not in out(failed)
        assert "std refdata seed cip2020: event" in out(failed)
        assert query(ref_url, "SELECT count(*) FROM ref.entity") == [(0,)]
        assert query(ref_url, "SELECT count(*) FROM ref.entity_name") == [(0,)]
