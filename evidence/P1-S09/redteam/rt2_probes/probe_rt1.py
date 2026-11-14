"""RT-1 round 2: other shapes of an unmapped part in a multi-value cell."""
from __future__ import annotations

import random
from pathlib import Path

import psycopg
from p1_s09_world import apply, hash_json, mapping_rows, new_event, out
from p1_s10_world import batches, table_hash, undo
from support.containers import PgServer, WorkDb
from test_p1_s09_multi import cells_world

H = hash_json("{}")


def say(msg: str) -> None:
    print("PROBE " + msg, flush=True)


def test_rt1_shapes(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    with cells_world(refdb, src_pg, work_db, tmp_path, rng) as (w, cells, planted):
        part0 = next(iter(c for c in cells if c not in ('[["a"], "b"]',)))  # a normal cell of the world
        import json
        known = json.loads(part0)[0]  # a part with a mapping
        known_id = planted[part0][0][0]
        new_parts = {9990: "half a", 9991: "half b", 9992: "half c", 9993: "half d", 9994: "half e"}
        extra = {  # cell -> (part ids, split)
            '["half a", "half b"]': ([9990, 9991], "ok"),            # all parts unmapped
            json.dumps([known, "half c"]): ([known_id, 9992], "ok"),  # mapped + unmapped
            json.dumps(["half d", known]): ([9993, known_id], "ok"),  # unmapped first
            '["half a", "half a"]': ([9990, 9990], "ok"),            # same unmapped part twice
            '["half e"]': ([9994], "ok"),                             # part with a closed mapping only
            '[]': ([], "ok"),                                         # empty list
            '["half z", "half a"]': ([9990], "unclear"),             # unclear cell that has an unmapped part
        }
        with psycopg.connect(w.work.admin_url(), autocommit=True) as conn:
            for vid, name in new_parts.items():
                conn.execute("INSERT INTO work.observed_value (value_id, binding_id, norm_value, context, context_hash, display_value, occurrences) "
                             "OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,'{}'::jsonb,%s,%s,1)", [vid, w.binding_id, name, H, name])
            ev = new_event(w.work, w.binding_id)
            conn.execute("INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier, ref_fingerprint, event_id, valid_from, valid_to) "
                         "VALUES (9994,'resolved',77,'exact','tier0.alias',0,'p1s09',%s,'2026-01-01','2026-01-02')", [ev])
            for cell, (ids, split) in extra.items():
                conn.execute("INSERT INTO work.raw_cell (binding_id, raw_cell, context_hash, part_value_ids, split_status, occurrences) VALUES (%s,%s,%s,%s,%s,1)",
                             [w.binding_id, cell, H, ids, split])
        with psycopg.connect(w.db.admin_url(w.db.database), autocommit=True) as conn:
            for i, cell in enumerate(extra, 200000):
                conn.execute("INSERT INTO public.t (id, skills) VALUES (%s,%s)", [i, cell])
        before = table_hash(w.db)
        r = apply(w.env, w.binding_id)
        say(f"RT1 apply with {len(extra)} odd cells exit {r.returncode}: {out(r).strip().splitlines()[-1][:160]}")
        assert r.returncode == 0
        with psycopg.connect(w.db.admin_url(w.db.database), autocommit=True) as conn:
            rows = {c: conn.execute("SELECT skills_std_id, skills_std_status FROM public.t WHERE skills=%s LIMIT 1", [c]).fetchone() for c in extra}
        known_state = None
        with psycopg.connect(w.work.admin_url(), autocommit=True) as conn:
            known_state = conn.execute("SELECT state, entity_id FROM work.value_mapping WHERE value_id=%s AND valid_to IS NULL", [known_id]).fetchone()
        want_known = ([known_state[1]] if known_state[0] == "resolved" else [None], ["resolved" if known_state[0] == "resolved" else {"unresolved": "needs_review"}.get(known_state[0], known_state[0])])
        for c, got in rows.items():
            say(f"RT1 cell {c!r}: ids {got[0]} statuses {got[1]}")
        mixed1 = rows[json.dumps([known, "half c"])]
        mixed2 = rows[json.dumps(["half d", known])]
        assert rows['["half a", "half b"]'] == ([None, None], ["needs_review", "needs_review"])
        assert mixed1[0][1] is None and mixed1[1] == [want_known[1][0], "needs_review"] and mixed1[0][0] == want_known[0][0]
        assert mixed2[0][0] is None and mixed2[1] == ["needs_review", want_known[1][0]] and mixed2[0][1] == want_known[0][0]
        assert rows['["half a", "half a"]'] == ([None, None], ["needs_review", "needs_review"])
        assert rows['["half e"]'] == ([None], ["needs_review"])  # closed mapping is not used
        assert rows["[]"] == ([], []) or rows["[]"] == ([], ["needs_review"]), rows["[]"]
        assert rows['["half z", "half a"]'] == ([], ["needs_review"])
        # a mapping arrives later: apply again writes it
        ev = new_event(w.work, w.binding_id)
        with psycopg.connect(w.work.admin_url(), autocommit=True) as conn:
            conn.execute("INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier, ref_fingerprint, event_id, valid_from) "
                         "VALUES (9990,'resolved',88,'exact','tier0.alias',0,'p1s09',%s,'2026-02-01')", [ev])
        r = apply(w.env, w.binding_id)
        with psycopg.connect(w.db.admin_url(w.db.database), autocommit=True) as conn:
            late = conn.execute("SELECT skills_std_id, skills_std_status FROM public.t WHERE skills=%s LIMIT 1", ['["half a", "half b"]']).fetchone()
        say(f"RT1 apply 2 after part 9990 got a mapping: exit {r.returncode}; cell [half a, half b] -> {late}")
        assert r.returncode == 0 and late == ([88, None], ["resolved", "needs_review"])
        # undo of the second batch, then of the first: the table comes back
        bs = [b for b in batches(w.work, w.binding_id) if b["kind"] == "id_status"]
        code2, p2 = undo(w.env, w.binding_id, bs[1]["batch_id"])
        code1, p1 = undo(w.env, w.binding_id, bs[0]["batch_id"])
        say(f"RT1 undo of batch 2 exit {code2}: {p2.strip().splitlines()[-1][:100]}; undo of batch 1 exit {code1}: {p1.strip().splitlines()[-1][:100]}; table restored {table_hash(w.db) == before}")
        assert code2 == 0 and code1 == 0 and table_hash(w.db) == before


def test_rt1_dangling_part(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    """A raw cell that names a part value ID that has no observed_value row (not RT-1's case: measured only)."""
    with cells_world(refdb, src_pg, work_db, tmp_path, rng) as (w, cells, planted):
        with psycopg.connect(w.work.admin_url(), autocommit=True) as conn:
            conn.execute("INSERT INTO work.raw_cell (binding_id, raw_cell, context_hash, part_value_ids, split_status, occurrences) VALUES (%s,%s,%s,%s,'ok',1)",
                         [w.binding_id, '["ghost"]', H, [987654]])
        r = apply(w.env, w.binding_id)
        say(f"RT1 dangling part id (no observed_value row): apply exit {r.returncode}: {out(r).strip().splitlines()[-1][:160]}")
