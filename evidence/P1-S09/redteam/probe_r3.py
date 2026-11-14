"""Round-3 red-team probes (evidence/P1-S09/REDTEAM.md, Round 3): RT-10 (name collisions x chunk sizes),
RT-9 (row key changed), and the new refusal 'rows left holding the written name' on legitimate undos."""
from __future__ import annotations

import random
from pathlib import Path

import psycopg
import pytest
from p1_s09_world import connect, work_rows
from p1_s10_world import batches, table_hash, undo
from p1_s11_world import Unit, english, entities, exact, source_rows, world
from support.containers import PgServer, WorkDb
from probe_rt2_rt3 import late_mapping  # copied next to this file as probe_rt2_rt3.py


def say(msg: str) -> None:
    print("PROBE " + msg, flush=True)


def last(printed: str) -> str:
    lines = printed.strip().splitlines()
    return lines[-1][:170] if lines else ""


# name sets, units (raws, state, match, entity index), extra raw rows
LAYOUTS = {
    "same1": ([["ALPHA ONE"]], [(["alpha one", "ALPHA ONE"], "resolved", "exact", 0)]),
    "same3": ([["Alpha One"]], [(["alpha one", "ALPHA ONE", "Alpha One"], "resolved", "exact", 0)]),
    "chain3": ([["beta one"], ["gamma one"], ["delta one"], ["x"]],
               [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "exact", 1), (["gamma one"], "resolved", "exact", 2)]),
    "cycle": ([["beta one"], ["alpha one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "exact", 1)]),
    "other_related": ([["beta one"], ["gamma one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "related", 1)]),
    "needs_review_spelling": ([["beta one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "needs_review", "none", None)]),
}
GRID = [(l, c) for l in ("same1", "same3", "chain3") for c in (1, 7, 300, 100000)] + \
       [(l, c) for l in ("cycle", "other_related", "needs_review_spelling") for c in (7, 300)]


@pytest.mark.parametrize("layout,chunk", GRID)
def test_r3_collision_undo(layout, chunk, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    name_sets, spec = LAYOUTS[layout]
    per_raw = 400
    with entities(refdb, "skill", [[english(n) for n in ns] for ns in name_sets]) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw) as w:
            before = table_hash(w.db)
            rows_before = source_rows(w.db)
            w.apply_ok(chunk_rows=chunk)
            applied = table_hash(w.db)
            [b] = w.batches()
            with connect(w.db, autocommit=True) as c:
                [(blocks,)] = c.execute("SELECT pg_relation_size('public.t')/8192").fetchall()
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            rows_after = source_rows(w.db)
            diff = [rid for rid in rows_before if rows_before[rid] != rows_after[rid]]
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            say(f"R3 collision {layout} chunk={chunk} blocks={blocks}: applied_changed={applied != before}; undo exit {code} statuses {st} rows differing from before apply {len(diff)} restored={table_hash(w.db) == before}: {last(printed)}")
            assert code == 0 and not diff and st == ["undone", "done"]


@pytest.mark.parametrize("chunk", [7, 300])
@pytest.mark.parametrize("order", ["u2 u1", "u1 u2"])
def test_r3_two_batches_same_entity(chunk, order, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """Batch 1: same-entity name collision; a third spelling is mapped later; batch 2 writes it."""
    with entities(refdb, "skill", [[english("ALPHA ONE")]]) as ids:
        units = [exact(["alpha one", "ALPHA ONE"], ids[0])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=300, extra=["alfa one"] * 200) as w:
            before = table_hash(w.db)
            rows0 = source_rows(w.db)
            w.apply_ok(chunk_rows=chunk)
            late_mapping(work_db, w.binding_id, 99, "alfa one", ids[0])
            w.apply_ok(chunk_rows=chunk)
            bs = [x for x in w.batches() if x["kind"] != "undo"]
            say(f"R3 two_batches chunk={chunk} {order}: apply batches {[(x['batch_id'], x['kind'], x['status']) for x in bs]}")
            codes = []
            for op in order.split():
                b = bs[int(op[1]) - 1]
                code, printed = undo(w.env, w.binding_id, b["batch_id"])
                codes.append(code)
                say(f"R3 two_batches chunk={chunk} {order}: {op} exit {code}: {last(printed)}")
            rows1 = source_rows(w.db)
            diff = [rid for rid in rows0 if rows0[rid] != rows1[rid]]
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            say(f"R3 two_batches chunk={chunk} {order}: exit codes {codes}, statuses {st}, rows differing from loaded {len(diff)}, hash restored {table_hash(w.db) == before}")
            if order == "u2 u1":
                assert codes == [0, 0] and not diff


def set_key(work: WorkDb, binding_id: int, key: list[str]) -> None:
    with psycopg.connect(work.admin_url(), autocommit=True) as c:
        c.execute("UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s", [key, binding_id])


@pytest.mark.parametrize("before_key,after_key", [
    (["id"], ["id", "note"]), (["id"], ["note"]), (["id"], ["note", "id"]), (["id"], ["skills"]),
    (["id", "note"], ["id"]), (["note", "id"], ["id"]),
])
@pytest.mark.parametrize("chunk", [7, 100000])
def test_r3_rt9_key_changes(before_key, after_key, chunk, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    sets = [[english("canon a")], [english("amb b one"), english("amb b two")]]
    with entities(refdb, "skill", sets) as ids:
        units = [exact(["red one", "RED ONE", "  red one "], ids[0]), exact(["green one", "GREEN ONE"], ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=200) as w:
            before = table_hash(w.db)
            if before_key != ["id"]:
                set_key(work_db, w.binding_id, before_key)
            w.apply_ok(chunk_rows=chunk)
            [b] = w.batches()
            hk = work_rows(work_db, "SELECT DISTINCT jsonb_object_keys(row_key) AS k FROM work.write_history WHERE batch_id=%s", [b["batch_id"]])
            set_key(work_db, w.binding_id, after_key)
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            left = sum(1 for v in source_rows(w.db).values() if v[0] in ("canon a",))
            say(f"R3 rt9 {before_key}->{after_key} chunk={chunk}: history key names {sorted(r['k'] for r in hk)}; undo exit {code} statuses {st}, rows still holding the written name {left}, restored {table_hash(w.db) == before}: {last(printed)}")
            assert code == 0 and table_hash(w.db) == before


def test_r3_rt9_key_column_renamed(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """Measured only (the implementer names it a limit): a key column of the batch is renamed after the apply."""
    with entities(refdb, "skill", [[english("canon a")]]) as ids:
        units = [exact(["red one", "RED ONE"], ids[0])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=100) as w:
            w.apply_ok(chunk_rows=100)
            [b] = w.batches()
            with connect(w.db, autocommit=True) as c:
                c.execute("ALTER TABLE public.t RENAME COLUMN id TO id_renamed")
                h1 = c.execute("SELECT md5(string_agg(t::text, '|' ORDER BY id_renamed)) FROM public.t t").fetchone()[0]
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            with connect(w.db, autocommit=True) as c:
                h2 = c.execute("SELECT md5(string_agg(t::text, '|' ORDER BY id_renamed)) FROM public.t t").fetchone()[0]
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            say(f"R3 rt9 key column renamed: undo exit {code} statuses {st} table unchanged {h1 == h2}: {last(printed)}")


@pytest.mark.parametrize("layout", ["same1", "same3"])
def test_r3_refusal_not_wrong(layout, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """Legitimate undos with hand-changed, deleted, hand-reset rows and new app rows: the new refusal must not fire."""
    name_sets, spec = LAYOUTS[layout]
    with entities(refdb, "skill", [[english(n) for n in ns] for ns in name_sets]) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=400) as w:
            w.apply_ok(chunk_rows=7)
            [b] = w.batches()
            hist = work_rows(work_db, "SELECT (row_key->>'id')::int AS id, old_value, new_value FROM work.write_history WHERE batch_id=%s ORDER BY 1", [b["batch_id"]])
            ids_h = [r["id"] for r in hist]
            hand, gone, reset, same_again = ids_h[0:7], ids_h[7:11], ids_h[11:14], ids_h[14:19]
            old = {r["id"]: r["old_value"] for r in hist}
            new = {r["id"]: r["new_value"] for r in hist}
            with connect(w.db, autocommit=True) as c:
                c.execute("UPDATE public.t SET skills='hand edit' WHERE id = ANY(%s)", [hand])
                c.execute("DELETE FROM public.t WHERE id = ANY(%s)", [gone])
                for rid in reset:  # old value back by hand, ID kept
                    c.execute("UPDATE public.t SET skills=%s WHERE id=%s", [old[rid], rid])
                for rid in same_again:  # changed away and back to the written name
                    c.execute("UPDATE public.t SET skills='tmp' WHERE id=%s", [rid])
                    c.execute("UPDATE public.t SET skills=%s WHERE id=%s", [new[rid], rid])
                top = c.execute("SELECT max(id) FROM public.t").fetchone()[0]
                for k in range(20):  # new app rows with the written name / an old spelling, no ID
                    c.execute("INSERT INTO public.t (id, skills, note) VALUES (%s,%s,'n')", [top + 1 + k, [new[ids_h[0]], old[ids_h[0]]][k % 2]])
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            rows = source_rows(w.db)
            still = [rid for rid in ids_h if rid in rows and rid not in hand and rows[rid][0] == new[rid]]
            say(f"R3 refusal {layout}: undo exit {code}, statuses {st}, history rows not hand-changed still holding the written name {len(still)}: {last(printed)}")
            h0 = table_hash(w.db)
            code2, printed2 = undo(w.env, w.binding_id, b["batch_id"])
            st2 = [x["status"] for x in batches(work_db, w.binding_id)]
            say(f"R3 refusal {layout}: second undo exit {code2}, statuses {st2}, table unchanged {table_hash(w.db) == h0}: {last(printed2)}")
            assert code == 0 and not still and code2 != 0 and table_hash(w.db) == h0
