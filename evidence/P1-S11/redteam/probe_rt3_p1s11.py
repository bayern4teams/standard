"""P1-S11 red team ROUND 3 probes (evidence/P1-S11/REDTEAM.md, Round 3).

Part A — byte-level re-checks of the round-1/round-2 S11 findings (RT-2, RT-3, RT-9, RT-10,
RT-13), reproductions copied from `evidence/P1-S09/redteam/rt2_probes/probe_rt2_rt3.py`.
Part B — new probes on the round-2 fixes' regions (undo key_names from history, the
`not_history` exclusion, the row-key guard at confirm and at apply, the resumed-batch kind).

To re-run: copy `conftest_probe.py` as `conftest.py` and this file as
`test_probe_rt3_p1s11.py` into `tests/probe_rt3s11/`, then
`PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest -q -p no:randomly -s tests/probe_rt3s11`
under `flock /tmp/std-heavy-2.lock`. Raw lines are the `PROBE` prints.
"""
from __future__ import annotations

import random
from pathlib import Path

import psycopg
import pytest
from p1_s04_world import action_confirm_args, action_text, out, owner_run
from p1_s09_world import apply, connect, new_event, norm, work_rows, MAPPING_SQL
from p1_s10_world import batches, table_hash, undo
from p1_s11_world import EMPTY_CONTEXT, Unit, english, entities, exact, source_rows, spellings, world
from support.containers import PgServer, WorkDb


def say(msg: str) -> None:
    print("PROBE " + msg, flush=True)


def last(printed: str) -> str:
    lines = printed.strip().splitlines()
    return lines[-1][:200] if lines else ""


def set_key(work: WorkDb, binding_id: int, key: list[str]) -> None:
    with psycopg.connect(work.admin_url(), autocommit=True) as c:
        c.execute("UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s", [key, binding_id])


def late_mapping(work: WorkDb, binding_id: int, value_id: int, raw: str, entity: int) -> None:
    ev = new_event(work, binding_id)
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        conn.execute("INSERT INTO work.observed_value (value_id, binding_id, norm_value, context, context_hash, display_value, occurrences) "
                     "OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,'{}'::jsonb,%s,%s,1)", [value_id, binding_id, norm(raw), EMPTY_CONTEXT, raw])
        conn.execute("INSERT INTO work.raw_variant (binding_id, raw_value, context_hash, value_id, occurrences) VALUES (%s,%s,%s,%s,1)",
                     [binding_id, raw, EMPTY_CONTEXT, value_id])
        conn.execute(MAPPING_SQL, [value_id, "resolved", entity, "exact", ev, "2026-01-03 00:00:00+00", None])


# ----------------------------------------------------------------- A1: RT-2 (round 1, exact repro)

@pytest.mark.parametrize("key", [["id", "skills"], ["skills", "id"], ["skills"]])
def test_rt2_key_shapes(key, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    with entities(refdb, "skill", [[english("canon a")], [english("canon b")]]) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=5, in_place=False) as w:
            with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
                c.execute("UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s", [key, w.binding_id])
            code, printed = owner_run(w.env, action_confirm_args(w.binding_id, in_place=True), action_text(w.binding_id, in_place=True))
            say(f"RT2 key {key}: confirm --in-place exit {code}: {last(printed)}")
            confirm_refused = code != 0
            with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
                c.execute("UPDATE work.column_action SET in_place_correction = true WHERE binding_id = %s", [w.binding_id])
            before = table_hash(w.db)
            r = apply(w.env, w.binding_id)
            nb = len(work_rows(work_db, "SELECT 1 FROM work.write_batch WHERE binding_id=%s", [w.binding_id]))
            say(f"RT2 key {key}: apply with the flag set by hand exit {r.returncode}, table unchanged {table_hash(w.db) == before}, batches {nb}: {last(out(r))}")
            assert confirm_refused and r.returncode != 0 and table_hash(w.db) == before and nb == 0


# ----------------------------------------------------------------- A2: RT-3 (round 1, round-2 grid)

CASES = {
    "chain3": ([["beta one"], ["gamma one"], ["delta one"], ["x"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "exact", 1), (["gamma one"], "resolved", "exact", 2)]),
    "cycle": ([["beta one"], ["alpha one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "exact", 1)]),
    "same_entity_other_case": ([["ALPHA ONE"]], [(["alpha one", "ALPHA ONE"], "resolved", "exact", 0)]),
    "name_is_needs_review_spelling": ([["beta one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "needs_review", "none", None)]),
    "name_is_alias_spelling_other_entity": ([["beta one"], ["gamma one"]], [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "related", 1)]),
}


@pytest.mark.parametrize("case", list(CASES))
def test_rt3_collisions(case, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    name_sets, spec = CASES[case]
    with entities(refdb, "skill", [[english(n) for n in ns] for ns in name_sets]) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=300) as w:
            before = table_hash(w.db)
            want = {}
            for u in units:
                for raw in u.raws:
                    want[raw] = (u.entity if u.state == "resolved" else None, u.state)

            def wrong() -> list[str]:
                bad = []
                for rid, (val, eid, st, _) in source_rows(w.db).items():
                    o = w.originals[rid]
                    if o is None or o not in want or want[o][1] is None:
                        continue
                    if (eid, st) != (want[o][0], "resolved" if want[o][1] == "resolved" else want[o][1]):
                        bad.append(f"id {rid} loaded {o!r} now {(val, eid, st)} want {want[o]}")
                return bad

            w.apply_ok(chunk_rows=300)
            b1 = wrong()
            snap1 = table_hash(w.db)
            w.apply_ok(chunk_rows=300)
            b2 = wrong()
            idem = table_hash(w.db) == snap1
            first = [x for x in w.batches() if x["kind"] != "undo"][0]
            code, printed = undo(w.env, w.binding_id, first["batch_id"])
            say(f"RT3 {case}: apply1 wrong {len(b1)} {b1[:1]}; apply2 wrong {len(b2)} idempotent {idem}; undo exit {code} restored {table_hash(w.db) == before}: {last(printed)}")
            assert not b1 and not b2 and idem and code == 0 and table_hash(w.db) == before


# ----------------------------------------------------------------- A3: RT-9 (round 2 FAIL repro + grid)

def test_rt9_repro_round2(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """The exact round-2 reproduction (120 rows, per_raw=20, chunk 100)."""
    sets = [[english("canon a")], [english("amb b one"), english("amb b two")]]
    with entities(refdb, "skill", sets) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=20) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=100)
            [b] = [x for x in w.batches()]
            set_key(work_db, w.binding_id, ["id", "note"])
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            left = sum(1 for v in source_rows(w.db).values() if v[0] == "canon a")
            say(f"RT9 repro: undo exit {code}, statuses {st}, rows still holding the written name {left}, table restored {table_hash(w.db) == before}: {last(printed)}")
            assert code == 0 and left == 0 and table_hash(w.db) == before and st == ["undone", "done"]


@pytest.mark.parametrize("before_key,after_key", [
    (["id"], ["id", "note"]), (["id"], ["skills"]), (["id", "note"], ["id"]), (["note", "id"], ["id"]),
])
def test_rt9_grid(before_key, after_key, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    sets = [[english("canon a")], [english("amb b one"), english("amb b two")]]
    with entities(refdb, "skill", sets) as ids:
        units = [exact(["red one", "RED ONE", "  red one "], ids[0]), exact(["green one", "GREEN ONE"], ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=200) as w:
            before = table_hash(w.db)
            if before_key != ["id"]:
                set_key(work_db, w.binding_id, before_key)
            w.apply_ok(chunk_rows=7)
            [b] = w.batches()
            hk = work_rows(work_db, "SELECT DISTINCT jsonb_object_keys(row_key) AS k FROM work.write_history WHERE batch_id=%s", [b["batch_id"]])
            set_key(work_db, w.binding_id, after_key)
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            left = sum(1 for v in source_rows(w.db).values() if v[0] == "canon a")
            say(f"RT9 {before_key}->{after_key} chunk=7: history key names {sorted(r['k'] for r in hk)}; undo exit {code} statuses {st}, written-name rows left {left}, restored {table_hash(w.db) == before}: {last(printed)}")
            assert code == 0 and left == 0 and table_hash(w.db) == before and st == ["undone", "done"]


# ----------------------------------------------------------------- A4: RT-10 (round 2 FAIL repro)

@pytest.mark.parametrize("chunk_rows", [300, 100000])
def test_rt10_same_entity_name_undo(chunk_rows, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    with entities(refdb, "skill", [[english("ALPHA ONE")]]) as ids:
        units = [exact(["alpha one", "ALPHA ONE"], ids[0])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=300) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=chunk_rows)
            [b] = w.batches()
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            with connect(w.db, autocommit=True) as c:
                lower = c.execute("SELECT count(*) FROM public.t WHERE skills='alpha one'").fetchone()[0]
                upper = c.execute("SELECT count(*) FROM public.t WHERE skills='ALPHA ONE'").fetchone()[0]
                withid = c.execute("SELECT count(*) FROM public.t WHERE skills_std_id IS NOT NULL").fetchone()[0]
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            say(f"RT10 chunk={chunk_rows}: undo exit {code}: {last(printed)}; after undo 'alpha one'={lower} (loaded 300) 'ALPHA ONE'={upper} (loaded 300) with ID={withid}, statuses {st}, table restored {table_hash(w.db) == before}")
            assert code == 0 and lower == 300 and upper == 300 and withid == 0 and table_hash(w.db) == before


# ----------------------------------------------------------------- A5: RT-13 (round 2 LIMIT, closure check)

def test_rt13_late_mapping_of_the_name(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """Measured only (carried LIMIT): a mapping that arrives AFTER the apply, for a spelling that
    equals a name written by the batch (a homonym)."""
    with entities(refdb, "skill", [[english("beta one")], [english("gamma one")]]) as ids:
        units = [Unit(["alpha one"], "resolved", "exact", ids[0])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=300, extra=["beta one"]) as w:
            w.apply_ok(chunk_rows=300)
            late_mapping(work_db, w.binding_id, 99, "beta one", ids[1])
            w.apply_ok(chunk_rows=300)
            held = [(v[0], v[1], v[2]) for v in source_rows(w.db).values() if v[0] in ("beta one", "gamma one")]
            from collections import Counter
            say(f"RT13: rows now holding name/mapping texts {dict(Counter(held))} (want 300 x ('beta one', E0, resolved) if the rewrite is blocked)")
            first = [x for x in w.batches() if x["kind"] != "undo"][0]
            code, printed = undo(w.env, w.binding_id, first["batch_id"])
            say(f"RT13: undo of batch 1 exit {code}: {last(printed)}")


# ----------------------------------------------------------------- B1 (new): two batches across a re-key

def test_new_two_inplace_batches_across_rekey(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """Batch 1 writes with key [id]; a DBA re-keys (profile stores [id,note]); a late mapping
    arrives and batch 2 writes with [id,note]. Undo each batch with ITS OWN key shape."""
    sets = [[english("canon a")], [english("amb b one"), english("amb b two")]]
    with entities(refdb, "skill", sets) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=100, extra=["red two"]) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=7)
            set_key(work_db, w.binding_id, ["id", "note"])
            late_mapping(work_db, w.binding_id, 99, "red two", ids[0])
            w.apply_ok(chunk_rows=7)
            bs = [x for x in w.batches() if x["kind"] != "undo"]
            say(f"NEW rekey-two-batches: batches {[(x['batch_id'], x['kind'], x['status']) for x in bs]}, {len(bs) == 2}")
            code2, printed2 = undo(w.env, w.binding_id, bs[1]["batch_id"])  # binding key [id,note], batch-2 history [id,note]
            say(f"NEW rekey-two-batches: undo of batch 2 exit {code2}: {last(printed2)}")
            set_key(work_db, w.binding_id, ["id"])  # profile re-run back to [id]
            code1, printed1 = undo(w.env, w.binding_id, bs[0]["batch_id"])  # batch-1 history [id]
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            say(f"NEW rekey-two-batches: undo of batch 1 (binding key back to [id]) exit {code1}, statuses {st}, table restored {table_hash(w.db) == before}: {last(printed1)}")
            assert code2 == 0 and code1 == 0 and table_hash(w.db) == before


# ----------------------------------------------------------------- B2 (new): RT-10 fix under a composite key

def test_new_same_entity_collision_composite_key(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """The RT-10 layout (name `ALPHA ONE` is also a spelling of the same entity) with row key
    [id,note]: the `not_history` exclusion must join on the composite jsonb key."""
    with entities(refdb, "skill", [[english("ALPHA ONE")]]) as ids:
        units = [exact(["alpha one", "ALPHA ONE"], ids[0])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=250) as w:
            before = table_hash(w.db)
            set_key(work_db, w.binding_id, ["id", "note"])
            w.apply_ok(chunk_rows=7)
            [b] = w.batches()
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            say(f"NEW collision composite key: undo exit {code}, statuses {st}, table restored {table_hash(w.db) == before}: {last(printed)}")
            assert code == 0 and table_hash(w.db) == before and st == ["undone", "done"]


# ----------------------------------------------------------------- B3 (new): RT-9 fix + hand edits

def test_new_rekey_plus_hand_edits(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """Re-key after the apply AND hand-edit/delete some history rows: the undo must restore the
    rest, count exactly my own skipped number, and refuse only when names are left."""
    sets = [[english("canon a")], [english("amb b one"), english("amb b two")]]
    with entities(refdb, "skill", sets) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=20) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=100)
            [b] = w.batches()
            hist = work_rows(work_db, "SELECT (row_key->>'id')::int AS id, old_value, new_value FROM work.write_history WHERE batch_id=%s ORDER BY 1", [b["batch_id"]])
            written = [r for r in hist if r["new_value"] == "canon a"]
            hand, gone = [r["id"] for r in written[:5]], [r["id"] for r in written[5:9]]
            with connect(w.db, autocommit=True) as c:
                c.execute("UPDATE public.t SET skills='hand edit' WHERE id = ANY(%s)", [hand])
                c.execute("DELETE FROM public.t WHERE id = ANY(%s)", [gone])
            set_key(work_db, w.binding_id, ["id", "note"])
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [x["status"] for x in batches(work_db, w.binding_id)]
            rows = source_rows(w.db)
            left_written = [rid for rid in [r["id"] for r in written] if rid in rows and rid not in hand and rows[rid][0] == "canon a"]
            my_skipped = len(hand) + len(gone)  # changed or deleted: neither new nor old value
            say(f"NEW rekey+hand-edits: undo exit {code}, statuses {st}, written-name rows left {len(left_written)}, mine to skip {my_skipped}: {last(printed)}")
            assert code == 0 and not left_written and st == ["undone", "done"]
            import re
            m = re.search(r"(\d+) rows put back, rows skipped: (\d+)", printed)
            assert m and int(m.group(2)) == my_skipped, f"reported skipped != my count {my_skipped}: {printed!r}"


# ----------------------------------------------------------------- B4 (new): key change AFTER confirm, before apply

def test_new_key_change_after_confirm(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """Confirmed --in-place with key [id] (world does it); then the profile re-run stores a row key
    that contains the bound column; apply must refuse BEFORE any write."""
    with entities(refdb, "skill", [[english("canon a")], [english("canon b")]]) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=10) as w:
            before = table_hash(w.db)
            set_key(work_db, w.binding_id, ["id", "skills"])
            r = apply(w.env, w.binding_id)
            nb = len(work_rows(work_db, "SELECT 1 FROM work.write_batch WHERE binding_id=%s", [w.binding_id]))
            say(f"NEW key changed after confirm: apply exit {r.returncode}, batches {nb}, table unchanged {table_hash(w.db) == before}: {last(out(r))}")
            assert r.returncode != 0 and nb == 0 and table_hash(w.db) == before


# ----------------------------------------------------------------- B5 (new): a forged history key shape

def test_new_forged_history_key_shape(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """Measured only. One history row of the batch gets an extra key member by direct SQL (the
    batch's key shape is then mixed; `load_undo` takes the names of one arbitrary row): the undo
    must not silently half-restore."""
    with entities(refdb, "skill", [[english("canon a")]]) as ids:
        units = [exact(spellings("red one"), ids[0])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=20) as w:
            w.apply_ok(chunk_rows=100)
            [b] = w.batches()
            before = table_hash(w.db)
            with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
                try:
                    c.execute("UPDATE work.write_history SET row_key = row_key || '{\"bogus\": 1}'::jsonb "
                              "WHERE batch_id = %s AND ctid = (SELECT min(ctid) FROM work.write_history WHERE batch_id = %s)",
                              [b["batch_id"], b["batch_id"]])
                    forged = True
                except psycopg.Error as e:  # permission denied is itself the answer
                    say(f"NEW forged history: admin UPDATE on work.write_history refused: {str(e).splitlines()[0][:120]}")
                    forged = False
            if forged:
                code, printed = undo(w.env, w.binding_id, b["batch_id"])
                st = [x["status"] for x in batches(work_db, w.binding_id)]
                restored = table_hash(w.db) == before
                say(f"NEW forged history: undo exit {code}, statuses {st}, table unchanged {restored}: {last(printed)}")
                # safe either way means: NOT (exit 0 + partially restored + marked undone)
                assert not (code == 0 and not restored)


# ----------------------------------------------------------------- B6 (new): RT-8 resumed in-place batch

def test_new_rt8_reconfirm_without_inplace(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """RT-8 (round 1, OWNER, code reading only): crash an in-place batch mid-run, re-confirm the
    action WITHOUT --in-place, apply again. Expected at HEAD: the open in-place batch is superseded
    (P3-S07 F2 `batch_is_current`) — the resume does NOT keep writing names."""
    with entities(refdb, "skill", [[english("canon a")], [english("canon b")]]) as ids:
        units = [exact(spellings("red one"), ids[0]), exact(spellings("green one"), ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=40) as w:
            r = apply(w.env, w.binding_id, chunk_rows=20, extra_env={"STD_TEST_CRASH_AFTER_CHUNK": "2"})
            say(f"NEW rt8: crashed apply exit {r.returncode}")
            b1 = [x for x in w.batches()][0]
            say(f"NEW rt8: after crash batch {[(x['batch_id'], x['kind'], x['status']) for x in w.batches()]}")
            code, printed = owner_run(w.env, action_confirm_args(w.binding_id, in_place=False), action_text(w.binding_id, in_place=False))
            say(f"NEW rt8: re-confirm without --in-place exit {code}: {last(printed)}")
            assert code == 0
            r2 = apply(w.env, w.binding_id, chunk_rows=20)
            bs = [(x["batch_id"], x["kind"], x["status"]) for x in w.batches()]
            say(f"NEW rt8: apply after re-confirm exit {r2.returncode}, batches {bs}: {last(out(r2))}")
            names = sum(1 for v in source_rows(w.db).values() if v[0] == "canon a")
            say(f"NEW rt8: rows holding the name {names} (only the first 2 chunks of the old batch may; a resumed in-place write would name the WHOLE table)")
            kinds = [x[1] for x in bs if x[1] != "undo"]
            assert kinds == ["in_place", "id_status"], f"the open in-place batch was resumed as in_place: {bs}"
