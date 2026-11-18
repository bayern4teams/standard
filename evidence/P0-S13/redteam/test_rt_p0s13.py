# ruff: noqa: S101, F811  (probe asserts are the test; red team P0-S13 round 1; evidence file, owner approval n/a, review 2026-12-18)
"""Red-team probes of P0-S13 (round 1). Not a contract test. Run by path on the server:
`pytest -q -n 0 evidence/P0-S13/redteam/test_rt_p0s13.py -s`. Every probe prints `RT <id> ...`
lines with what it observed and asserts the behaviour the plan (or a sibling rule) expects; a
failing probe is a finding."""

from __future__ import annotations

import contextlib
import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
TESTS = REPO / "tests"
sys.path[:0] = [str(TESTS), str(TESTS / "contract" / "p0_s13")]

from contract.p0_s07.p0_s07_refdata import fresh_stdref, load_first, out  # noqa: E402
from contract.p0_s08.p0_s08_refdata import link_release  # noqa: E402
from p0_s13_refdata import (  # noqa: E402
    CONCEPTS_SQL,
    MAPS_SQL,
    REAL_RELEASES,
    expected_attach,
    oriented_crosswalks,
    query,
    seed,
    seed_ok,
    table_counts,
)
from support.containers import PgServer, WorkDb, refdb, release_dir, work_db  # noqa: E402, F401


@contextlib.contextmanager
def small_world(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, load: tuple[str, ...] = ("isic4", "isic5")
) -> Iterator[tuple[Path, str]]:
    """A fresh stdref with the real ISIC Rev.4 and Rev.5 releases linked; `load` are loaded now."""
    data_dir = tmp_path / "data"
    for source in ("isic4", "isic5"):
        v = REAL_RELEASES[source]
        link_release(release_dir(source, v), data_dir, source, v)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        for source in load:
            load_first(env, ref_url, source, REAL_RELEASES[source])
        yield env, ref_url


def execute(ref_url: str, text: str, params: list[Any] | None = None) -> None:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        conn.execute(text, params)


def test_rt01_duplicate_attach_is_blocked_by_the_unique_index(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """RT-DATA-01: force a second current exact map row for an attached concept."""
    with small_world(refdb, work_db, tmp_path) as (env, ref_url):
        seed_ok(env)
        rows = query(
            ref_url,
            "SELECT concept_id, entity_id FROM ref.entity_external_map WHERE via LIKE 'crosswalk:%'"
            " "
            "AND valid_to IS NULL AND match_type = 'exact' ORDER BY concept_id LIMIT 1",
        )
        assert rows, "no attached concept in the small world"
        cid, eid = rows[0]
        other = query(
            ref_url, "SELECT entity_id FROM ref.entity WHERE entity_id <> %s LIMIT 1", [eid]
        )
        blocked = []
        for target in (eid, other[0][0]):
            with pytest.raises(psycopg.errors.UniqueViolation) as exc:
                execute(
                    ref_url,
                    "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, "
                    "event_id) VALUES (%s, %s, 'exact', 'chain:forced', 1)",
                    [target, cid],
                )
            blocked.append(str(exc.value).splitlines()[0])
        before = table_counts(ref_url)
        r = seed_ok(env)
        after = table_counts(ref_url)
        print("RT 01 blocked:", blocked)
        print(
            "RT 01 rerun:", r.stdout.strip().replace("\n", " | "), "counts equal:", before == after
        )
        assert before == after


def test_rt02_unknown_kind_fails_the_seed_cleanly_and_is_retried(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """RT-DATA-02: a name kind outside the trust table, planted in a stored concept version."""
    with small_world(refdb, work_db, tmp_path) as (env, ref_url):
        ((cid, content),) = query(
            ref_url,
            "SELECT v.concept_id, v.content FROM ref.external_concept_version v "
            "JOIN ref.external_concept c USING (concept_id) "
            "JOIN ref.authority a ON a.authority_id = c.authority_id WHERE a.code = 'isic5' "
            "ORDER BY v.concept_id LIMIT 1",
        )
        original = json.dumps(content)
        for bad in ("isic_bogus", "ISIC_TITLE", "isic_title ", "", "gleif_translit", "wikidata"):
            changed = json.loads(original)
            changed["names"].append({"text": "Zed Probe", "kind": bad, "lang": None})
            execute(
                ref_url,
                "UPDATE ref.external_concept_version SET content = %s::jsonb WHERE concept_id = %s",
                [json.dumps(changed), cid],
            )
            r = seed(env)
            counts = table_counts(ref_url)
            print(f"RT 02 kind {bad!r}: rc={r.returncode} counts={counts}")
            print("RT 02   ", out(r).strip().splitlines()[-1][:230])
            assert r.returncode != 0, f"kind {bad!r} did not fail the seed"
            assert "unknown name kind" in out(r), out(r)[-600:]
            assert "owner decision" in out(r)
            assert counts["entity"] == 0 and counts["entity_name"] == 0, counts
            assert counts["entity_external_map"] == 0, counts
        execute(
            ref_url,
            "UPDATE ref.external_concept_version SET content = %s::jsonb WHERE concept_id = %s",
            [original, cid],
        )
        r = seed_ok(env)
        counts = table_counts(ref_url)
        print("RT 02 after restore:", r.stdout.strip().replace("\n", " | "), counts)
        assert counts["entity"] > 0 and counts["entity_name"] > 0
        bad_rows = query(
            ref_url, "SELECT count(*) FROM ref.entity_name WHERE source_kind NOT LIKE 'isic%'"
        )[0][0]
        assert bad_rows == 0


def test_rt03_seeding_isic4_before_isic5_is_loaded_does_not_repair_later(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """Cross-run order: Rev.4 seeded alone, Rev.5 loaded and seeded in a second run. The plan's
    attach rule is stated on the crosswalk graph, not on the order of runs."""
    with small_world(refdb, work_db, tmp_path, load=("isic4",)) as (env, ref_url):
        seed_ok(env)
        load_first(env, ref_url, "isic5", REAL_RELEASES["isic5"])
        seed_ok(env)
        concepts = {r[0]: r[2] for r in query(ref_url, CONCEPTS_SQL)}
        want = expected_attach("isic4_code", concepts, oriented_crosswalks(ref_url, "isic4_code"))
        maps = {r[0]: r[2] for r in query(ref_url, MAPS_SQL)}
        got = {c for c in want if maps.get(c, "").startswith("crosswalk:")}
        (rel,) = query(
            ref_url,
            "SELECT count(*) FROM ref.entity_relation WHERE relation_type = 'crosswalk' "
            "AND source_code = 'isic4_isic5'",
        )[0:1]
        print(f"RT 03 1:1 isic4: {len(want)}, attached {len(got)}, relations {rel[0]}")
        assert want, "no 1:1 isic4 class: the probe is void"
        assert len(got) == len(want)


def test_rt04_a_crosswalk_row_of_another_release_changes_the_attach(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The attach reads `ref.concept_crosswalk` without a release filter. Simulate what a second
    release of the Rev.5 authority leaves: a row of another release for a 1:1 Rev.4 class."""
    with small_world(refdb, work_db, tmp_path) as (env, ref_url):
        concepts = {r[0]: r[2] for r in query(ref_url, CONCEPTS_SQL)}
        want = expected_attach("isic4_code", concepts, oriented_crosswalks(ref_url, "isic4_code"))
        x, (y, _via) = sorted(want.items())[0]
        z = next(c for c, t in sorted(concepts.items()) if t == "isic5_code" and c != y)
        execute(
            ref_url,
            "INSERT INTO ref.authority_release (authority_id, version, retrieved_at, local_path, "
            "sha256, status) SELECT authority_id, 'rt-old', now(), 'x', 'x', 'superseded' "
            "FROM ref.authority WHERE code = 'isic5'",
        )
        execute(
            ref_url,
            "INSERT INTO ref.concept_crosswalk (source_code, from_concept, to_concept, "
            "source_release_id) SELECT 'isic4_isic5', %s, %s, release_id "
            "FROM ref.authority_release WHERE version = 'rt-old'",
            [x, z],
        )
        seed_ok(env)
        maps = {r[0]: r[2] for r in query(ref_url, MAPS_SQL)}
        print(f"RT 04 class {x} is 1:1 with {y} in the active release; via after seed: {maps[x]!r}")
        assert maps[x] == "crosswalk:isic4_isic5"


def test_rt05_a_name_is_stored_once_per_entity(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """D22: names are stored once per entity. Two attached concepts with the same title."""
    with small_world(refdb, work_db, tmp_path) as (env, ref_url):
        seed_ok(env)
        dup = query(
            ref_url,
            "SELECT entity_id, norm_name, coalesce(lang, ''), source_kind, count(*) "
            "FROM ref.entity_name WHERE valid_to IS NULL "
            "GROUP BY 1, 2, 3, 4 HAVING count(*) > 1 ORDER BY 5 DESC, 1 LIMIT 5",
        )
        (n,) = query(
            ref_url,
            "SELECT count(*) FROM (SELECT 1 FROM ref.entity_name WHERE valid_to IS NULL "
            "GROUP BY entity_id, norm_name, coalesce(lang, ''), source_kind HAVING count(*) > 1) q",
        )[0]
        print(f"RT 05 groups of identical (entity, norm, lang, kind) names: {n}; sample {dup}")
        assert n == 0


def test_rt06_hostile_name_values(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    """Names a loader would not write but a stored version may hold: an empty norm, a very long
    name, line breaks, a backslash and a COPY end marker."""
    with small_world(refdb, work_db, tmp_path, load=("isic5",)) as (env, ref_url):
        ((cid, content),) = query(
            ref_url,
            "SELECT concept_id, content FROM ref.external_concept_version "
            "ORDER BY concept_id LIMIT 1",
        )
        original = json.dumps(content)
        cases = {
            "newline+backslash": "a\nb\\N\\.\tc",
            "punctuation only": "!!! ---",
            "long 3000": "x" * 3000,
            "long 9000": "y" * 9000,
        }
        for label, text in cases.items():
            changed = json.loads(original)
            changed["names"].append({"text": text, "kind": "isic_title", "lang": "en"})
            execute(
                ref_url,
                "UPDATE ref.external_concept_version SET content = %s::jsonb WHERE concept_id = %s",
                [json.dumps(changed), cid],
            )
            r = seed(env)
            print(f"RT 06 {label}: rc={r.returncode} {out(r).strip().splitlines()[-1][:200]!r}")
            counts = table_counts(ref_url)
            assert r.returncode == 0, f"{label}: {out(r)[-500:]}"
            stored = query(ref_url, "SELECT count(*) FROM ref.entity_name WHERE name = %s", [text])[
                0
            ][0]
            print(f"RT 06 {label}: stored {stored}, counts {counts}")
            assert stored == 1
            # reset for the next case: a fresh seed needs fresh entities
            execute(ref_url, "TRUNCATE ref.entity CASCADE")
