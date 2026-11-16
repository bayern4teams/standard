"""Red-team probes of P2-S07 review queue, round 2 (fix commits f085b2f / 1a31a6d). Not a contract
test. Run by path on the server: `pytest -q -p no:randomly -n 0 -s evidence/P2-S07/redteam/test_rt2_p2s07.py`.
Each probe prints `RT2 <id> PASS|FAIL|INFO <detail>`. Real Postgres, real Argilla, real `std`.
Helpers come from the round-1 probe file (same folder)."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psycopg
import pytest

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent)]
import test_rt_p2s07 as r1  # noqa: E402  (helpers only: no test_ name is imported)
from p2_s07_world import (  # noqa: E402
    plant_candidates,
    plant_entity,
    push,
    review_answer,
    submit,
    ref_rows,
    events_of,
)
from support.cli import REPO, child_env  # noqa: E402
from support.containers import (  # noqa: E402, F401
    PgServer,
    WorkDb,
    argilla,
    refdb,
    src_pg,
    work_db,
)


def emit(rt: str, verdict: str, text: str = "") -> None:
    print(f"RT2 {rt} {verdict} {text}", flush=True)


def chk(rt: str, ok: bool, text: str = "") -> None:
    emit(rt, "PASS" if ok else "FAIL", text)


def start_pull(w: Any, kind: str) -> subprocess.Popen[str]:
    cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", "review", "pull", "--type", kind]
    return subprocess.Popen(
        cmd, cwd=w.env.parent, env=child_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )


def key_of(kind: str) -> str:
    return f"std.review.pull:std_review_{kind}"


def advisory(w: Any) -> list[dict[str, Any]]:
    return w.rows(
        "SELECT pid, granted, objid, objsubid FROM pg_locks WHERE locktype='advisory' "
        "AND database = (SELECT oid FROM pg_database WHERE datname = current_database()) "
        "ORDER BY granted DESC, pid"
    )


def setup_values(w: Any, rest: Any, etype: str, n_new: int, n_old: int) -> dict[str, list[int]]:
    tag = w.prefix
    news = [f"{tag} n{i}" for i in range(n_new)]
    olds = [f"{tag} o{i}" for i in range(n_old)]
    r1.add_rows(w, [(v, "DE") for v in (*news, *olds)])
    nv = [r1.vids_for(w, v)[0] for v in news]
    ov = [r1.vids_for(w, v)[0] for v in olds]
    ent = {vid: plant_entity(w, etype, f"{tag} ent{i}") for i, vid in enumerate(ov)}
    for vid, e in ent.items():
        plant_candidates(w, vid, [e])
    push(w, etype)
    rev = rest.new_user()
    for vid in nv:
        submit(rest, rev, r1.record_of(w, rest, etype, vid), review_answer("new_entity"))
    for vid, e in ent.items():
        r1.choose(w, rest, rev, etype, vid, e)
    return {"new": nv, "old": ov}


# ------------------------------------------------------------------ L1 lock behaviour


def test_rt2_lock_blocks_and_releases(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "skill"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        g = setup_values(w, rest, etype, 2, 2)
        allv = g["new"] + g["old"]
        # a collision check of every real dataset key (types of match_policy + suggestion datasets)
        kinds = [r["entity_type"] for r in w.rows("SELECT entity_type FROM work.match_policy")]
        keys = [key_of(k) for k in kinds] + ["std.review.pull:std_relation_suggest",
                                            "std.review.pull:std_merge_suggest",
                                            "std.events.apply", "std.migrate", "std.run"]
        hs = w.rows("SELECT k, hashtext(k) AS h FROM unnest(%s::text[]) AS k", [keys])
        dup = len({r["h"] for r in hs}) != len(hs)
        chk("L1a hashtext of all real dataset keys and the other single-key locks are distinct",
            not dup, f"{len(hs)} keys")
        # a real collision exists in the key space (birthday): two --type values, one lock
        col = w.rows(
            "SELECT hashtext('std.review.pull:std_review_t'||i) AS h, min(i) AS a, max(i) AS b "
            "FROM generate_series(1,400000) i GROUP BY 1 HAVING count(*)>1 LIMIT 1"
        )
        emit("L1b collision of two --type names (liveness only)", "INFO", str(col))
        holder = psycopg.connect(work_db.admin_url(), autocommit=True)
        holder.execute("SELECT pg_advisory_lock(hashtext(%s))", [key_of(etype)])
        p = start_pull(w, etype)
        time.sleep(12)
        waiting = [x for x in advisory(w) if not x["granted"]]
        out_alive = p.poll() is None
        chk("L1c second pull blocks while the lock is held (no timeout, no message)",
            out_alive and len(waiting) == 1, f"alive={out_alive} waiting={waiting}")
        t0 = time.time()
        other = r1.pull(w, "language")
        emit("L1d another dataset's pull is not blocked", "PASS" if time.time() - t0 < 60 and other.returncode == 0 else "FAIL",
             f"{time.time()-t0:.1f}s rc={other.returncode} {r1.tail(other, 120)}")
        if col:
            c = col[0]
            holder.execute("SELECT pg_advisory_unlock_all()")
            holder.execute("SELECT pg_advisory_lock(hashtext(%s))", [key_of(f"t{c['a']}")])
            q = start_pull(w, f"t{c['b']}")
            time.sleep(10)
            blocked = q.poll() is None
            emit("L1f collision t%s/t%s: pull of an unrelated type blocked by the other's lock" % (c["a"], c["b"]), "INFO", f"blocked={blocked}")
            os.killpg(q.pid, signal.SIGKILL)
            holder.execute("SELECT pg_advisory_unlock_all()")
            holder.execute("SELECT pg_advisory_lock(hashtext(%s))", [key_of(etype)])
        holder.execute("SELECT pg_advisory_unlock_all()")
        holder.close()
        try:
            out, _ = p.communicate(timeout=240)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            out = "TIMEOUT"
        emit("L1g blocked pull after release", "INFO", f"rc={p.returncode} {out.strip()[-300:]!r}")
        r1.apply_events(w)
        per = {v: r1.n_events(w, "action='review.approve' AND subject_id=%s", [str(v)]) for v in allv}
        chk("L1h after release: exactly one review.approve per value", all(c == 1 for c in per.values()), str(per))
        left = advisory(w)
        chk("L1i no advisory lock left after the pull exits", not left, str(left))


# ------------------------------------------------------------------ L2 kill mid-chunk


def test_rt2_kill_mid_pull(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "skill"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        g = setup_values(w, rest, etype, 14, 8)
        allv = g["new"] + g["old"]
        p = start_pull(w, etype)
        killed_at = None
        for _ in range(4000):
            n = r1.n_events(w, "action='review.approve'")
            held = [x for x in advisory(w) if x["granted"]]
            if 3 <= n < len(allv):
                killed_at = (n, held)
                os.killpg(p.pid, signal.SIGKILL)
                break
            if p.poll() is not None:
                break
            time.sleep(0.02)
        p.wait()
        emit("L2a SIGKILL during pull", "INFO", f"killed at approve-events={killed_at and killed_at[0]} held={killed_at and len(killed_at[1])} rc={p.returncode}")
        left = []
        for _ in range(60):
            left = advisory(w)
            if not left:
                break
            time.sleep(0.5)
        chk("L2b lock released after SIGKILL of the pull", not left, str(left))
        t0 = time.time()
        r = r1.pull(w, etype)
        emit("L2c pull after the crash", "INFO", f"{time.time()-t0:.1f}s rc={r.returncode} {r1.tail(r, 200)}")
        r1.apply_events(w)
        per = {v: r1.n_events(w, "action='review.approve' AND subject_id=%s", [str(v)]) for v in allv}
        chk("L2d after crash + re-pull: one review.approve per value", all(c == 1 for c in per.values()) and killed_at is not None, f"killed={killed_at is not None} {sorted(set(per.values()))}")
        chk("L2e entity.propose == new_entity answers", len(events_of(w, "entity.propose")) == len(g["new"]), str(len(events_of(w, "entity.propose"))))
        cur = w.rows("SELECT count(*) AS n FROM work.value_mapping WHERE valid_to IS NULL AND value_id = ANY(%s)", [allv])
        chk("L2f one current mapping per value", cur[0]["n"] == len(allv), str(cur))
        items = w.rows("SELECT status, count(*) AS n FROM work.review_item GROUP BY 1")
        emit("L2g review_item states", "INFO", str(items))


# ------------------------------------------------------------------ L3 pull || push


def test_rt2_pull_and_push_together(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "skill"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        g = setup_values(w, rest, etype, 4, 4)
        allv = g["new"] + g["old"]
        tag = w.prefix
        r1.add_rows(w, [(f"{tag} late{i}", "DE") for i in range(5)])
        with ThreadPoolExecutor(2) as ex:
            f1 = ex.submit(r1.pull, w, etype)
            f2 = ex.submit(r1.push_cli, w, etype)
            a, b = f1.result(), f2.result()
        emit("L3a pull || push", "INFO", f"pull rc={a.returncode} {r1.tail(a, 150)} | push rc={b.returncode} {r1.tail(b, 150)}")
        r1.apply_events(w)
        per = {v: r1.n_events(w, "action='review.approve' AND subject_id=%s", [str(v)]) for v in allv}
        chk("L3b one review.approve per answered value", all(c == 1 for c in per.values()), str(per))
        dups = w.rows("SELECT value_id, count(*) AS n FROM work.review_item WHERE status='open' GROUP BY 1 HAVING count(*)>1")
        chk("L3c no value has two open items", not dups, str(dups))
        st = w.rows("SELECT status, count(*) AS n FROM work.review_item GROUP BY 1")
        emit("L3d review_item states", "INFO", str(st))
        resolved_open = w.rows(
            "SELECT i.value_id FROM work.review_item i JOIN work.value_mapping m USING (value_id) "
            "WHERE i.status='open' AND m.valid_to IS NULL AND m.state='resolved'"
        )
        chk("L3e no open item for an already resolved value", not resolved_open, str(resolved_open))


# ------------------------------------------------------------------ N one-line names


def test_rt2_one_line_names(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "field_of_study"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        base = plant_entity(w, etype, f"{tag} dup")
        cases = {
            "ctl_only": "\x01\x02",
            "ctl_mixed": f"{tag} d\x01up",  # name "tag dup" == the name of an existing entity
            "nbsp": f"{tag} nb sp",
            "u2028": f"{tag} ls sp",
            "nel": f"{tag} nel\u0085sp",
            "bidi": f"{tag} bi‮di",
            "long": f"{tag} " + "x" * 3000,
            "vt": f"{tag} vt\x0bff",
            "esc": f"{tag} es\x1bc",
        }
        r1.add_rows(w, [(v, "DE") for v in cases.values()])
        vids = {}
        for k, v in cases.items():
            ids = r1.vids_for(w, v)
            vids[k] = ids[0] if ids else None
        emit("N0 observed", "INFO", str({k: (v is not None) for k, v in vids.items()}))
        push(w, etype)
        rev = rest.new_user()
        for k, vid in vids.items():
            if vid is None:
                continue
            try:
                submit(rest, rev, r1.record_of(w, rest, etype, vid), review_answer("new_entity"))
            except Exception as exc:  # noqa: BLE001
                emit(f"N1 {k} not pushed/submittable", "INFO", repr(exc)[:200])
                vids[k] = None
        r = r1.pull(w, etype)
        emit("N2 pull", "INFO", f"rc={r.returncode} {r1.tail(r, 500)}")
        a = r1.apply_events(w)
        chk("N3 events apply rc 0", a.returncode == 0, r1.tail(a, 300))
        new = {}
        for k, vid in vids.items():
            if vid is None:
                continue
            st = r1.mapping(w, vid)
            eid = st[1]
            rows = ref_rows(w, "SELECT name, norm_name FROM ref.entity_name WHERE entity_id=%s AND valid_to IS NULL", [eid]) if eid else []
            new[k] = eid
            emit(f"N4 {k}", "INFO", f"mapping={st[:2]} names={[(x['name'][:40], x['norm_name'][:40]) for x in rows]}")
            if rows:
                nm = rows[0]["name"]
                chk(f"N5 {k}: name non-empty, one line, no Cc", bool(nm.strip()) and nm == " ".join(nm.split()) and all(ord(c) >= 32 and not (0x7f <= ord(c) < 0xa0) for c in nm), repr(nm[:60]))
        r1.add_rows(w, [(f"{tag} victim", "DE")])
        victim = r1.vids_for(w, f"{tag} victim")[0]
        ids = [e for e in new.values() if e] + [base]
        plant_candidates(w, victim, ids[:20])
        r = r1.push_cli(w, etype)
        chk("N6 later push with all new entities as candidates", r.returncode == 0, f"rc={r.returncode} {r1.tail(r, 400)}")
        # a reference-data name with other line separators (the push check refuses only \n and \r)
        for sep, label in ((" ", "u2028"), ("\x85", "nel"), ("\x0b", "vt")):
            e = plant_entity(w, etype, f"{tag} ref{label}{sep}x")
            v = f"{tag} refv{label}"
            r1.add_rows(w, [(v, "DE")])
            vid = r1.vids_for(w, v)[0]
            plant_candidates(w, vid, [e])
            rr = r1.push_cli(w, etype)
            emit(f"N7 planted ref name with {label} as candidate", "INFO", f"rc={rr.returncode} {r1.tail(rr, 200)}")
        e = plant_entity(w, etype, f"{tag} refnl\nx")
        v = f"{tag} refv_nl"
        r1.add_rows(w, [(v, "DE")])
        vid = r1.vids_for(w, v)[0]
        plant_candidates(w, vid, [e])
        rr = r1.push_cli(w, etype)
        chk("N8 planted reference name with a line break does not fail the push (F2b, round-1 RT-6h)", rr.returncode == 0, f"rc={rr.returncode} {r1.tail(rr, 300)}")


# ------------------------------------------------------------------ A alias blocked path


def test_rt2_alias_blocked(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "industry"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        t3 = f"{tag} tri"
        r1.add_rows(w, [(t3, "DE"), (t3, "FR"), (t3, "ES")])
        ids = r1.vids_for(w, t3)
        ents = [plant_entity(w, etype, f"{tag} e{i}") for i in range(3)]
        for v, e in zip(ids, ents, strict=True):
            plant_candidates(w, v, [e])
        push(w, etype)
        rev = rest.new_user()
        for v, e in zip(ids, ents, strict=True):
            r1.choose(w, rest, rev, etype, v, e, scope="global")
            time.sleep(1.1)
        r = r1.pull(w, etype)
        emit("A1a three twins pull", "INFO", f"rc={r.returncode} {r1.tail(r, 400)}")
        r1.apply_events(w)
        rows = ref_rows(w, "SELECT entity_id, scope_binding_id FROM ref.entity_name WHERE norm_name=%s AND name_type='alias' AND valid_to IS NULL ORDER BY entity_id", [t3])
        glob = [x for x in rows if x["scope_binding_id"] is None]
        scoped = [x for x in rows if x["scope_binding_id"] == w.binding_id]
        chk("A1b three twins: exactly one global, two scoped to the binding", len(rows) == 3 and len(glob) == 1 and len(scoped) == 2, str(rows))
        notes = [ev for ev in events_of(w, "review.approve") if "global" in str(ev["evidence"]) and "result" in (ev["evidence"] or {})]
        chk("A1c the two blocked ones carry the message in review.approve evidence", len(notes) == 2, str([ (n["subject_id"], (n["evidence"] or {}).get("result")) for n in notes]))
        n0 = r1.n_events(w, "TRUE")
        r1.pull(w, etype)
        r1.apply_events(w)
        chk("A1d idempotent re-pull adds no event", r1.n_events(w, "TRUE") == n0, f"{n0}->{r1.n_events(w, 'TRUE')}")
        # alias pending from an earlier pull (not applied) vs a later pull, other value, same text
        t4 = f"{tag} two"
        r1.add_rows(w, [(t4, "DE"), (t4, "FR")])
        d4, f4 = r1.vids_for(w, t4)
        x, y = plant_entity(w, etype, f"{tag} x"), plant_entity(w, etype, f"{tag} y")
        plant_candidates(w, d4, [x])
        plant_candidates(w, f4, [y])
        push(w, etype)
        r1.choose(w, rest, rev, etype, d4, x, scope="global")
        r1.pull(w, etype)  # not applied
        r1.choose(w, rest, rev, etype, f4, y, scope="global")
        r1.pull(w, etype)
        r1.apply_events(w)
        rows = ref_rows(w, "SELECT entity_id, scope_binding_id FROM ref.entity_name WHERE norm_name=%s AND name_type='alias' AND valid_to IS NULL", [t4])
        chk("A2 pending alias.add of an earlier pull blocks a later global", sorted(x["scope_binding_id"] is None for x in rows) == [False, True], str(rows))
        # alias global vs a new_entity of a twin in the same pull (entity.propose is not looked at)
        for order in ("new_first", "alias_first"):
            t5 = f"{tag} mix {order}"
            r1.add_rows(w, [(t5, "DE"), (t5, "FR")])
            d5, f5 = r1.vids_for(w, t5)
            z = plant_entity(w, etype, f"{tag} z {order}")
            plant_candidates(w, f5, [z])
            push(w, etype)
            if order == "new_first":
                submit(rest, rev, r1.record_of(w, rest, etype, d5), review_answer("new_entity"))
                time.sleep(1.1)
                r1.choose(w, rest, rev, etype, f5, z, scope="global")
            else:
                r1.choose(w, rest, rev, etype, f5, z, scope="global")
                time.sleep(1.1)
                submit(rest, rev, r1.record_of(w, rest, etype, d5), review_answer("new_entity"))
            r = r1.pull(w, etype)
            r1.apply_events(w)
            names = ref_rows(w, "SELECT entity_id, name_type, scope_binding_id FROM ref.entity_name WHERE norm_name=%s AND trusted AND valid_to IS NULL", [t5])
            owners = {x["entity_id"] for x in names if x["scope_binding_id"] is None}
            chk(f"A3 {order}: a global name has one owner (new entity vs global alias of one pull)", len(owners) <= 1, f"rc={r.returncode} {names}")


# ------------------------------------------------------------------ E other_entity_id


def test_rt2_other_entity_digits(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "language"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        names = ["ok", "arabic", "fullw", "plus", "lead", "space", "nl", "zeros", "long30", "sup", "empty", "minus", "ugr", "good"]
        r1.add_rows(w, [(f"{tag} {n}", "DE") for n in names])
        vid = {n: r1.vids_for(w, f"{tag} {n}")[0] for n in names}
        ent = {n: plant_entity(w, etype, f"{tag} ent {n}") for n in names}
        for n in names:
            plant_candidates(w, vid[n], [ent[n]])
        push(w, etype)

        def conv(e: int, table: str) -> str:
            return "".join(table[int(c)] for c in str(e))

        forms = {
            "ok": lambda e: str(e),
            "arabic": lambda e: conv(e, "٠١٢٣٤٥٦٧٨٩"),
            "fullw": lambda e: conv(e, "０１２３４５６７８９"),
            "plus": lambda e: f"+{e}",
            "lead": lambda e: f"0{e}",
            "space": lambda e: f" {e} ",
            "nl": lambda e: f"{e}\n",
            "zeros": lambda e: f"000{e}",
            "long30": lambda e: "9" * 30,
            "sup": lambda e: "²",
            "empty": lambda e: "",
            "minus": lambda e: f"-{e}",
            "ugr": lambda e: f"{e}_0",
        }
        rev = rest.new_user()
        for n, f in forms.items():
            rec = r1.record_of(w, rest, etype, vid[n])
            ans = review_answer("other_entity", other=f(ent[n]) or None)
            try:
                submit(rest, rev, rec, ans)
            except Exception as exc:  # noqa: BLE001
                emit(f"E0 {n} not submittable", "INFO", repr(exc)[:150])
            time.sleep(1.05)
        r1.choose(w, rest, rev, etype, vid["good"], ent["good"])
        r = r1.pull(w, etype)
        out = (r.stdout or "") + (r.stderr or "")
        emit("E1 pull", "INFO", f"rc={r.returncode} {r1.tail(r, 1500)}")
        chk("E2 no Python traceback in the pull output", "Traceback" not in out and "ValueError" not in out, "")
        chk("E3 the later valid response is applied", r1.mapping(w, vid["good"])[0] == "resolved", "")
        for n in forms:
            st = r1.mapping(w, vid[n])
            emit(f"E4 {n}", "INFO", f"mapping={st[:2]} entity_expected={ent[n]} item={r1.item_status(w, vid[n])}")
        ok = {n for n in forms if r1.mapping(w, vid[n])[1] == ent[n]}
        chk("E5 plain digits, leading zeros/spaces/newline resolve to the right entity", {"ok", "lead", "space", "nl", "zeros"} <= ok, str(sorted(ok)))
        chk("E6 non-ASCII, signed, underscored, 30-digit and empty IDs are refused (item open)", all(r1.item_status(w, vid[n]) == "open" for n in ("arabic", "fullw", "plus", "sup", "empty", "minus", "ugr", "long30")), "")
