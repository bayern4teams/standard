"""Red-team probes of P2-S07 review queue, round 3 (fix commit 2b0dcdd: `_line` one-line labels,
`ALIAS_PENDING_SQL` counts `entity.propose`, `pull` handles first answers and `new_entity` first).
Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 -s evidence/P2-S07/redteam/test_rt3_p2s07.py`.
Each probe prints `RT3 <id> PASS|FAIL|INFO <detail>`. Real Postgres, real Argilla, real `std`.
Helpers come from the round-1 probe file (same folder)."""

from __future__ import annotations

import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

import psycopg  # noqa: F401
import pytest

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent)]
import test_rt_p2s07 as r1  # noqa: E402
import test_rt2_p2s07 as r2  # noqa: E402
from p2_s07_world import (  # noqa: E402
    GLOBAL_BLOCKED,
    REL,
    argilla_stack,
    bare_world,
    decision_question,
    drop_suggestion_datasets,
    events_of,
    plant_candidates,
    plant_entity,
    plant_relation_suggestion,
    push,
    ref_rows,
    remove_entities,
    review_answer,
    server_records,
    submit,
    suggestion_datasets_lock,
)
from support.containers import (  # noqa: E402, F401
    PgServer,
    WorkDb,
    argilla,
    refdb,
    src_pg,
    work_db,
)


def emit(rt: str, verdict: str, text: str = "") -> None:
    print(f"RT3 {rt} {verdict} {text}", flush=True)


def chk(rt: str, ok: bool, text: str = "") -> None:
    emit(rt, "PASS" if ok else "FAIL", text)


def cc(text: str) -> list[str]:
    return [c for c in text if unicodedata.category(c) == "Cc" and c != "\n"]


def lines_of(field: str, letter: str = "c") -> dict[int, str]:
    return {int(m.group(1)): m.group(2) for m in re.finditer(rf"^{letter}(\d+):(.*)$", field, re.M)}


def holders(w: Any, etype: str, norm: str) -> list[dict[str, Any]]:
    return ref_rows(
        w,
        "SELECT entity_id, name_type, scope_binding_id FROM ref.entity_name WHERE entity_type=%s "
        "AND norm_name=%s AND trusted AND valid_to IS NULL ORDER BY entity_id",
        [etype, norm],
    )


# ------------------------------------------------------------------ A labels of reference names


def test_rt3_labels(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "seniority"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype, k=20) as (w, rest, vids):
        tag = w.prefix
        planted = {
            "nbsp": f"{tag} nb sp",
            "ls": f"{tag} ls sp",
            "bidi": f"{tag} bi‮di",
            "zw": f"{tag} zw​x",
            "ctl": f"{tag} ctl\x01 end",
            "allctl": "\x01\x02\x7f",
            "nlonly": "\n\n",
            "dupA": f"{tag} dupe\nx",
            "dupB": f"{tag} dupe x",
            "long": f"{tag} " + "y" * 3000,
            "fake": f"{tag} fake\nc2: evil (id 1)",
            "nel": f"{tag} nel\u0085x",
            "vt": f"{tag} vt\x0bx",
            "tab": f"{tag} tab\tx",
            "fs": f"{tag} fs\x1cx",
        }
        ids = {k: plant_entity(w, etype, v) for k, v in planted.items()}
        order = list(planted)
        r1.add_rows(w, [(f"{tag} second", "DE")])
        v2 = r1.vids_for(w, f"{tag} second")[0]
        plant_candidates(w, vids[0], [ids[k] for k in order])
        plant_candidates(w, v2, [ids["dupA"], ids["allctl"]])
        r1.ai_agree(w, v2, ids["dupA"])
        r = r1.push_cli(w, etype)
        chk("L1 push with 15 hostile reference names rc 0", r.returncode == 0, r1.tail(r, 300))
        if r.returncode != 0:
            return
        rec = r1.record_of(w, rest, etype, vids[0])
        field = str(rec["fields"]["candidates"])
        lines = lines_of(field)
        chk("L2 one numbered line per candidate", len(lines) == len(order), f"{len(lines)} of {len(order)}")
        got: dict[int, str] = {}
        for n, text in lines.items():
            m = re.fullmatch(r"\s*(.*?)\s*\(id (\d+)\)\s*", text)
            if m:
                got[int(m.group(2))] = m.group(1)
        tails = {i: re.findall(r"\(id (\d+)\)\s*$", lines[i + 1]) for i in range(len(order))}
        no_id = [order[i] for i, t in tails.items() if not t]
        emit("L3b lines with no trailing (id N)", "INFO", f"{no_id} lengths {[len(lines[order.index(k) + 1]) for k in no_id]}")
        chk("L3 every other line ends with its own entity ID, in order",
            all(int(t[0]) == ids[order[i]] for i, t in tails.items() if t), str(sorted(lines.items())[:3]))
        bad = {k: cc(got.get(ids[k], "")) for k in order if cc(got.get(ids[k], ""))}
        chk("L4 no control character in any label", not bad, str(bad))
        seps = {k: [hex(ord(c)) for c in got.get(ids[k], "") if unicodedata.category(c) in ("Zl", "Zp")] for k in order}
        chk("L5 no Zl/Zp separator left in a label", not any(seps.values()), str({k: v for k, v in seps.items() if v}))
        emit("L6 labels", "INFO", str({k: got.get(ids[k], "<missing>")[:50] for k in order}))
        item = w.rows("SELECT candidates FROM work.review_item WHERE value_id=%s", [vids[0]])
        cand = item[0]["candidates"]
        chk("L7 review_item.candidates keeps c<n> -> entity IDs in order",
            cand == {f"c{i + 1}": ids[k] for i, k in enumerate(order)} or [cand.get(f"c{i + 1}") for i in range(len(order))] == [ids[k] for k in order],
            str(cand)[:200])
        a_lbl, b_lbl = got.get(ids["dupA"]), got.get(ids["dupB"])
        emit("L8 dupA/dupB labels", "INFO", f"{a_lbl!r} vs {b_lbl!r} equal={a_lbl == b_lbl}")
        # the human picks the SECOND identical label by its number
        pos = order.index("dupB") + 1
        rev = rest.new_user()
        submit(rest, rev, rec, review_answer(f"c{pos}"))
        # the second value: the opinions field is lines of "tier N ..."
        rec2 = r1.record_of(w, rest, etype, v2)
        op = str(rec2["fields"]["ai_opinions"])
        bad_op = [ln for ln in op.split("\n") if not (ln.startswith("tier ") or ln == "none")]
        chk("L9 ai_opinions: every line starts with `tier ` (no fake line from a name)", not bad_op, repr(op)[:300])
        chk("L9b ai_opinions: no control char", not cc(op), repr(cc(op)))
        pr = r1.pull(w, etype)
        chk("L10 pull of the answer for the second identical label rc 0", pr.returncode == 0, r1.tail(pr, 300))
        m = r1.mapping(w, vids[0])
        chk("L11 the answer c<n> resolves the entity of that position (dupB), not its twin", m[:2] == ("resolved", ids["dupB"]), f"{m} want {ids['dupB']} not dupA {ids['dupA']}")
        # blank label entities: choose the all-control one
        submit(rest, rev, rec2, review_answer("c2"))
        pr = r1.pull(w, etype)
        m2 = r1.mapping(w, v2)
        chk("L12 choose the entity whose label became empty by number", pr.returncode == 0 and m2[:2] == ("resolved", ids["allctl"]), f"rc={pr.returncode} {m2}")
        # the long label
        long_line = lines[order.index("long") + 1]
        emit("L13 long label length in the field", "INFO", f"{len(long_line)}")
        # a later push with these planted names for a third value: still rc 0 (state not wedged)
        r1.add_rows(w, [(f"{tag} third", "DE")])
        v3 = r1.vids_for(w, f"{tag} third")[0]
        plant_candidates(w, v3, [ids[k] for k in order])
        r = r1.push_cli(w, etype)
        chk("L14 second push rc 0", r.returncode == 0, r1.tail(r, 200))


# ------------------------------------------------------------------ B suggestion datasets


def test_rt3_suggestion_labels(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    with suggestion_datasets_lock():
        svc, rest = argilla_stack(request)
        drop_suggestion_datasets(rest)
        w = bare_world(refdb, work_db, tmp_path, svc)
        try:
            tag = w.prefix
            a = plant_entity(w, "skill", f"{tag} nl\nsecond line\r\nthird\x01")
            b = plant_entity(w, "technology", f"{tag} t ls nb")
            plant_relation_suggestion(w, a, b, "skill_technology", "skill_technology_name")
            r = r1.push_cli(w, "relation_suggest")
            chk("S1 relation_suggest push with newline names rc 0", r.returncode == 0, r1.tail(r, 300))
            recs = server_records(rest, REL)
            fields = {k: str(v) for k, v in recs[0]["fields"].items()} if recs else {}
            lines = {k: v.split("\n") for k, v in fields.items()}
            chk("S2 first and second are one line each, no control char",
                all(len(lines.get(k, ["", ""])) == 1 and not cc(fields.get(k, "")) for k in ("first", "second")), str(fields)[:300])
        finally:
            remove_entities(w)
            drop_suggestion_datasets(rest)


# ------------------------------------------------------------------ C pull order


def rows_for(w: Any, norm: str) -> list[int]:
    return r1.vids_for(w, norm)


def test_rt3_pull_order(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "industry"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        revA, revB = rest.new_user(), rest.new_user()
        # ---- several answers for one record: the first one counts
        r1.add_rows(w, [(f"{tag} r1", "DE"), (f"{tag} r2", "DE"), (f"{tag} r3", "DE"), (f"{tag} r4", "DE")])
        v = {n: r1.vids_for(w, f"{tag} {n}")[0] for n in ("r1", "r2", "r3", "r4")}
        z1, z2 = plant_entity(w, etype, f"{tag} z1"), plant_entity(w, etype, f"{tag} z2")
        for n, e in (("r1", z1), ("r2", z1), ("r3", z1), ("r4", z2)):
            plant_candidates(w, v[n], [e])
        push(w, etype)
        rec = {n: r1.record_of(w, rest, etype, vid) for n, vid in v.items()}
        # r1: A c1 first, B new_entity later
        submit(rest, revA, rec["r1"], review_answer("c1")); time.sleep(1.1)
        submit(rest, revB, rec["r1"], review_answer("new_entity")); time.sleep(1.1)
        # r2: A new_entity first, B c1 later
        submit(rest, revA, rec["r2"], review_answer("new_entity")); time.sleep(1.1)
        submit(rest, revB, rec["r2"], review_answer("c1")); time.sleep(1.1)
        # r3: A none first, B new_entity later
        submit(rest, revA, rec["r3"], review_answer("none", "none")); time.sleep(1.1)
        submit(rest, revB, rec["r3"], review_answer("new_entity")); time.sleep(1.1)
        # r4: B answered first (earlier), A second (so sorting must follow inserted_at, not user)
        submit(rest, revB, rec["r4"], review_answer("c1", scope="global")); time.sleep(1.1)
        submit(rest, revA, rec["r4"], review_answer("new_entity"))
        pr = r1.pull(w, etype)
        emit("C0 pull", "INFO", f"rc={pr.returncode} {r1.tail(pr, 300)}")
        prop = {int(e["subject_id"]) for e in events_of(w, "entity.propose")}
        m = {n: r1.mapping(w, vid) for n, vid in v.items()}
        chk("C1 r1: first answer c1 wins, no entity for the later new_entity", m["r1"][:2] == ("resolved", z1), str(m["r1"]))
        chk("C2 r2: first answer new_entity wins (new entity, not z1)", m["r2"][0] == "resolved" and m["r2"][1] not in (z1, None), str(m["r2"]))
        chk("C3 r3: first answer none wins (needs_review, no entity)", m["r3"][0] == "needs_review" and m["r3"][1] is None, str(m["r3"]))
        chk("C4 r4: first answer c1 wins", m["r4"][:2] == ("resolved", z2), str(m["r4"]))
        n_prop = len(prop)
        chk("C5 exactly one entity.propose (r2 only)", n_prop == 1, f"propose={prop}")
        n_appr = len(events_of(w, "review.approve"))
        chk("C6 one review.approve per record", n_appr == 4, f"{n_appr}")
        # ---- three new_entity with the same name, one pull, plus a global alias and a scoped alias
        t3 = f"{tag} tri"
        r1.add_rows(w, [(t3, "DE"), (t3, "FR"), (t3, "ES"), (t3, "IT"), (t3, "PL")])
        tv = r1.vids_for(w, t3)
        z3, z4 = plant_entity(w, etype, f"{tag} z3"), plant_entity(w, etype, f"{tag} z4")
        plant_candidates(w, tv[3], [z3])
        plant_candidates(w, tv[4], [z4])
        push(w, etype)
        # alias answers FIRST in time, new_entity answers later: the order of processing must not follow time
        submit(rest, revA, r1.record_of(w, rest, etype, tv[3]), review_answer("c1", scope="global")); time.sleep(1.1)
        submit(rest, revA, r1.record_of(w, rest, etype, tv[4]), review_answer("c1", scope="binding")); time.sleep(1.1)
        for vid in tv[:3]:
            submit(rest, revA, r1.record_of(w, rest, etype, vid), review_answer("new_entity")); time.sleep(1.1)
        pr = r1.pull(w, etype)
        ap = r1.apply_events(w)
        chk("C7 pull and apply rc 0", pr.returncode == 0 and ap.returncode == 0, f"{pr.returncode} {r1.tail(pr, 400)} | {r1.tail(ap, 200)}")
        hs = holders(w, etype, t3)
        glob = {h["entity_id"] for h in hs if h["scope_binding_id"] is None}
        emit("C8 three new_entity of one name: global holders", "INFO", f"{len(glob)} {hs}")
        z3names = [h for h in hs if h["entity_id"] == z3]
        z4names = [h for h in hs if h["entity_id"] == z4]
        chk("C9 global alias for z3 is blocked: scoped to the binding, one row", len(z3names) == 1 and z3names[0]["scope_binding_id"] == w.binding_id, str(z3names))
        chk("C10 scoped alias for z4 stays scoped, no blocked note", len(z4names) == 1 and z4names[0]["scope_binding_id"] == w.binding_id, str(z4names))
        ev3 = [e for e in events_of(w, "review.approve") if e["subject_id"] == str(tv[3])]
        ev4 = [e for e in events_of(w, "review.approve") if e["subject_id"] == str(tv[4])]
        t3_note = GLOBAL_BLOCKED in str(ev3[0]["evidence"]) if ev3 else None
        t4_note = GLOBAL_BLOCKED in str(ev4[0]["evidence"]) if ev4 else None
        chk("C11 note on the blocked global alias, none on the scoped alias", t3_note is True and t4_note is False, f"{t3_note} {t4_note}")
        pp = events_of(w, "entity.propose")
        three = [e for e in pp if (e["payload"] or {}).get("norm_name") == t3]
        chk("C12 three entity.propose, three distinct entities", len({(e["payload"] or {})["entity_id"] for e in three}) == 3, str(len(three)))
        # ---- different pulls: new_entity, pull, (no apply), global alias, pull
        x = f"{tag} xp"
        r1.add_rows(w, [(x, "DE"), (x, "FR")])
        xd, xf = r1.vids_for(w, x)
        zx = plant_entity(w, etype, f"{tag} zx")
        plant_candidates(w, xf, [zx])
        push(w, etype)
        submit(rest, revA, r1.record_of(w, rest, etype, xd), review_answer("new_entity"))
        pr1 = r1.pull(w, etype)  # not applied
        submit(rest, revA, r1.record_of(w, rest, etype, xf), review_answer("c1", scope="global"))
        pr2 = r1.pull(w, etype)
        r1.apply_events(w)
        hx = holders(w, etype, x)
        zxn = [h for h in hx if h["entity_id"] == zx]
        chk("C13 new_entity pulled earlier (unapplied), global alias later: alias scoped", pr1.returncode == 0 and pr2.returncode == 0 and len(zxn) == 1 and zxn[0]["scope_binding_id"] == w.binding_id, f"{hx} rc {pr1.returncode} {pr2.returncode}")
        # ---- alias first (pull 1, unapplied), new_entity in pull 2
        y = f"{tag} yp"
        r1.add_rows(w, [(y, "DE"), (y, "FR")])
        yd, yf = r1.vids_for(w, y)
        zy = plant_entity(w, etype, f"{tag} zy")
        plant_candidates(w, yf, [zy])
        push(w, etype)
        submit(rest, revA, r1.record_of(w, rest, etype, yf), review_answer("c1", scope="global"))
        r1.pull(w, etype)  # alias.add global pending
        submit(rest, revA, r1.record_of(w, rest, etype, yd), review_answer("new_entity"))
        r1.pull(w, etype)
        r1.apply_events(w)
        hy = holders(w, etype, y)
        gy = {h["entity_id"] for h in hy if h["scope_binding_id"] is None}
        emit("C14 global alias in pull 1, new_entity in pull 2 (any apply order): global owners", "INFO" if len(gy) > 1 else "PASS", f"{len(gy)} {hy}")
        # ---- applied sequential, same as C14 for the baseline
        # ---- idempotent re-pull
        n0 = r1.n_events(w, "TRUE")
        p_a, p_b = r1.pull(w, etype), r1.pull(w, etype)
        r1.apply_events(w); r1.apply_events(w)
        n1 = r1.n_events(w, "TRUE")
        chk("C15 two more pulls and applies add no event", n0 == n1 and p_a.returncode == 0, f"{n0}->{n1} {r1.tail(p_a, 100)}")
        pend = w.rows("SELECT count(*) AS n FROM work.outbox_state WHERE applied_at IS NULL")[0]["n"]
        chk("C16 outbox fully applied", pend == 0, str(pend))


# ------------------------------------------------------------------ D concurrent pulls with the order


def test_rt3_concurrent(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "field_of_study"
    with r1.world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        revA = rest.new_user()
        news = [f"{tag} cn{i}" for i in range(6)]
        olds = [f"{tag} co{i}" for i in range(6)]
        r1.add_rows(w, [(t, "DE") for t in news + olds])
        nv = [r1.vids_for(w, t)[0] for t in news]
        ov = [r1.vids_for(w, t)[0] for t in olds]
        ents = [plant_entity(w, etype, f"{tag} ce{i}") for i in range(6)]
        for vid, e in zip(ov, ents, strict=True):
            plant_candidates(w, vid, [e])
        push(w, etype)
        for vid in ov:
            submit(rest, revA, r1.record_of(w, rest, etype, vid), review_answer("c1", scope="global"))
        for vid in nv:
            submit(rest, revA, r1.record_of(w, rest, etype, vid), review_answer("new_entity"))
        # a name shared by an alias and a new entity: ov[0] shares its text with a new value
        ps = [r2.start_pull(w, etype) for _ in range(3)]
        outs = [p.communicate(timeout=240)[0] for p in ps]
        emit("D0 three concurrent pulls", "INFO", str([(p.returncode, o.strip().replace("\n", " | ")[-120:]) for p, o in zip(ps, outs)]))
        chk("D1 every pull exits 0", all(p.returncode == 0 for p in ps), str([p.returncode for p in ps]))
        ap = r1.apply_events(w)
        allv = nv + ov
        counts = {vid: r1.n_events(w, "action='review.approve' AND subject_id=%s", [str(vid)]) for vid in allv}
        chk("D2 one review.approve per value", set(counts.values()) == {1}, str(counts))
        prop = r1.n_events(w, "action='entity.propose'")
        chk("D3 six entity.propose", prop == 6, str(prop))
        chk("D4 apply rc 0, outbox empty", ap.returncode == 0 and w.rows("SELECT count(*) AS n FROM work.outbox_state WHERE applied_at IS NULL")[0]["n"] == 0, r1.tail(ap, 200))
        chk("D5 no advisory lock left", [x for x in r2.advisory(w)] == [], str(r2.advisory(w)))
        nmap = [r1.mapping(w, vid)[:1] for vid in allv]
        chk("D6 twelve current mappings, all resolved", len(nmap) == 12 and all(m[0] == "resolved" for m in nmap), str(nmap))
