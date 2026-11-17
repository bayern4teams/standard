"""P3-S03 red team round 1 (evidence/P3-S03/REDTEAM.md, Round 1): RT-S03-01 and RT-S03-02.

RT-S03-01: `ref.entity_name` has no unique key on (entity_id, name); the same title in two
languages is two rows. A mapping that matched either row of a removed trusted name is a touching
reason (40-phase-3.md P3-S03, table row 3: "any current resolved mapping ... matched that name").
RT-S03-02: the plan says `std release impact` runs after `std release diff`. A release that was
loaded but never diffed has no diff rows, so "no item" would read as "all safe" to P3-S04; the
command must refuse and say how to fix it (J11), and leave no event, item or report.
Outcomes are read with the test's own SQL and files (D1); expected values are planted input (L2).
"""

from __future__ import annotations

import json
from pathlib import Path
from random import Random

import psycopg
from contract.p0_s07.p0_s07_refdata import out, write_cip_release
from contract.p3_s02.p3_s02_world import CIP, diff_ok, rows_of, two_release_world
from p3_s03_world import (
    CIP_TITLE,
    CIP_V1,
    CIP_V2,
    NEW_TITLE,
    Case,
    Plant,
    cip_rows,
    entity_of,
    impact,
    impact_events,
    plant_values,
    read_items,
    report_path,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

OLD, NEW = CIP_TITLE["01.0102"], NEW_TITLE["omicron"]
# 01.0102 is renamed: its old title goes away. Two values of the entity were matched by tier 0 via
# the old title, one through each of the two name rows that hold that text.
TWO_ROWS = Case(
    "rt_s03_01",
    "cip",
    {"01.0102": "changed"},
    {"01.0102": ["via_en"]},
    (Plant("via_en", OLD, "01.0102", matched=OLD),),
    rename={"01.0102": NEW},
)


def test_P3_S03_RT01_a_mapping_matched_via_any_row_of_a_duplicate_name_touches(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """Entity 01.0102 has the name "Craft Beta" twice (lang `en` and `de`, two `name_id`s). Value
    A was matched through the `en` row, value B through the `de` row (each `candidates` holds its
    `name_id`). The title is renamed away in v2: the row is touching and BOTH values are in
    `affected_value_ids`, whichever row the code looks at. Without the `de` row it is touching
    (T01 name_removed_matched_by_a_mapping)."""

    def write(data_dir: Path, version: str) -> None:
        rows = cip_rows({}, {}, []) if version == CIP_V1 else cip_rows({}, TWO_ROWS.rename, [])
        write_cip_release(data_dir, version, rows)

    with two_release_world(refdb, work_db, tmp_path, CIP, (CIP_V1, CIP_V2), write) as w:
        seeded = run_std(["refdata", "seed"], w.env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n{out(seeded)[-2000:]}"
        )
        diff_ok(w.env, CIP, CIP_V2)
        ids, _ = plant_values(work_db, w.ref_url, CIP, TWO_ROWS)
        entity = entity_of(w.ref_url, CIP, "01.0102")
        with psycopg.connect(w.ref_url, autocommit=True) as conn:
            de = conn.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, lang, "
                "name_type, source_kind, trusted, source_concept_id, source_release_id, event_id) "
                "SELECT entity_id, entity_type, name, norm_name, 'de', name_type, source_kind, "
                "trusted, source_concept_id, source_release_id, event_id FROM ref.entity_name "
                "WHERE entity_id = %s AND name = %s AND valid_to IS NULL RETURNING name_id",
                (entity, OLD),
            ).fetchall()
        assert len(de) == 1, f"the planted duplicate name row: {de}"
        total = rows_of(
            w.ref_url,
            "SELECT count(*) FROM ref.entity_name WHERE entity_id = %s AND name = %s",
            (entity, OLD),
        )
        assert total == [(2,)], f"name rows of the entity with the old title: {total}"
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            # value B: same binding and event as value A, its mapping matched the `de` row
            # (a mapping row is append-only, so B is inserted new)
            b = conn.execute(
                "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                "display_value, occurrences) SELECT binding_id, 'second spelling', 'h', "
                "'second spelling', 100 FROM work.observed_value WHERE value_id = %s "
                "RETURNING value_id",
                (ids["via_en"],),
            ).fetchone()
            assert b is not None
            conn.execute(
                "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
                "tier, candidates, ref_fingerprint, event_id) SELECT %s, state, entity_id, "
                "match_type, method, tier, %s::jsonb, ref_fingerprint, event_id "
                "FROM work.value_mapping WHERE value_id = %s AND valid_to IS NULL",
                (
                    b[0],
                    json.dumps(
                        [{"entity_id": entity, "name_id": de[0][0], "reason": "exact_name"}]
                    ),
                    ids["via_en"],
                ),
            )
            ids["via_de"] = int(b[0])
        ran = impact(w.env, CIP, CIP_V2)
        items = read_items(work_db, w.v2_id)

    assert ran.returncode == 0, f"impact exited {ran.returncode}:\n{out(ran)[-2000:]}"
    assert set(items) == {"01.0102"}, f"touching items {sorted(items)}, expected ['01.0102']"
    assert items["01.0102"]["affected"] == sorted([ids["via_en"], ids["via_de"]]), (
        f"affected_value_ids {items['01.0102']['affected']}, planted {ids} (one matched via each "
        f"of the two name rows)"
    )


def test_P3_S03_RT02_impact_refuses_a_release_that_was_never_diffed(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """Both CIP releases are loaded, `std release diff` is not run. `std release impact` exits
    non-zero, its message says to run `std release diff` first, and it leaves no
    `release.impact` event, no item and no report."""

    def write(data_dir: Path, version: str) -> None:
        write_cip_release(
            data_dir,
            version,
            cip_rows({}, {}, [])
            if version == CIP_V1
            else cip_rows({}, {"01.0102": NEW}, ["02.0103"]),
        )

    with two_release_world(refdb, work_db, tmp_path, CIP, (CIP_V1, CIP_V2), write) as w:
        diffs = rows_of(
            w.ref_url,
            "SELECT count(*) FROM ref.release_diff WHERE release_id = %s",
            (w.v2_id,),
        )
        assert diffs == [(0,)], f"diff rows before the run: {diffs} (the world must be undiffed)"
        ran = impact(w.env, CIP, CIP_V2)
        events = impact_events(work_db)
        items = read_items(work_db, w.v2_id)
        report = report_path(w.env, CIP, CIP_V2)

    assert ran.returncode != 0, (
        f"impact of a never-diffed release exited 0 (all-clear):\n{out(ran)[-2000:]}"
    )
    assert "std release diff" in out(ran), (
        f"the message does not say to run `std release diff` first:\n{out(ran)[-2000:]}"
    )
    assert events == [], f"release.impact events after the refusal: {events}"
    assert items == {}, f"items after the refusal: {items}"
    assert not report.exists(), f"the refusal wrote the report {report}"
