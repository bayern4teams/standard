"""RT-5 and RT-7 round 2: a real apply racing an undo (both orders), the ClickHouse lock, the skipped count."""
from __future__ import annotations

import random
import threading
import time
from pathlib import Path

import psycopg
from p1_s09_world import connect, oracle, scalar, work_rows
from p1_s09_world import world as pg_world
from p1_s10_world import batches, table_hash, undo
from p1_s11_world import english, entities, exact, source_rows, spellings, world as ip_world
from p1_s12_world import atomic_rows, ch_world, create_atomic_table, map_content, plant, read_atomic, remap
from support.containers import ChServer, PgServer, WorkDb

LOCK_CLASS = 0x57424B


def say(msg: str) -> None:
    print("PROBE " + msg, flush=True)


def lock_held(work_db: WorkDb, binding_id: int) -> bool:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
        return bool(c.execute("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND classid=%s AND objid=%s AND granted", [LOCK_CLASS, binding_id]).fetchone()[0])


def snap(db: PgServer):
    with connect(db, autocommit=True) as c:
        return c.execute("SELECT id, skills, skills_std_id, skills_std_status FROM public.t ORDER BY id").fetchall()


# ------------------------------------------------------------------ RT-5

def test_rt5_real_apply_blocks_undo_and_back(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    with pg_world(refdb, src_pg, work_db, tmp_path, rng, rows=40000, values=60) as w:
        w.apply_ok(chunk_rows=1000)
        snap_a = snap(w.db)
        [a] = [b for b in w.batches()]
        remap(work_db, w.binding_id)
        res = {}
        t = threading.Thread(target=lambda: res.update(r=w.apply(chunk_rows=100)))
        t.start()
        for _ in range(300):
            if lock_held(work_db, w.binding_id):
                break
            time.sleep(0.2)
        held = lock_held(work_db, w.binding_id)
        code, printed = undo(w.env, w.binding_id, a["batch_id"])
        t.join()
        r = res["r"]
        by_id = {b["batch_id"]: (b["kind"], b["status"]) for b in batches(work_db, w.binding_id)}
        say(f"RT5 pg: apply holds lock while undo starts={held}; undo of A exit {code}: {printed.strip().splitlines()[-1][:150]}; apply B exit {r.returncode}; batches {by_id}")
        assert held and code != 0 and "another" in printed and r.returncode == 0
        assert by_id[a["batch_id"]] == ("id_status", "done") and not any(k == "undo" for k, _ in by_id.values())
        # the table is exactly B's result
        keys = work_rows(work_db, "SELECT k.raw_value AS raw, k.new_entity AS ne FROM work.write_history_key k JOIN work.write_batch b USING (batch_id) WHERE b.batch_id = (SELECT max(batch_id) FROM work.write_batch WHERE binding_id=%s AND kind='id_status')", [w.binding_id])
        want = {k["raw"]: (k["ne"].get("entity_id"), k["ne"]["status"]) for k in keys}
        bad = [r_ for r_ in snap(w.db) if r_[1] is not None and (r_[2], r_[3]) != want[r_[1]]]
        say(f"RT5 pg: rows not equal to batch B's mapping after the race: {len(bad)}")
        assert not bad

        # the other order: an undo of B is running, an apply is started
        [b_batch] = [b for b in w.batches() if b["batch_id"] != a["batch_id"] and b["kind"] != "undo"]
        res2 = {}
        t2 = threading.Thread(target=lambda: res2.update(u=undo(w.env, w.binding_id, b_batch["batch_id"])))
        t2.start()
        for _ in range(300):
            if lock_held(work_db, w.binding_id):
                break
            time.sleep(0.1)
        held2 = lock_held(work_db, w.binding_id)
        r2 = w.apply(chunk_rows=100)
        t2.join()
        code2, printed2 = res2["u"]
        n_apply_batches = len([b for b in w.batches() if b["kind"] == "id_status"])
        say(f"RT5 pg: undo holds lock={held2}; apply during undo exit {r2.returncode} ({(r2.stdout + r2.stderr).strip().splitlines()[-1][:120]}); undo exit {code2}; apply batches {n_apply_batches}; table == state after A: {snap(w.db) == snap_a}")
        assert held2 and r2.returncode != 0 and code2 == 0 and n_apply_batches == 2 and snap(w.db) == snap_a

        # two undos at once (A after B was undone is allowed): the second one must be refused
        res3 = {}
        ts = [threading.Thread(target=lambda i=i: res3.update({i: undo(w.env, w.binding_id, a["batch_id"])})) for i in (1, 2)]
        for th in ts:
            th.start()
        for th in ts:
            th.join()
        codes = sorted(c for c, _ in res3.values())
        undos = [b for b in w.batches() if b["kind"] == "undo"]
        say(f"RT5 pg: two undos of batch A at once: exit codes {codes}; undo batches {len(undos)}; messages {[p.strip().splitlines()[-1][:90] for _, p in res3.values()]}")
        assert codes[0] == 0 and codes[1] != 0 and len(undos) == 2


def test_rt5_clickhouse_lock_and_leftovers(refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    data, groups = atomic_rows(rng, 1500, 30, context=False)
    with ch_world(refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)) as w:
        plant(work_db, w.binding_id, groups)
        oracle(work_db, w.binding_id)
        w.apply_ok()
        after, map_after = read_atomic(w, ""), map_content(w)
        batch = w.batches()[0]["batch_id"]
        conn = psycopg.connect(work_db.admin_url(), autocommit=True)
        got = conn.execute("SELECT pg_try_advisory_lock(%s, %s::int)", [LOCK_CLASS, w.binding_id]).fetchone()[0]
        try:
            code, printed = undo(w.env, w.binding_id, batch)
        finally:
            conn.close()
        unchanged = read_atomic(w, "") == after and map_content(w) == map_after
        say(f"RT5 ch: lock held={got}; undo exit {code}: {printed.strip().splitlines()[-1][:140]}; map and rows unchanged={unchanged}")
        assert got and code != 0 and unchanged
        code, printed = undo(w.env, w.binding_id, batch)  # lock released: it must work now
        say(f"RT5 ch: undo after the lock was released: exit {code}: {printed.strip().splitlines()[-1][:120]}")
        assert code == 0


# ------------------------------------------------------------------ RT-7

def test_rt7_inplace_counts(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    sets = [[english(f"canon {i}")] for i in range(3)] + [[english("amb a"), english("amb b")]]
    with entities(refdb, "skill", sets) as ids:
        bases = ["red", "green", "blue", "pink"]
        units = [exact(spellings(f"{b} one"), e) for b, e in zip(bases, ids, strict=True)]
        names = {f"canon {i}" for i in range(3)}
        with ip_world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=40) as w:
            before_rows = source_rows(w.db)
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=100)
            [batch] = w.batches()
            rows = source_rows(w.db)
            replaced = [rid for rid, r in rows.items() if r[0] in names]
            # (b) an interrupted undo: 50 replaced rows are already back (value, NULL, NULL) -> must not count as skipped
            back = replaced[:50]
            with connect(w.db, autocommit=True) as c:
                for rid in back:
                    c.execute("UPDATE public.t SET skills=%s, skills_std_id=NULL, skills_std_status=NULL WHERE id=%s", [w.originals[rid], rid])
            # (a) hand-changed rows
            hand = replaced[50:57]
            with connect(w.db, autocommit=True) as c:
                for rid in hand:
                    c.execute("UPDATE public.t SET skills='hand edit' WHERE id=%s", [rid])
                # (e) rows deleted since
                gone = replaced[57:61]
                for rid in gone:
                    c.execute("DELETE FROM public.t WHERE id=%s", [rid])
                # (f) a row set back by hand to its old value but keeping the written ID
                fixed = replaced[61:63]
                for rid in fixed:
                    c.execute("UPDATE public.t SET skills=%s WHERE id=%s", [w.originals[rid], rid])
            code, printed = undo(w.env, w.binding_id, batch["batch_id"])
            line = printed.strip().splitlines()[-1]
            say(f"RT7 inplace: manual state: 50 already put back, 7 hand-changed, 4 deleted, 2 set back by hand (ID kept); undo exit {code}: {line}")
            # expected skipped by my own count: hand-changed 7 + deleted 4 = 11; the 2 hand-reset and the 50 put back are not skipped
            import re
            m = re.search(r"(\d+) rows put back, rows skipped: (\d+)", line)
            after = source_rows(w.db)
            left_names = [rid for rid, r in after.items() if r[0] in names]
            id_kept = [rid for rid in fixed if after[rid][1] is not None]
            say(f"RT7 inplace: reported {m.groups() if m else None}; rows still holding a written name {len(left_names)}; hand-reset rows still holding a written ID {len(id_kept)} of {len(fixed)}")
            assert code == 0 and m and int(m.group(2)) == 11, (code, line)
            # (c) crash before the bookkeeping: the batch is `done` again, everything restorable was put back, 7 rows hold the hand edit
            with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
                c.execute("UPDATE work.write_batch SET status='done' WHERE batch_id=%s", [batch["batch_id"]])
            code, printed = undo(w.env, w.binding_id, batch["batch_id"])
            say(f"RT7 inplace: rerun after a crash before the bookkeeping: exit {code}: {printed.strip().splitlines()[-1][:230]}")


def test_rt7_id_status_counts(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    with pg_world(refdb, src_pg, work_db, tmp_path, rng, rows=6000, values=40) as w:
        w.apply_ok(chunk_rows=500)
        [batch] = w.batches()
        rows = snap(w.db)
        written = [r for r in rows if r[2] is not None]
        back, hand = written[:100], written[100:111]
        with connect(w.db, autocommit=True) as c:
            for r in back:  # an interrupted undo had put these back
                c.execute("UPDATE public.t SET skills_std_id=NULL, skills_std_status=NULL WHERE id=%s", [r[0]])
            for r in hand:
                c.execute("UPDATE public.t SET skills_std_id=123456789 WHERE id=%s", [r[0]])
        code, printed = undo(w.env, w.binding_id, batch["batch_id"])
        line = printed.strip().splitlines()[-1]
        say(f"RT7 id_status: 100 already put back, 11 hand-changed; undo exit {code}: {line}")
        import re
        m = re.search(r"(\d+) rows put back, rows skipped: (\d+)", line)
        assert code == 0 and m and int(m.group(2)) == 11
