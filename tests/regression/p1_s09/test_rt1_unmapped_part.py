"""RT-1 regression (evidence/P1-S09/REDTEAM.md): a part of a multi-value cell that has an observed
value but no open mapping (a match run stopped half way) crashed `apply` with a KeyError. It is
read as `needs_review` with no ID, as an unclear cell is."""

from __future__ import annotations

import random
from pathlib import Path

import psycopg
from p1_s09_world import hash_json
from support.containers import PgServer, WorkDb
from test_p1_s09_multi import cells_world

PART_ID = 9999
CELL = '["half matched"]'


def test_RT1_a_part_without_a_mapping_is_needs_review_not_a_crash(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with cells_world(refdb, src_pg, work_db, tmp_path, rng) as (w, _cells, _planted):
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            conn.execute(
                "INSERT INTO work.observed_value (value_id, binding_id, norm_value, context, "
                "context_hash, display_value, occurrences) OVERRIDING SYSTEM VALUE "
                "VALUES (%s, %s, 'half matched', '{}'::jsonb, %s, 'half matched', 1)",
                [PART_ID, w.binding_id, hash_json("{}")],
            )
            conn.execute(
                "INSERT INTO work.raw_cell (binding_id, raw_cell, context_hash, part_value_ids, "
                "split_status, occurrences) VALUES (%s, %s, %s, %s, 'ok', 1)",
                [w.binding_id, CELL, hash_json("{}"), [PART_ID]],
            )
        with psycopg.connect(w.db.admin_url(w.db.database), autocommit=True) as conn:
            conn.execute("INSERT INTO public.t (id, skills) VALUES (100000, %s)", [CELL])

        w.apply_ok()

        with psycopg.connect(w.db.admin_url(w.db.database), autocommit=True) as conn:
            row = conn.execute(
                "SELECT skills_std_id, skills_std_status FROM public.t WHERE id = 100000"
            ).fetchone()
        assert row == ([None], ["needs_review"]), row
