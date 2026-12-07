"""P1-S10 red team round 3 (evidence/P1-S10/REDTEAM.md, Round 3): my own attacks on the regions of
the round-2 fixes (`undo.py`: history key names from `write_history.row_key`, the RT-10 exclusion
of history rows in `keys_statement`, the RT-6 refusal, the RT-4 plan wording).

N1: RT-9 and RT-10 combined - a name collision (same entity, canonical casing is a spelling) with a
    row key that changes after the apply, over several chunks. Both fixes must hold together.
N2: the row key changes *between two chunks of one batch* (crash, re-key, resume, undo): the batch
    history holds two key shapes; `load_undo` reads the names of the LAST history row only.
N3: RT-4 re-check (round-1 LIMIT): a hand-set ID on a row that still holds the written name.
"""
from __future__ import annotations

import random
from pathlib import Path

import psycopg
import pytest
from p1_s09_world import CRASH, connect, work_rows
from p1_s10_world import batches, table_hash, undo
from p1_s11_world import Unit, english, entities, exact, source_rows, spellings, world
from support.containers import PgServer, WorkDb


def say(msg: str) -> None:
    print("PROBE " + msg, flush=True)


def last(printed: str) -> str:
    lines = printed.strip().splitlines()
    return lines[-1][:170] if lines else ""


def set_key(work: WorkDb, binding_id: int, key: list[str]) -> None:
    with psycopg.connect(work.admin_url(), autocommit=True) as c:
        c.execute("UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s", [key, binding_id])


# N1: collision layouts (the RT-10 route) x key changed after apply (the RT-9 route), multi-chunk
LAYOUTS = {
    "same3": ([[("Alpha One")]], [([("alpha one"), "ALPHA ONE", "Alpha One"], "resolved", "exact", 0)]),
    "chain3": ([[("beta one")], ["gamma one"], ["delta one"], ["x"]],
               [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "exact", 1),
                (["gamma one"], "resolved", "exact", 2)]),
}


@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_n1_collision_with_key_change(
    layout, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT-9 x RT-10: after a collision apply the DBA re-keys; the undo must still restore fully."""
    name_sets, spec = LAYOUTS[layout]
    with entities(refdb, "skill", [[english(n) for n in ns] for ns in name_sets]) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=400) as w:
            before = table_hash(w.db)
            rows0 = source_rows(w.db)
            w.apply_ok(chunk_rows=7)
            [b] = w.batches()
            hk = work_rows(
                w.work,
                "SELECT DISTINCT (SELECT array_agg(k) FROM jsonb_object_keys(row_key) k) AS ks "
                "FROM work.write_history WHERE batch_id=%s", [b["batch_id"]])
            set_key(w.work, w.binding_id, ["id", "note"])
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(w.work, w.binding_id)]
            rows_b = source_rows(w.db)
            changed = [rid for rid in rows0 if rows0[rid] != rows_b.get(rid)]
            say(f"N1 {layout}: history key shapes {sorted({tuple(r['ks']) for r in hk})}; undo exit {code} "
                f"statuses {st}, rows differing from the loaded table {len(changed)}, restored {table_hash(w.db) == before}: {last(printed)}")
            assert code == 0 and table_hash(w.db) == before and not changed


def test_n2_rekey_between_chunks_of_one_batch(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Crash after chunk 1, a DBA re-keys the table (the profile stores it), resume, undo.
    The batch history now holds rows of two key shapes. Safety assertion only: the undo must not
    exit 0 with the table unrestored."""
    with entities(refdb, "skill", [[english("canon a")], [english("canon b")]]) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=200) as w:
            before = table_hash(w.db)
            crashed = w.apply(chunk_rows=100, extra_env={CRASH: "1"})
            [b] = w.batches()
            say(f"N2 crash apply exit {crashed.returncode}: batch {b['status']}, chunks_done {b['chunks_total'] and b['chunks_done']}/{b['chunks_total']}")
            set_key(w.work, w.binding_id, ["id", "note"])
            w.apply_ok(chunk_rows=100)  # the same batch resumes with the new key shape
            shapes = work_rows(
                w.work,
                "SELECT (SELECT array_agg(k) FROM jsonb_object_keys(row_key) k) AS ks, count(*) "
                "FROM work.write_history WHERE batch_id=%s GROUP BY 1", [b["batch_id"]])
            say(f"N2 resumed: history key shapes {{shape, rows}} {[(r['ks'], r['count']) for r in shapes]}")
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(w.work, w.binding_id)]
            written = {r["new_value"] for r in work_rows(
                w.work, "SELECT DISTINCT new_value FROM work.write_history WHERE batch_id=%s", [b["batch_id"]])}
            left = sum(1 for v in source_rows(w.db).values() if v[0] in written)
            restored = table_hash(w.db) == before
            say(f"N2 undo after mixed-shape batch: exit {code} statuses {st}, rows holding a written "
                f"name {left}, restored {restored}: {last(printed)}")
            assert not (code == 0 and not restored), "undo exits 0 and marks the batch undone, table not restored"


def test_n3_hand_set_id_recheck(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT-4 re-check (round-1 LIMIT): set a foreign ID on rows that still hold the written name."""
    with entities(refdb, "skill", [[english("canon a")], [english("canon b")]]) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=50) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=100000)
            [b] = w.batches()
            hist = work_rows(
                w.work,
                "SELECT (row_key->>'id')::int AS id, new_value FROM work.write_history "
                "WHERE batch_id=%s ORDER BY 1 LIMIT 3", [b["batch_id"]])
            with connect(w.db, autocommit=True) as c:
                for r in hist:
                    c.execute("UPDATE public.t SET skills_std_id = 999 WHERE id = %s", [r["id"]])
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            rows = source_rows(w.db)
            survive = sum(1 for rid in (r["id"] for r in hist) if rows.get(rid, (None, 999))[1] == 999)
            say(f"N3 RT-4 re-check: hand-set 3 IDs; undo exit {code}, IDs surviving {survive}, "
                f"restored {table_hash(w.db) == before}: {last(printed)}")
