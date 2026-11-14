"""RT-2 and RT-3 round 2: other key shapes, a row key that changes after the apply, other name collisions."""
from __future__ import annotations

import random
from pathlib import Path

import psycopg
import pytest
from p1_s04_world import action_confirm_args, action_text, out, owner_run
from p1_s09_world import apply, connect, hash_json, new_event, norm, work_rows, MAPPING_SQL
from p1_s10_world import batches, table_hash, undo
from p1_s11_world import EMPTY_CONTEXT, Unit, english, entities, exact, source_rows, spellings, world
from support.containers import PgServer, WorkDb


def say(msg: str) -> None:
    print("PROBE " + msg, flush=True)


# ------------------------------------------------------------------ RT-2

@pytest.mark.parametrize("key", [["id", "skills"], ["skills", "id"], ["skills"]])
def test_rt2_key_shapes(key, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    with entities(refdb, "skill", [[english("canon a")], [english("canon b")]]) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=5, in_place=False) as w:
            with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
                c.execute("UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s", [key, w.binding_id])
            code, printed = owner_run(w.env, action_confirm_args(w.binding_id, in_place=True), action_text(w.binding_id, in_place=True))
            say(f"RT2 key {key}: confirm --in-place exit {code}: {printed.strip().splitlines()[-1][:160] if printed.strip() else ''}")
            confirm_refused = code != 0
            with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
                c.execute("UPDATE work.column_action SET in_place_correction = true WHERE binding_id = %s", [w.binding_id])
            before = table_hash(w.db)
            r = apply(w.env, w.binding_id)
            nb = len(work_rows(work_db, "SELECT 1 FROM work.write_batch WHERE binding_id=%s", [w.binding_id]))
            say(f"RT2 key {key}: apply with the flag set by hand exit {r.returncode}, table unchanged {table_hash(w.db) == before}, batches {nb}: {out(r).strip().splitlines()[-1][:160]}")
            assert confirm_refused and r.returncode != 0 and table_hash(w.db) == before and nb == 0


def test_rt2_key_changes_after_apply(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """A DBA re-keys the table after an in-place apply (the profile stores the new row key)."""
    sets = [[english("canon a")], [english("amb b one"), english("amb b two")]]  # second: no unique name, kept
    with entities(refdb, "skill", sets) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=20) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=100)
            applied = table_hash(w.db)
            [b] = [x for x in w.batches()]
            with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
                c.execute("UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s", [["id", "note"], w.binding_id])
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            names_left = sum(1 for v in source_rows(w.db).values() if v[0] in ("canon a",))
            say(f"RT2 rowkey changed after apply: undo exit {code}, batch statuses {st}, rows still holding the written name {names_left}, table restored {table_hash(w.db) == before}: {printed.strip().splitlines()[-1][:200]}")
            assert not (code == 0 and table_hash(w.db) != before), "undo says done, table not restored"


# ------------------------------------------------------------------ RT-3

def late_mapping(work: WorkDb, binding_id: int, value_id: int, raw: str, entity: int) -> None:
    ev = new_event(work, binding_id)
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        conn.execute("INSERT INTO work.observed_value (value_id, binding_id, norm_value, context, context_hash, display_value, occurrences) "
                     "OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,'{}'::jsonb,%s,%s,1)", [value_id, binding_id, norm(raw), EMPTY_CONTEXT, raw])
        conn.execute("INSERT INTO work.raw_variant (binding_id, raw_value, context_hash, value_id, occurrences) VALUES (%s,%s,%s,%s,1)",
                     [binding_id, raw, EMPTY_CONTEXT, value_id])
        conn.execute(MAPPING_SQL, [value_id, "resolved", entity, "exact", ev, "2026-01-03 00:00:00+00", None])


# name sets, units (raws, state, match, entity index or None); late = (raw, entity index) mapped after apply 1
CASES = {
    "chain3": ([["beta one"], ["gamma one"], ["delta one"], ["x"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "exact", 1), (["gamma one"], "resolved", "exact", 2)], None),
    "cycle": ([["beta one"], ["alpha one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "exact", 1)], None),
    "same_entity_other_case": ([["ALPHA ONE"]], [(["alpha one", "ALPHA ONE"], "resolved", "exact", 0)], None),
    "name_is_needs_review_spelling": ([["beta one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "needs_review", "none", None)], None),
    "name_is_alias_spelling_same_entity": ([["beta one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "related", 0)], None),
    "name_is_alias_spelling_other_entity": ([["beta one"], ["gamma one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "related", 1)], None),
    "late_mapping_of_the_name": ([["beta one"], ["gamma one"]], [(["alpha one"], "resolved", "exact", 0)], ("beta one", 1)),
}


@pytest.mark.parametrize("case", list(CASES))
def test_rt3_collisions(case, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    name_sets, spec, late = CASES[case]
    extra = ["beta one"] if late else []
    with entities(refdb, "skill", [[english(n) for n in ns] for ns in name_sets]) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=300, extra=extra) as w:
            before = table_hash(w.db)
            rows_before = source_rows(w.db)
            want = {}
            for u in units:
                for raw in u.raws:
                    want[raw] = (u.entity if u.state == "resolved" else None, u.state)
            if late:
                want[late[0]] = (None, None)  # no mapping at apply 1

            def wrong() -> list[str]:
                bad = []
                for rid, (val, eid, st, _) in source_rows(w.db).items():
                    o = w.originals[rid]
                    if o is None:
                        continue
                    if o in want and want[o][1] is not None and (eid, st) != (want[o][0], {"resolved": "resolved"}.get(want[o][1], want[o][1])):
                        bad.append(f"id {rid} loaded {o!r} now {(val, eid, st)} want {want[o]}")
                    if o in want and want[o][1] is None and eid is not None:
                        bad.append(f"id {rid} loaded {o!r} (no mapping) now has ID {eid}")
                return bad

            w.apply_ok(chunk_rows=300)
            b1 = wrong()
            snap1 = table_hash(w.db)
            if late:
                late_mapping(work_db, w.binding_id, 99, late[0], ids[late[1]])
                want[late[0]] = (ids[late[1]], "resolved")
            w.apply_ok(chunk_rows=300)
            b2 = wrong()
            idem = table_hash(w.db) == snap1
            first = [x for x in w.batches() if x["kind"] != "undo"][0]
            code, printed = undo(w.env, w.binding_id, first["batch_id"])
            restored = table_hash(w.db) == before
            rows_after = source_rows(w.db)
            diff = [(rid, rows_before[rid][:3], rows_after[rid][:3]) for rid in rows_before if rows_before[rid] != rows_after[rid]]
            say(f"RT3 {case}: undo said: {printed.strip().splitlines()[-1][:160]}; rows differing from before apply: {len(diff)} e.g. {diff[:2]}")
            say(f"RT3 {case}: after apply 1 wrong IDs {len(b1)} {b1[:1]}; after apply 2 wrong IDs {len(b2)} {b2[:1]}; apply 2 idempotent {idem}; undo of batch 1 exit {code} table restored {restored}")
            if late:
                return  # measured only: a mapping added after the apply (LIMIT candidate)
            assert not b1 and not b2 and idem and code == 0 and restored


@pytest.mark.parametrize("chunk_rows", [300, 100000])
def test_rt10_same_entity_name_undo(chunk_rows, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """The canonical name `ALPHA ONE` is also a raw spelling of the same entity (a common case: canonical casing)."""
    with entities(refdb, "skill", [[english("ALPHA ONE")]]) as ids:
        units = [exact(["alpha one", "ALPHA ONE"], ids[0])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=300) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=chunk_rows)
            [b] = w.batches()
            with connect(w.db, autocommit=True) as c:
                lower_before = c.execute("SELECT count(*) FROM public.t WHERE skills='alpha one'").fetchone()[0]
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            with connect(w.db, autocommit=True) as c:
                upper = c.execute("SELECT count(*) FROM public.t WHERE skills='ALPHA ONE'").fetchone()[0]
                lower = c.execute("SELECT count(*) FROM public.t WHERE skills='alpha one'").fetchone()[0]
                withid = c.execute("SELECT count(*) FROM public.t WHERE skills_std_id IS NOT NULL").fetchone()[0]
                [(blocks,)] = c.execute("SELECT pg_relation_size('public.t')/8192").fetchall()
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            say(f"RT10 chunk_rows={chunk_rows}: table {blocks} blocks; after apply 'alpha one' rows={lower_before} (loaded 300); undo exit {code}: {printed.strip().splitlines()[-1][:120]}; after undo 'alpha one'={lower} 'ALPHA ONE'={upper} (loaded 300 and 300), rows with an ID={withid}, batch statuses {st}, table restored {table_hash(w.db) == before}")
