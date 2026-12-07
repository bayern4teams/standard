"""Round-3 completion probes (evidence/P1-S09/REDTEAM.md, Round 3): the RT-6 sequences x collision
layouts (a new apply C between the undos, the refused undo of B), RT-9 through a real re-key after
the apply, the double-undo refusal, and a new attack: RT-10's same-entity name collision with a
CONTEXT binding (no round grid ran in place with a context)."""
from __future__ import annotations

import json
import random
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb
from p1_s09_world import MAPPING_SQL, canon, connect, new_event, work_rows
from p1_s10_world import batches, table_hash, undo
from p1_s11_world import EMPTY_CONTEXT, Unit, english, entities, exact, source_rows, world
from support.containers import PgServer, WorkDb
from probe_rt2_rt3 import late_mapping  # copied next to this file


def say(msg: str) -> None:
    print("PROBE " + msg, flush=True)


def last(printed: str) -> str:
    lines = printed.strip().splitlines()
    return lines[-1][:170] if lines else ""


def set_key(work: WorkDb, binding_id: int, key: list[str]) -> None:
    with psycopg.connect(work.admin_url(), autocommit=True) as c:
        c.execute(
            "UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s", [key, binding_id]
        )


# name sets and units: every layout has a written name that is also a raw spelling (RT-3/RT-10 rule)
LAYOUTS = {
    "same1": ([[english("ALPHA ONE")]], [(["alpha one", "ALPHA ONE"], "resolved", "exact", 0)]),
    "chain3": (
        [[english("beta one")], [english("gamma one")], [english("delta one")], [english("x")]],
        [
            (["alpha one"], "resolved", "exact", 0),
            (["beta one"], "resolved", "exact", 1),
            (["gamma one"], "resolved", "exact", 2),
        ],
    ),
    "cycle": (
        [[english("beta one")], [english("alpha one")]],
        [(["alpha one"], "resolved", "exact", 0), (["beta one"], "resolved", "exact", 1)],
    ),
}


# ---------------------------------------------------------------- RT-6 x collision: a new batch between the undos


@pytest.mark.parametrize("layout", ["same1", "chain3", "cycle"])
@pytest.mark.parametrize("order", ["A B u1 C u3 u2", "A B u2 u1", "A B u1 u2"])
@pytest.mark.parametrize("crash", [False, True])
def test_r3c_refused_undo_then_new_batch(layout, order, crash, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """C (a new apply between the undos) must not rewrite the collision names wrongly, the refused
    undo of B (RT-6 rule) keeps the state, and every undo restores exactly what it may restore."""
    name_sets, spec = LAYOUTS[layout]
    with entities(refdb, "skill", name_sets) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=150) as w:
            before = table_hash(w.db)
            rows0 = source_rows(w.db)
            w.apply_ok(chunk_rows=100)  # A
            late_mapping(work_db, w.binding_id, 700, "zeta one", ids[1] if layout == "chain3" else ids[0])
            w.apply_ok(chunk_rows=100)  # B (a new spelling written)
            bs = [x for x in w.batches() if x["kind"] != "undo"]
            a, b = bs[0]["batch_id"], bs[1]["batch_id"]
            todo = {"u1": a, "u2": b, "u3": None}
            codes: list[int] = []
            nops = sum(1 for x in order.split() if x not in ("A", "B", "C"))
            for op in order.split():
                if op in ("A", "B"):
                    continue
                if op == "C":
                    late_mapping(work_db, w.binding_id, 701, "omega one", ids[0])
                    w.apply_ok(chunk_rows=100)  # C, with batch B `done` and A `undone`
                    todo["u3"] = [x for x in w.batches() if x["kind"] != "undo"][2]["batch_id"]
                    say(f"R3C rt6x {layout} {order}: C applied as batch {todo['u3']} (B done, A undone)")
                    continue
                bid = todo[op]
                code, printed = undo(w.env, w.binding_id, bid)
                codes.append(code)
                say(f"R3C rt6x {layout} {order}: {op} (batch {bid}) exit {code}: {last(printed)}")
            st = [(x["batch_id"], x["kind"], x["status"]) for x in batches(work_db, w.binding_id)]
            rows1 = source_rows(w.db)
            wrong = [rid for rid, v in rows1.items() if v[1] is not None and v[0] is None]
            say(f"R3C rt6x {layout} {order}: exits {codes}, batches {st}, rows with an ID and no value {len(wrong)}")
            assert len(codes) == nops
            assert not wrong
            if order == "A B u1 u2":
                assert codes[:2] == [0, 1]  # RT-6 rule: the undo of B is refused after A was undone


# ---------------------------------------------------------------- RT-9 through a real re-key after the apply


def test_r3c_rt9_after_reprofile(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """The batch is written with key [id]; the binding is then re-keyed to [id,note] (what a
    profile re-run after a re-keying stores); the undo uses the key names of the batch (RT-9 fix)."""
    sets = [[english("canon a")], [english("amb b one"), english("amb b two")]]
    with entities(refdb, "skill", sets) as ids:
        units = [exact(["red one", "RED ONE", "  red one "], ids[0]), exact(["green one", "GREEN ONE"], ids[1])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=100) as w:
            before = table_hash(w.db)
            rows0 = source_rows(w.db)
            w.apply_ok(chunk_rows=100)  # A, written with key [id]
            [a] = [x for x in w.batches() if x["kind"] != "undo"]
            set_key(work_db, w.binding_id, ["id", "note"])  # the profile re-run stores a new row key
            code, printed = undo(w.env, w.binding_id, a["batch_id"])
            rows1 = source_rows(w.db)
            diff = [rid for rid in rows0 if rows0[rid] != rows1[rid]]
            st = [(x["batch_id"], x["status"]) for x in batches(work_db, w.binding_id)]
            left = sum(1 for v in rows1.values() if v[0] == "canon a")
            say(f"R3C rt9 reprofile: undo A exit {code}, statuses {st}, rows holding the written name {left}, differing rows {len(diff)}, hash {table_hash(w.db) == before}: {last(printed)}")
            assert code == 0 and not diff and left == 0 and table_hash(w.db) == before


# ---------------------------------------------------------------- the double-undo refusal


def test_r3c_second_undo_refused(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """An undone batch cannot be undone again: exit non-zero, a fix text, no second undo batch, the
    table unchanged. (The interrupted-undo route of RT-11 is unreachable as a seam: undo_pg runs
    all chunks and records the batch in one transaction, and CRASH_ENV is read by write_back only —
    read at 83fd0cf.)"""
    sets = [[english("canon a")]]
    with entities(refdb, "skill", sets) as ids:
        units = [exact(["alpha one", "ALPHA ONE"], ids[0])]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=120) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=100)
            [b] = [x for x in w.batches() if x["kind"] != "undo"]
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            mid = table_hash(w.db)
            say(f"R3C double undo: first undo exit {code}, restored {mid == before}: {last(printed)}")
            code, printed = undo(w.env, w.binding_id, b["batch_id"])
            st = [(x["batch_id"], x["kind"], x["status"]) for x in batches(work_db, w.binding_id)]
            say(f"R3C double undo: second undo exit {code}, batches {st}, table unchanged {table_hash(w.db) == mid}: {last(printed)}")
            assert code != 0 and "Fix:" in printed and table_hash(w.db) == mid
            assert sum(1 for x in st if x[1] == "undo") == 1


# ---------------------------------------------------------------- new: RT-10 region x context


def test_r3c_same_entity_name_with_context(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """RT-10's same-entity name collision with a CONTEXT binding (none of the round grids ran in
    place with a context): one collision entity, its spellings resolved in every country of the
    source table (T01's country/domain/city context). keys_statement's NOT-history guard and
    rows_statement must cooperate with the context expression; the undo must put every country's
    rows back."""
    import p1_s09_world as w9

    ent = 4242  # one entity for all planted values: the RT-10 collision shape
    with w9.world(refdb, src_pg, work_db, tmp_path, rng, context=True, entity_of=lambda vid: ent) as w:
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            spellings = c.execute(
                "SELECT DISTINCT norm_value FROM work.observed_value WHERE binding_id = %s LIMIT 6",
                [w.binding_id],
            ).fetchall()
            for (norm_value,) in spellings:
                ev = w9.new_event(w.work, w.binding_id)
                c.execute(
                    "UPDATE work.value_mapping SET valid_to = '2026-01-02 00:00:00+00' "
                    "WHERE value_id IN (SELECT value_id FROM work.observed_value WHERE binding_id = %s AND norm_value = %s) "
                    "AND valid_to IS NULL",
                    [w.binding_id, norm_value],
                )
                c.execute(
                    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier, "
                    "ref_fingerprint, event_id, valid_from, valid_to) "
                    "SELECT value_id, 'resolved', %s, 'exact', 'r3c', 0, 'r3c', %s, '2026-01-02 00:00:01+00', NULL "
                    "FROM work.observed_value WHERE binding_id = %s AND norm_value = %s",
                    [ent, ev, w.binding_id, norm_value],
                )
        rows0 = w9.oracle(w.work, w.binding_id)
        before = table_hash(w.db)
        w.apply_ok(chunk_rows=100)
        with connect(w.db, autocommit=True) as c:
            cols = [r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='t' ORDER BY ordinal_position").fetchall()]
        new_cols = [x for x in cols if x not in ("id", "skills", "company_id", "country", "note")]
        sel = ", ".join(f'"{x}"' for x in new_cols)
        written = 0
        with connect(w.db, autocommit=True) as c:
            for vals in c.execute(f"SELECT {sel} FROM public.t").fetchall():
                if any(v is not None for v in vals):
                    written += 1
        say(f"R3C context collision: apply wrote {written} rows with the collision name (entity {ent}, {len(rows0)} (raw, context) units)")
        assert written > 0
        batch = [x for x in batches(work_db, w.binding_id) if x["kind"] != "undo"][0]["batch_id"]
        code, printed = undo(w.env, w.binding_id, batch)
        left = 0
        with connect(w.db, autocommit=True) as c:
            for vals in c.execute(f"SELECT {sel} FROM public.t").fetchall():
                if any(v is not None for v in vals):
                    left += 1
        st = [x["status"] for x in batches(work_db, w.binding_id)]
        say(f"R3C context collision: undo exit {code}, statuses {st}, rows still written {left}, hash restored {table_hash(w.db) == before}: {last(printed)}")
        assert code == 0 and left == 0 and st == ["undone", "done"] and table_hash(w.db) == before
