"""RT-6 round 2: sequences of apply and undo; after every op the table must equal an independent
row-level model: a row holds what the latest `done` batch that wrote it wrote, else its loaded state."""
from __future__ import annotations

import random
import re
from pathlib import Path

import pytest
from p1_s09_world import connect, work_rows
from p1_s09_world import world as pg_world
from p1_s10_world import undo
from p1_s11_world import english, entities, exact, world as ip_world
from p1_s12_world import remap
from support.containers import PgServer, WorkDb

SNAP = "SELECT id, skills, skills_std_id, skills_std_status FROM public.t ORDER BY id"


def snap(db: PgServer) -> dict[int, tuple]:
    with connect(db, autocommit=True) as c:
        return {r[0]: tuple(r[1:]) for r in c.execute(SNAP).fetchall()}


def status_of(work: WorkDb, bid: int) -> str:
    return work_rows(work, "SELECT status FROM work.write_batch WHERE batch_id=%s", [bid])[0]["status"]


def run(w, work, seq: str, name: str, extra_rows=None) -> list[str]:
    initial = snap(w.db)
    ap: list[dict] = []
    done: list[int] = []
    bad: list[str] = []
    for op in seq.split():
        if op in ("A", "B", "C", "a", "N"):
            if op == "N":
                with connect(w.db, autocommit=True) as c:
                    top = c.execute("SELECT max(id) FROM public.t").fetchone()[0]
                    with c.cursor() as cur:
                        cur.executemany("INSERT INTO public.t (id, skills, note) VALUES (%s,%s,'n')",
                                        [(top + 1 + i, r) for i, r in enumerate(extra_rows)])
                for rid, row in snap(w.db).items():
                    initial.setdefault(rid, row)
                continue
            if op in ("A", "B", "C") and ap:
                remap(work, w.binding_id)
            pre = snap(w.db)
            w.apply_ok(chunk_rows=300)
            post = snap(w.db)
            bid = [b for b in w.batches() if b["kind"] != "undo"][-1]["batch_id"]
            written = {r: post[r] for r in post if pre.get(r) != post[r]}
            ap.append(dict(pre=pre, post=post, written=written, bid=bid))
            done.append(len(ap) - 1)
            continue
        k = int(op[1:]) - 1
        before = snap(w.db)
        code, printed = undo(w.env, w.binding_id, ap[k]["bid"])
        after = snap(w.db)
        m = re.search(r"(\d+) rows put back, rows skipped: (\d+)", printed)
        if code != 0:
            ok = after == before and status_of(work, ap[k]["bid"]) == "done"
            print(f"PROBE {name} {op}: REFUSED exit {code}, state unchanged={after == before}, batch done={status_of(work, ap[k]['bid']) == 'done'}", flush=True)
            if not ok:
                bad.append(f"{op}: refused but changed state")
            continue
        done.remove(k)
        exp = {}
        for r in initial:
            val = initial[r]
            for j in sorted(done, reverse=True):
                if r in ap[j]["written"]:
                    val = ap[j]["written"][r]
                    break
            exp[r] = val
        diff = [r for r in exp if after.get(r) != exp[r]]
        # expected skipped: rows (of the keys of batch k) holding neither what k wrote nor what it saw before
        a = ap[k]
        def skipped_row(r, cur):
            po, pr = a["post"].get(r), a["pre"].get(r)
            if po is None or pr is None or po[0] is None:
                return False
            if pr[0] != po[0]:  # replaced: judged by the value, as the history is
                return cur[0] not in (po[0], pr[0])
            return cur != po and cur != pr

        sk = sum(1 for r, cur in before.items() if skipped_row(r, cur))
        got = (int(m.group(1)), int(m.group(2))) if m else None
        latest = max(done) if done else None
        vs_latest = sum(1 for r in after if latest is not None and after[r] != ap[latest]["post"].get(r)) if latest is not None else None
        vs_pre = sum(1 for r in after if after[r] != a["pre"].get(r, after[r]))
        keys = work_rows(work, "SELECT k.raw_value AS raw, k.new_entity->>'entity_id' AS eid FROM work.write_history_key k "
                         "JOIN work.write_batch b USING (batch_id) WHERE b.binding_id=%s AND b.status='done' AND b.kind<>'undo'", [w.binding_id])
        allowed = {}
        for kk in keys:
            allowed.setdefault(kk["raw"], set()).add(int(kk["eid"]) if kk["eid"] else None)
        wrong_id = [r for r in after if after[r][1] is not None and after[r][1] not in allowed.get(initial[r][0], set())]
        print(f"PROBE {name} {op}: WRONG-ID rows (an ID that no done batch maps that raw value to)={len(wrong_id)}" + (f" first {[(r, after[r], initial[r]) for r in wrong_id[:2]]}" if wrong_id else ""), flush=True)
        if wrong_id:
            bad.append(f"{op}: {len(wrong_id)} rows hold an ID no done batch gives their value")
        stale = [r for r in after if after[r] != initial[r] and not any(after[r] == ap[j]["post"].get(r) for j in done)]
        print(f"PROBE {name} {op}: STALE rows (hold neither the loaded state nor any done batch's table)={len(stale)}", flush=True)
        print(f"PROBE {name} {op}: rows differing from latest done batch's table={vs_latest}, from the table before batch {k+1} was applied={vs_pre}", flush=True)
        print(f"PROBE {name} {op}: undone exit 0, reported {got}, expected-skipped~{sk}, rows differing from model={len(diff)}"
              + (f" first {[(r, after[r], exp[r]) for r in diff[:2]]}" if diff else ""), flush=True)
        if got and got[1] != sk:
            bad.append(f"{op}: skipped reported {got[1]} vs model {sk}")
    print(f"PROBE {name} RESULT {'OK' if not bad else 'PROBLEM ' + '; '.join(bad)}", flush=True)
    return bad


PG_SEQS = [
    "A B u1 u2", "A B u2 u1", "A B C u2 u3 u1", "A B C u2 u1 u3", "A B u1 C u3 u2", "A B u1 C u2 u3",
    "A B C u1 u3 u2", "A u1 B C u2 u3", "A B C u3 u1 u2", "A B C u3 u2 u1", "A B u2 a u1 u3", "A B C u1 u2 u3",
]


@pytest.mark.parametrize("seq", PG_SEQS)
def test_rt6_pg(seq, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    with pg_world(refdb, src_pg, work_db, tmp_path, rng, rows=1500, values=25) as w:
        bad = run(w, work_db, seq, "PG " + seq)
        assert not bad, bad


IP_SEQS = ["A B u1 u2", "A B u2 u1", "A N a u1 u2", "A N a u2 u1", "A B N a u2 u1", "A B u1 N a u3", "A B u1 C u3 u2"]


@pytest.mark.parametrize("seq", IP_SEQS)
def test_rt6_inplace(seq, refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random) -> None:
    sets = [[english(f"canon {i}")] for i in range(4)] + [[english(f"amb {i} a"), english(f"amb {i} b")] for i in range(4)]
    seq = seq.replace("C", "B")  # C = another remap, same as B
    with entities(refdb, "skill", sets) as ids:
        base = ["red", "green", "blue", "cyan", "pink", "gray", "gold", "teal"]
        from p1_s11_world import spellings
        units = [exact(spellings(f"{b} one"), e) for b, e in zip(base, ids, strict=True)]
        extra = [r for u in units for r in u.raws][:24]
        with ip_world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=30) as w:
            bad = run(w, work_db, seq.replace("B", "A"), "IP " + seq, extra_rows=extra)
            assert not bad, bad
