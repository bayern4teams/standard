"""Red-team probes of P2-S07 review queue (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 -s evidence/P2-S07/redteam/test_rt_p2s07.py`. Every probe prints
`RT <id> PASS|FAIL|INFO <detail>` lines; the verdict is read from those lines (a probe asserts
almost nothing, so that every probe runs). Real Postgres, real Argilla, real `std` command, through
the fixtures of tests/support/containers.py and the world of tests/contract/p2_s07. No model is used.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psycopg
import pytest

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
TESTS = HERE.parents[3] / "tests"
sys.path[:0] = [
    str(TESTS),
    str(TESTS / "contract" / "p1_s06"),
    str(TESTS / "contract" / "p1_s13"),
    str(TESTS / "contract" / "p2_s07"),
]

from p2_s07_t01 import name_of  # noqa: E402
from p2_s07_world import (  # noqa: E402
    DECISION_MODEL,
    LLM_MODEL,
    MERGE,
    REL,
    RWorld,
    argilla_stack,
    bare_world,
    by_value,
    decision_question,
    drop_suggestion_datasets,
    events_of,
    label_of,
    names_of,
    plant_candidates,
    plant_entity,
    plant_merge_suggestion,
    plant_model,
    plant_relation_suggestion,
    plant_suggestion,
    push,
    ref_rows,
    remove_entities,
    review_answer,
    review_world,
    server_records,
    submit,
    suggestion_datasets_lock,
    value_ids,
)
from support.cli import run_std  # noqa: E402
from support.containers import (  # noqa: E402, F401
    PgServer,
    WorkDb,
    argilla,
    refdb,
    src_pg,
    work_db,
)


def emit(rt: str, verdict: str, text: str = "") -> None:
    print(f"RT {rt} {verdict} {text}", flush=True)


def chk(rt: str, ok: bool, text: str = "") -> None:
    emit(rt, "PASS" if ok else "FAIL", text)


def std(w: RWorld, *args: str) -> Any:
    return run_std(list(args), w.env)


def tail(r: Any, n: int = 700) -> str:
    return ((r.stdout or "") + (r.stderr or "")).strip().replace("\n", " | ")[-n:]


def pull(w: RWorld, kind: str) -> Any:
    return std(w, "review", "pull", "--type", kind)


def push_cli(w: RWorld, kind: str) -> Any:
    return std(w, "review", "push", "--type", kind)


def apply_events(w: RWorld) -> Any:
    return std(w, "events", "apply")


@contextlib.contextmanager
def world(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    etype: str,
    k: int = 5,
) -> Iterator[tuple[RWorld, Any, list[int]]]:
    svc, rest = argilla_stack(request)
    with review_world(
        refdb, src_pg, work_db, tmp_path, svc, entity_type=etype, count=1, k=k
    ) as w:
        w.run_ok("--tiers", "0")
        yield w, rest, value_ids(w)


def add_rows(w: RWorld, rows: list[tuple[str, str]]) -> None:
    with w.source() as conn, conn.cursor() as cur:
        cur.executemany("INSERT INTO public.t (v, country) VALUES (%s, %s)", rows)
    w.run_ok("--tiers", "0")


def vids_for(w: RWorld, display: str) -> list[int]:
    rows = w.rows(
        "SELECT value_id FROM work.observed_value WHERE binding_id = %s AND display_value = %s "
        "ORDER BY value_id",
        [w.binding_id, display],
    )
    return [int(r["value_id"]) for r in rows]


def mapping(w: RWorld, vid: int) -> tuple[Any, ...]:
    r = w.rows("SELECT * FROM work.value_mapping WHERE value_id=%s AND valid_to IS NULL", [vid])
    assert len(r) == 1, f"value {vid}: {len(r)} current mappings"
    return (r[0]["state"], r[0]["entity_id"], r[0]["method"], r[0]["match_type"])


def n_events(w: RWorld, where: str, params: list[Any] | None = None) -> int:
    return int(
        w.scalar(f"SELECT count(*) AS n FROM work.decision_event WHERE {where}", params)  # noqa: S608
    )


def item_status(w: RWorld, vid: int) -> str:
    return str(w.rows("SELECT status FROM work.review_item WHERE value_id=%s", [vid])[0]["status"])


def record_of(w: RWorld, rest: Any, etype: str, vid: int) -> dict[str, Any]:
    return by_value(server_records(rest, f"std_review_{etype}"))[vid]


def choose(w: RWorld, rest: Any, rev: Any, etype: str, vid: int, entity: int, **kw: Any) -> None:
    rec = record_of(w, rest, etype, vid)
    submit(rest, rev, rec, review_answer(label_of(rec, "c", name_of(w, entity)), **kw))


def ai_agree(w: RWorld, vid: int, entity: int, p: float = 0.9) -> None:
    plant_model(w, DECISION_MODEL, "decision")
    plant_model(w, LLM_MODEL, "llm")
    plant_suggestion(w, vid, 2, DECISION_MODEL, entity, "exact", p)
    plant_suggestion(w, vid, 3, LLM_MODEL, entity, "exact", p)


# -------------------------------------------------------------------------------- RT-1 only humans


def test_rt1_only_human_decisions(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "skill"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        names = ["draft", "discarded", "human", "ai only"]
        add_rows(w, [(f"{tag} {n}", "DE") for n in names])
        vids = {n: vids_for(w, f"{tag} {n}")[0] for n in names}
        ents = {n: plant_entity(w, etype, f"{tag} ent {n}") for n in names}
        for n in names:
            plant_candidates(w, vids[n], [ents[n]])
            ai_agree(w, vids[n], ents[n], 0.99)
        push(w, etype)
        chk(
            "RT-1a push writes no review.* event",
            n_events(w, "action LIKE 'review.%'") == 0,
            f"queue.push events={n_events(w, 'action = %s', ['queue.push'])}",
        )
        states_before = {n: mapping(w, v) for n, v in vids.items()}
        rev, rev2 = rest.new_user(), rest.new_user()
        for n in ("draft", "discarded"):
            rec = record_of(w, rest, etype, vids[n])
            ans = review_answer(label_of(rec, "c", name_of(w, ents[n])))
            rest.submit(rev, rec["id"], ans, n)  # status draft / discarded
        choose(w, rest, rev, etype, vids["human"], ents["human"])
        r = pull(w, etype)
        emit("RT-1b pull", "INFO", f"rc={r.returncode} {tail(r)}")
        apply_events(w)
        after = {n: mapping(w, v) for n, v in vids.items()}
        chk(
            "RT-1c AI-agreed/draft/discarded values stay unresolved; only the submitted one resolves",
            all(after[n] == states_before[n] for n in ("draft", "discarded", "ai only"))
            and after["human"][0] == "resolved",
            f"before={states_before} after={after}",
        )
        scan = w.rows(
            "SELECT count(*) AS n FROM work.value_mapping WHERE state='resolved' "
            "AND method <> 'review' AND method NOT LIKE 'tier0%'"
        )
        chk("RT-1d no resolved mapping from any method except tier0/review", scan[0]["n"] == 0, str(scan))
        ev = w.rows(
            "SELECT e.actor, e.actor_type, e.action FROM work.value_mapping m JOIN "
            "work.decision_event e ON e.event_id = m.event_id "
            "WHERE m.value_id = %s AND m.valid_to IS NULL",
            [vids["human"]],
        )
        chk(
            "RT-1e review mapping's event is human + review.approve by the reviewer",
            ev[0]["actor_type"] == "human"
            and ev[0]["actor"] == rev["username"]
            and ev[0]["action"] == "review.approve",
            str(ev),
        )
        before = n_events(w, "TRUE")
        rec = record_of(w, rest, etype, vids["human"])
        submit(rest, rev2, rec, review_answer("none", "none"))
        r2 = pull(w, etype)
        apply_events(w)
        chk(
            "RT-1f late second response on a done record changes nothing",
            n_events(w, "TRUE") == before and mapping(w, vids["human"]) == after["human"],
            f"rc={r2.returncode} {tail(r2)} events {before}->{n_events(w, 'TRUE')}",
        )
        rec = record_of(w, rest, etype, vids["draft"])
        lab = label_of(rec, "c", name_of(w, ents["draft"]))
        rest.submit(rev2, rec["id"], review_answer(lab), "submitted")
        pull(w, etype)
        apply_events(w)
        chk(
            "RT-1g draft later submitted is applied once",
            mapping(w, vids["draft"])[0] == "resolved"
            and n_events(w, "action='review.approve' AND subject_id=%s", [str(vids["draft"])]) == 1,
            str(mapping(w, vids["draft"])),
        )
        bad = n_events(w, "action LIKE 'review.%' AND actor_type <> 'human'")
        chk("RT-1h every review.* event has actor_type human", bad == 0, f"non-human={bad}")


# -------------------------------------------------------------------------------- RT-2/7 stale, partial


def test_rt2_stale_partial_writes(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "technology"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        names = ["ok", "stale", "otype", "proposed", "badid", "rejmix"]
        add_rows(w, [(f"{tag} {n}", "DE") for n in names])
        vids = {n: vids_for(w, f"{tag} {n}")[0] for n in names}
        e = {n: plant_entity(w, etype, f"{tag} ent {n}") for n in names}
        e2 = plant_entity(w, etype, f"{tag} second candidate")
        other_type = plant_entity(w, "skill", f"{tag} wrong type")
        for n in names:
            plant_candidates(w, vids[n], [e[n], e2])
        push(w, etype)
        rev = rest.new_user()
        choose(w, rest, rev, etype, vids["ok"], e["ok"])
        rec = record_of(w, rest, etype, vids["stale"])
        c2 = label_of(rec, "c", name_of(w, e2))
        submit(
            rest, rev, rec,
            review_answer(label_of(rec, "c", name_of(w, e["stale"])), note=f"reject:{c2}"),
        )  # fmt: skip
        rec = record_of(w, rest, etype, vids["otype"])
        submit(rest, rev, rec, review_answer("other_entity", other=str(other_type)))
        rec = record_of(w, rest, etype, vids["proposed"])
        submit(rest, rev, rec, review_answer("other_entity", other=str(e["proposed"])))
        rec = record_of(w, rest, etype, vids["badid"])
        submit(rest, rev, rec, review_answer("other_entity", other="9" * 30))
        rec = record_of(w, rest, etype, vids["rejmix"])
        lab = label_of(rec, "c", name_of(w, e["rejmix"]))
        submit(rest, rev, rec, review_answer(lab, note=f"reject:{lab}"))
        with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
            ref.execute("UPDATE ref.entity SET status='deprecated' WHERE entity_id=%s", [e["stale"]])
            ref.execute("UPDATE ref.entity SET status='proposed' WHERE entity_id=%s", [e["proposed"]])
        ev_before = n_events(w, "TRUE")
        r = pull(w, etype)
        emit("RT-2a pull", "INFO", f"rc={r.returncode} {tail(r, 1500)}")
        chk("RT-2b pull with unappliable responses exits 1", r.returncode == 1)
        chk("RT-2c the good response is applied and committed", mapping(w, vids["ok"])[0] == "resolved")
        for n in ("stale", "otype", "proposed", "badid"):
            evs = n_events(w, "subject_id=%s AND (action LIKE 'review.%%' OR action IN ('candidate.reject','alias.add','entity.propose'))", [str(vids[n])])
            st = item_status(w, vids[n])
            chk(
                f"RT-7a {n}: no event, item stays open, mapping unchanged",
                evs == 0 and st == "open" and mapping(w, vids[n])[0] == "unresolved",
                f"events={evs} item={st} mapping={mapping(w, vids[n])}",
            )
        rej = w.rows(
            "SELECT count(*) AS n FROM work.candidate_rejection WHERE event_id IN "
            "(SELECT event_id FROM work.decision_event WHERE subject_id=%s)",
            [str(vids["stale"])],
        )
        chk("RT-7b stale response: no half-written candidate rejection", rej[0]["n"] == 0, str(rej))
        m = mapping(w, vids["rejmix"])
        rj = w.rows("SELECT count(*) AS n FROM work.candidate_rejection WHERE entity_id=%s", [e["rejmix"]])
        chk(
            "RT-2d choose-and-reject the same candidate is not accepted as both",
            not (m[0] == "resolved" and m[1] == e["rejmix"] and rj[0]["n"] >= 1),
            f"mapping={m} rejections={rj[0]['n']}",
        )
        r2 = pull(w, etype)
        apply_events(w)
        chk(
            "RT-7c second pull: exit 1 again, 'ok' value still has exactly 1 review event",
            r2.returncode == 1
            and n_events(w, "action='review.approve' AND subject_id=%s", [str(vids["ok"])]) == 1,
            f"rc={r2.returncode} {tail(r2, 400)}",
        )
        emit("RT-7d", "INFO", f"events {ev_before} -> {n_events(w, 'TRUE')}")
        chk(
            "RT-7e queue.push is not a review.* action and exists",
            n_events(w, "action = 'queue.push' AND action LIKE 'review.%'") == 0
            and n_events(w, "action = 'queue.push'") >= 1,
        )
        bad = n_events(w, "action LIKE 'review.%' AND actor_type <> 'human'")
        chk("RT-1i every review.* event has actor_type human", bad == 0, f"non-human={bad}")


# -------------------------------------------------------------------------------- RT-7 poison response


def test_rt7_poison_other_entity(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "language"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        names = ["poison", "after"]
        add_rows(w, [(f"{tag} {n}", "DE") for n in names])
        vids = {n: vids_for(w, f"{tag} {n}")[0] for n in names}
        e = {n: plant_entity(w, etype, f"{tag} ent {n}") for n in names}
        for n in names:
            plant_candidates(w, vids[n], [e[n]])
        push(w, etype)
        rev = rest.new_user()
        rec = record_of(w, rest, etype, vids["poison"])
        submit(rest, rev, rec, review_answer("other_entity", other="²"))  # superscript two
        time.sleep(1.1)
        choose(w, rest, rev, etype, vids["after"], e["after"])
        r = pull(w, etype)
        emit("RT-7f poison pull", "INFO", f"rc={r.returncode} {tail(r, 900)}")
        chk(
            "RT-7g a typo answer (superscript digit) does not stop the later good response",
            mapping(w, vids["after"])[0] == "resolved",
            f"after={mapping(w, vids['after'])} poison item={item_status(w, vids['poison'])}",
        )
        r2 = pull(w, etype)
        emit("RT-7h second pull", "INFO", f"rc={r2.returncode} {tail(r2, 500)}")


# -------------------------------------------------------------------------------- RT-3 alias growth


def test_rt3_alias(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "industry"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        wide = f"{tag} ＦＵＬＬ ＷＩＤＴＨ"
        add_rows(
            w,
            [(f"{tag} twin", "DE"), (f"{tag} twin", "FR"), (f"{tag} dup", "DE"),
             (f"{tag} dup", "FR"), (wide, "DE")],
        )  # fmt: skip
        twin, dup = vids_for(w, f"{tag} twin"), vids_for(w, f"{tag} dup")
        full = vids_for(w, wide)[0]
        x, y, z, fw = (plant_entity(w, etype, f"{tag} {n}") for n in ("x", "y", "z", "fw"))
        plant_candidates(w, twin[0], [x])
        plant_candidates(w, twin[1], [y])
        plant_candidates(w, dup[0], [z])
        plant_candidates(w, dup[1], [z])
        plant_candidates(w, full, [fw])
        push(w, etype)
        rev = rest.new_user()
        choose(w, rest, rev, etype, twin[0], x, scope="global")
        choose(w, rest, rev, etype, twin[1], y, scope="global")
        choose(w, rest, rev, etype, dup[0], z, scope="binding")
        choose(w, rest, rev, etype, dup[1], z, scope="binding")
        choose(w, rest, rev, etype, full, fw, scope="binding")
        r = pull(w, etype)
        emit("RT-3a pull", "INFO", f"rc={r.returncode} {tail(r, 800)}")
        apply_events(w)
        apply_events(w)
        norm_twin = w.scalar("SELECT norm_value AS n FROM work.observed_value WHERE value_id=%s", [twin[0]])
        owners = ref_rows(
            w,
            "SELECT entity_id, scope_binding_id FROM ref.entity_name WHERE norm_name=%s AND trusted "
            "AND valid_to IS NULL AND name_type='alias' AND entity_id = ANY(%s)",
            [norm_twin, [x, y]],
        )
        global_owners = [o for o in owners if o["scope_binding_id"] is None]
        chk(
            "RT-3b #120: two answers of ONE pull cannot both make the same name global for 2 entities",
            len(global_owners) <= 1,
            f"alias rows={owners}",
        )
        res = [json.dumps(ev["evidence"]) for ev in events_of(w, "review.approve")
               if ev["subject_id"] in (str(twin[0]), str(twin[1]))]  # fmt: skip
        emit("RT-3c review evidence of the twins", "INFO", "; ".join(res)[:600])
        zn = ref_rows(
            w,
            "SELECT count(*) AS n FROM ref.entity_name WHERE entity_id=%s AND name_type='alias' "
            "AND valid_to IS NULL",
            [z],
        )
        chk("RT-3d same name+entity answered twice, applied twice: one alias row", zn[0]["n"] == 1, str(zn))
        fwn = ref_rows(w, "SELECT name, norm_name FROM ref.entity_name WHERE entity_id=%s AND name_type='alias'", [fw])
        nv = w.scalar("SELECT norm_value AS n FROM work.observed_value WHERE value_id=%s", [full])
        chk(
            "RT-3e full-width value: alias norm_name equals the value's NFKC norm",
            len(fwn) == 1 and fwn[0]["norm_name"] == nv,
            f"{fwn} norm={nv!r}",
        )
        n_before = n_events(w, "TRUE")
        pull(w, etype)
        apply_events(w)
        chk("RT-3f second pull: no new events", n_events(w, "TRUE") == n_before)
        add_rows(w, [(f"{tag} twin", "IT")])
        t3 = vids_for(w, f"{tag} twin")[2]
        q = plant_entity(w, etype, f"{tag} q")
        plant_candidates(w, t3, [q])
        push(w, etype)
        choose(w, rest, rev, etype, t3, q, scope="global")
        r = pull(w, etype)
        apply_events(w)
        ev = events_of(w, "alias.add")[-1]
        chk(
            "RT-3g sequential global for a name another entity already has is blocked, scoped, message",
            ev["payload"].get("scope_binding_id") is not None and "global blocked" in (ev["reason"] or ""),
            f"{ev['reason']} {ev['payload']} pull={tail(r, 200)}",
        )


# -------------------------------------------------------------------------------- RT-4 new entities


def test_rt4_new_entity(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "field_of_study"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        add_rows(
            w,
            [(f"{tag} fresh", "DE"), (f"{tag} fresh", "FR"), (f"{tag} nl\n", "DE"),
             (f"{tag} later", "DE")],
        )  # fmt: skip
        fresh = vids_for(w, f"{tag} fresh")
        nl = vids_for(w, f"{tag} nl\n")
        later = vids_for(w, f"{tag} later")[0]
        existing = plant_entity(w, etype, f"{tag} existing")
        plant_candidates(w, later, [existing])
        push(w, etype)
        rev = rest.new_user()
        for vid in (*fresh, *nl):
            submit(rest, rev, record_of(w, rest, etype, vid), review_answer("new_entity"))
        top_before = ref_rows(w, "SELECT last_value AS v FROM ref.entity_id_seq")[0]["v"]
        r = pull(w, etype)
        apply_events(w)
        pull(w, etype)
        apply_events(w)
        mp = [mapping(w, v) for v in (*fresh, *nl)]
        proposes = events_of(w, "entity.propose")
        chk(
            "RT-4a repeated pull does not create a second entity (3 values -> 3 proposes)",
            len(proposes) == 3,
            f"proposes={len(proposes)} rc={r.returncode} {tail(r, 300)}",
        )
        ids = [int(ev["subject_id"]) for ev in proposes]
        chk(
            "RT-4b entity IDs come from ref.entity_id_seq (above the pre-pull value, unique)",
            all(i > top_before for i in ids) and len(set(ids)) == 3,
            f"{ids} top_before={top_before}",
        )
        rows = ref_rows(w, "SELECT entity_id, entity_type, status FROM ref.entity WHERE entity_id = ANY(%s)", [ids])
        chk(
            "RT-4c new entities are active and of the dataset's type",
            len(rows) == 3 and all(x["status"] == "active" and x["entity_type"] == etype for x in rows),
            str(rows),
        )
        chk("RT-4d each new entity's mapping is resolved", all(m[0] == "resolved" for m in mp), str(mp))
        nm = ref_rows(
            w,
            "SELECT norm_name, count(DISTINCT entity_id) AS n FROM ref.entity_name WHERE entity_id = ANY(%s) "
            "AND trusted GROUP BY 1 ORDER BY 2 DESC",
            [ids],
        )
        emit("RT-4e twin values both new_entity: distinct entities per trusted norm name", "INFO", str(nm))
        nl_entity = [int(ev["subject_id"]) for ev in proposes if ev["payload"]["name"].endswith("\n")]
        emit("RT-4f names with a newline", "INFO", str([n["name"] for i in ids for n in names_of(w, i) if "\n" in n["name"]]))
        add_rows(w, [(f"{tag} victim", "DE")])
        victim = vids_for(w, f"{tag} victim")[0]
        plant_candidates(w, victim, nl_entity or [existing])
        r = push_cli(w, etype)
        chk(
            "RT-4g a new entity whose name has a line break does not break later pushes",
            r.returncode == 0,
            f"rc={r.returncode} {tail(r, 500)}",
        )


# -------------------------------------------------------------------------------- RT-6 XSS


def test_rt6_hostile_text(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "country"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        hostile = [
            f"{tag} <script>alert(1)</script>",
            f"{tag} **bold** [x](javascript:alert(1)) ![i](http://e/x.png)",
            f"{tag} \"><img src=x onerror=alert(1)> &amp; &#x3c;",
            f"{tag} ctrl \x01\x1b[31m‮ rtl \x7f end",
            f"{tag} long " + "A" * 9000,
            f"{tag} tmpl {{{{7*7}}}} ${{7*7}} ' OR 1=1 --",
        ]
        add_rows(w, [(h, "DE") for h in hostile])
        vids = [vids_for(w, h)[0] for h in hostile]
        cname = [f"{tag} cand <b>x</b> **y** <img src=x onerror=1> {i}" for i in range(len(hostile))]
        ents = [plant_entity(w, etype, n) for n in cname]
        for v, e in zip(vids, ents, strict=True):
            plant_candidates(w, v, [e])
            ai_agree(w, v, e, 0.9)
        r = push_cli(w, etype)
        emit("RT-6a push", "INFO", f"rc={r.returncode} {tail(r, 300)}")
        recs = server_records(rest, f"std_review_{etype}")
        raw_bad = [
            (f, str(t)[:80]) for rec in recs for f, t in rec["fields"].items() if "<" in str(t) or ">" in str(t)
        ]
        chk("RT-6b no raw '<' or '>' in any pushed field", not raw_bad and bool(recs), f"records={len(recs)} {raw_bad[:3]}")
        flds = rest.fields(rest.must_dataset(f"std_review_{etype}")["id"])
        md = {n: f["settings"].get("use_markdown") for n, f in flds.items()}
        chk("RT-6c every text field has use_markdown false", not any(md.values()), str(md))
        longest = max(len(str(v)) for rec in recs for v in rec["fields"].values())
        full = [rec["metadata"] for rec in recs if any(k.endswith("_full_length") for k in rec["metadata"])]
        chk(
            "RT-6d very long value is cut and its full length noted",
            longest <= 2000 * 6 + 20 and bool(full),
            f"longest={longest} cut-meta={full[:1]}",
        )
        emit("RT-6e suggestion sample", "INFO", str([rec.get("suggestions") for rec in recs][:1])[:200])
        rev = rest.new_user()
        rec = record_of(w, rest, etype, vids[0])
        lab = label_of(rec, "c", cname[0])
        submit(
            rest, rev, rec,
            review_answer(lab, note="reject:c1 <script>x</script>'; DROP TABLE work.decision_event; --"),
        )  # fmt: skip
        rec = record_of(w, rest, etype, vids[1])
        submit(rest, rev, rec, review_answer("other_entity", other="1; DROP TABLE work.decision_event"))
        r = pull(w, etype)
        emit("RT-6f pull", "INFO", f"rc={r.returncode} {tail(r, 500)}")
        chk("RT-6g injection text in note/other_entity_id is inert (decision_event intact)", n_events(w, "TRUE") > 0)


def test_rt6b_candidate_line_break(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "seniority"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, vids):
        tag = w.prefix
        e = plant_entity(w, etype, f"{tag} line\nc2: evil")
        plant_candidates(w, vids[0], [e])
        r = push_cli(w, etype)
        emit("RT-6h entity name with a line break as candidate", "INFO", f"rc={r.returncode} {tail(r, 400)}")


# -------------------------------------------------------------------------------- RT-5 relations


def test_rt5_relations(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    with suggestion_datasets_lock():
        svc, rest = argilla_stack(request)
        drop_suggestion_datasets(rest)
        w = bare_world(refdb, work_db, tmp_path, svc)
        try:
            tag = w.prefix
            a = plant_entity(w, "skill", f"{tag} a skill")
            b = plant_entity(w, "technology", f"{tag} b tech")
            c = plant_entity(w, "skill", f"{tag} c skill")
            d = plant_entity(w, "technology", f"{tag} d tech")
            gone = plant_entity(w, "technology", f"{tag} gone tech")
            s1 = plant_relation_suggestion(w, a, b, "skill_technology", "skill_technology_name")
            s2 = plant_relation_suggestion(w, c, d, "skill_technology", "skill_technology_name")
            s3 = plant_relation_suggestion(w, a, gone, "skill_technology", "name_similarity")
            m1 = plant_merge_suggestion(w, a, c)
            r = push_cli(w, "relation_suggest")
            r_m = push_cli(w, "merge_suggest")
            emit("RT-5a push", "INFO", f"{tail(r, 200)} || {tail(r_m, 200)}")
            rev = rest.new_user()
            q = decision_question(rest, REL)
            recs = {int(x["metadata"]["value_id"]): x for x in server_records(rest, REL)}
            survivor = plant_entity(w, "technology", f"{tag} survivor")
            with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as ref:
                ref.execute("UPDATE ref.entity SET status='merged' WHERE entity_id = ANY(%s)", [[a, b]])
                for old in (a, b):
                    ref.execute(
                        "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) "
                        "VALUES (%s, %s, 0)",
                        [old, survivor],
                    )
                ref.execute("UPDATE ref.entity SET status='deprecated' WHERE entity_id=%s", [gone])
            for sid in (s1, s2, s3):
                rest.submit(rev, recs[sid]["id"], {q: "accept"}, "submitted")
            mrec = {int(x["metadata"]["value_id"]): x for x in server_records(rest, MERGE)}
            mq = decision_question(rest, MERGE)
            rest.submit(rev, mrec[m1]["id"], {mq: "accept"}, "submitted")
            r = pull(w, "relation_suggest")
            emit("RT-5b pull relation_suggest", "INFO", f"rc={r.returncode} {tail(r, 900)}")
            st = {
                s: w.rows("SELECT status FROM work.relation_suggestion WHERE suggestion_id=%s", [s])[0]["status"]
                for s in (s1, s2, s3)
            }
            emit("RT-5c statuses", "INFO", str(st))
            rm = pull(w, "merge_suggest")
            emit("RT-5d pull merge_suggest", "INFO", f"rc={rm.returncode} {tail(rm, 300)}")
            ap = apply_events(w)
            emit("RT-5e events apply", "INFO", f"rc={ap.returncode} {tail(ap, 600)}")
            ap2 = apply_events(w)
            pend = w.rows(
                "SELECT count(*) AS n, max(attempts) AS att, max(last_error) AS err "
                "FROM work.outbox_state WHERE applied_at IS NULL"
            )
            emit("RT-5f outbox pending", "INFO", f"{pend} second apply rc={ap2.returncode} {tail(ap2, 300)}")
            chk(
                "RT-5g accepted relation whose subject and object resolve to one survivor is refused at "
                "pull (open, exit 1), not left to wedge the outbox",
                st[s1] == "open" and r.returncode == 1,
                f"status={st[s1]} rc={r.returncode} outbox={pend}",
            )
            chk(
                "RT-5h control relation s2 reaches ref.entity_relation",
                bool(ref_rows(w, "SELECT 1 FROM ref.entity_relation WHERE subject_id=%s AND object_id=%s", [c, d])),
                f"apply: {tail(ap, 300)}",
            )
            chk("RT-5i relation to a deprecated object stays open", st[s3] == "open", f"status={st[s3]}")
            ms = w.rows("SELECT status FROM work.merge_suggestion WHERE suggestion_id=%s", [m1])[0]["status"]
            nm = ref_rows(w, "SELECT count(*) AS n FROM ref.entity WHERE entity_id = ANY(%s) AND status='merged'", [[c]])
            chk("RT-5j merge accept: stored only, no stdref change", ms == "accepted" and nm[0]["n"] == 0, f"merge status={ms}")
            n_rel = len(events_of(w, "relation.add"))
            pull(w, "relation_suggest")
            chk("RT-5k second pull creates no extra relation.add", len(events_of(w, "relation.add")) == n_rel)
        finally:
            remove_entities(w)
            drop_suggestion_datasets(rest)


# -------------------------------------------------------------------------------- RT-2 concurrency


def test_rt2_concurrent(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "seniority"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        names = [f"n{i}" for i in range(6)] + [f"c{i}" for i in range(6)]
        add_rows(w, [(f"{tag} {n}", "DE") for n in names])
        vids = {n: vids_for(w, f"{tag} {n}")[0] for n in names}
        ents = {n: plant_entity(w, etype, f"{tag} ent {n}") for n in names if n.startswith("c")}
        for n in ents:
            plant_candidates(w, vids[n], [ents[n]])
        push(w, etype)
        rev = rest.new_user()
        for n in names:
            if n.startswith("n"):
                submit(rest, rev, record_of(w, rest, etype, vids[n]), review_answer("new_entity"))
            else:
                choose(w, rest, rev, etype, vids[n], ents[n], scope="global")
        with ThreadPoolExecutor(3) as ex:
            res = [f.result() for f in [ex.submit(pull, w, etype) for _ in range(3)]]
        emit("RT-2e concurrent pulls", "INFO", " || ".join(f"rc={x.returncode} {tail(x, 250)}" for x in res))
        apply_events(w)
        per_value = {n: n_events(w, "action='review.approve' AND subject_id=%s", [str(vids[n])]) for n in names}
        proposes = len(events_of(w, "entity.propose"))
        cur = w.rows(
            "SELECT count(*) AS n FROM work.value_mapping WHERE valid_to IS NULL AND value_id = ANY(%s)",
            [list(vids.values())],
        )
        chk("RT-2f concurrent pulls: exactly one review.approve per value", all(v == 1 for v in per_value.values()), str(per_value))
        chk("RT-2g concurrent pulls: exactly 6 entity.propose", proposes == 6, f"proposes={proposes}")
        chk("RT-2h one current mapping per value", cur[0]["n"] == len(names), str(cur))
        al = ref_rows(
            w,
            "SELECT count(*) AS n FROM ref.entity_name WHERE entity_id = ANY(%s) AND name_type='alias'",
            [list(ents.values())],
        )
        chk("RT-2i one alias per approved value", al[0]["n"] == 6, str(al))
        add_rows(w, [(f"{tag} late", "DE")])
        late = vids_for(w, f"{tag} late")[0]
        ent = plant_entity(w, etype, f"{tag} ent late")
        plant_candidates(w, late, [ent])
        push(w, etype)
        choose(w, rest, rev, etype, late, ent)
        with ThreadPoolExecutor(2) as ex:
            f1 = ex.submit(pull, w, etype)
            f2 = ex.submit(std, w, "run", "--binding", str(w.binding_id), "--tiers", "0")
            a, b = f1.result(), f2.result()
        emit("RT-2j pull || run", "INFO", f"pull rc={a.returncode} {tail(a, 200)} | run rc={b.returncode} {tail(b, 200)}")
        cur = w.rows(
            "SELECT count(*) AS n FROM work.value_mapping m JOIN work.observed_value o USING (value_id) "
            "WHERE m.valid_to IS NULL AND o.binding_id=%s",
            [w.binding_id],
        )
        tot = w.scalar("SELECT count(*) AS n FROM work.observed_value WHERE binding_id=%s", [w.binding_id])
        chk("RT-2k RT-DATA-06 current mappings = values after pull||run", cur[0]["n"] == tot, f"{cur[0]['n']} vs {tot}")


# -------------------------------------------------------------------------------- RT-8 migration


def test_rt8_migration(request, refdb, work_db, tmp_path):  # type: ignore[no-untyped-def]
    svc, rest = argilla_stack(request)
    w = bare_world(refdb, work_db, tmp_path, svc)
    g = w.rows(
        "SELECT grantee, table_name, privilege_type FROM information_schema.role_table_grants "
        "WHERE table_schema='work' AND table_name IN ('review_item','relation_suggestion',"
        "'merge_suggestion','decision_event','action_type') ORDER BY 2,1,3"
    )
    emit("RT-8a grants", "INFO", "; ".join(f"{r['table_name']}:{r['grantee']}:{r['privilege_type']}" for r in g))
    ri = {(r["grantee"], r["privilege_type"]) for r in g if r["table_name"] == "review_item"}
    chk(
        "RT-8b review_item: std_app has exactly SELECT, INSERT, UPDATE and nobody else but owner roles",
        {p for gr, p in ri if gr == "std_app"} == {"SELECT", "INSERT", "UPDATE"}
        and not any(gr == "PUBLIC" for gr, _ in ri),
        str(sorted(ri)),
    )
    n1 = w.scalar("SELECT count(*) AS n FROM work.action_type WHERE code='queue.push'")
    r1 = run_std(["db", "migrate"], w.env)
    r2 = run_std(["db", "migrate"], w.env)
    n2 = w.scalar("SELECT count(*) AS n FROM work.action_type WHERE code='queue.push'")
    chk(
        "RT-8c migrate twice: ok, one queue.push action_type row",
        r1.returncode == 0 and r2.returncode == 0 and n1 == n2 == 1,
        f"rc={r1.returncode},{r2.returncode} {tail(r2, 200)}",
    )
    with psycopg.connect(work_db.app_url(), autocommit=True) as app:

        def attempt(sql: str) -> str:
            try:
                app.execute(sql)  # type: ignore[arg-type]
                return "ALLOWED"
            except psycopg.Error as exc:
                return f"denied: {type(exc).__name__}"

        emit("RT-8d std_app DELETE review_item", "INFO", attempt("DELETE FROM work.review_item"))
        emit("RT-8e std_app TRUNCATE review_item", "INFO", attempt("TRUNCATE work.review_item"))
        emit("RT-8f std_app UPDATE decision_event", "INFO", attempt("UPDATE work.decision_event SET actor='x'"))
        emit("RT-8g std_app INSERT action_type", "INFO", attempt("INSERT INTO work.action_type VALUES ('x.y', false)"))
        emit("RT-8h std_app DELETE decision_event", "INFO", attempt("DELETE FROM work.decision_event"))
        emit("RT-8i std_app CREATE TABLE in work", "INFO", attempt("CREATE TABLE work.rt_x (a int)"))
    with w.work() as adm:
        cons = adm.execute(
            "SELECT conname, pg_get_constraintdef(oid) AS d FROM pg_constraint "
            "WHERE conrelid='work.review_item'::regclass"
        ).fetchall()
    emit("RT-8j review_item constraints", "INFO", "; ".join(f"{c['conname']}={c['d']}" for c in cons))
    chk("RT-8k review_item.candidates has a shape check", any("candidates" in c["d"] for c in cons), "no CHECK on candidates")


def test_rt7b_fullwidth_digits(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "language"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        add_rows(w, [(f"{tag} fullw", "DE")])
        vid = vids_for(w, f"{tag} fullw")[0]
        e = plant_entity(w, etype, f"{tag} ent fullw")
        plant_candidates(w, vid, [e])
        push(w, etype)
        wide = str(e).translate({ord(str(d)): ord("０") + d for d in range(10)})
        submit(rest, rest.new_user(), record_of(w, rest, etype, vid), review_answer("other_entity", other=wide))
        r = pull(w, etype)
        emit("RT-7i full-width digits as other_entity_id", "INFO",
             f"rc={r.returncode} {tail(r, 300)} mapping={mapping(w, vid)} want entity {e}")


# -------------------------------------------------------------------------------- RT-9 dead end, claims


def test_rt9_dead_end_and_claims(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    etype = "skill"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest, _):
        tag = w.prefix
        add_rows(w, [(f"{tag} a", "DE"), (f"{tag} b", "DE")])
        a, b = (vids_for(w, f"{tag} {n}")[0] for n in ("a", "b"))
        ea, eb = plant_entity(w, etype, f"{tag} ent a"), plant_entity(w, etype, f"{tag} ent b")
        plant_candidates(w, a, [ea])
        plant_candidates(w, b, [eb])
        push(w, etype)
        # D1 claim: item rows match the pushed records
        items = w.rows("SELECT i.status, i.pushed_event, e.action FROM work.review_item i JOIN "
                       "work.decision_event e ON e.event_id=i.pushed_event WHERE i.dataset=%s", [f"std_review_{etype}"])
        emit("RT-9a items after push", "INFO", str(items))
        r = push_cli(w, etype)
        chk("RT-9b second push pushes nothing again", "nothing to push" in tail(r), tail(r, 200))
        rev = rest.new_user()
        choose(w, rest, rev, etype, a, ea)
        pull(w, etype)
        apply_events(w)
        claim = w.rows("SELECT i.status, e.action, e.actor, e.actor_type FROM work.review_item i JOIN "
                       "work.decision_event e ON e.event_id=i.response_event WHERE i.value_id=%s", [a])
        chk("RT-9c claim: response_event of a done item is the human review.approve event",
            claim and claim[0]["action"] == "review.approve" and claim[0]["actor_type"] == "human"
            and claim[0]["actor"] == rev["username"] and claim[0]["status"] == "done", str(claim))
        # the Argilla dataset is lost (deleted) while item b is still open
        ds = rest.must_dataset(f"std_review_{etype}")
        rest.ok("DELETE", f"/api/v1/datasets/{ds['id']}")
        r_pull = pull(w, etype)
        r_push = push_cli(w, etype)
        r_pull2 = pull(w, etype)
        emit("RT-9d dataset lost: pull / push / pull", "INFO",
             f"{r_pull.returncode} {tail(r_pull, 200)} || {r_push.returncode} {tail(r_push, 200)} || {r_pull2.returncode} {tail(r_pull2, 200)}")
        chk("RT-9e after losing the Argilla dataset, the open item can be pushed again (the pull hint says to push)",
            "pushed 1" in tail(r_push), f"push said: {tail(r_push, 200)}")
        # hostile --type values
        for t in ("x'; DROP TABLE work.decision_event; --", "../std_audit_skill", "relation_suggest ", "Skill"):
            rr = pull(w, t)
            emit(f"RT-9f pull --type {t!r}", "INFO", f"rc={rr.returncode} {tail(rr, 200)}")
        chk("RT-9g hostile --type values left decision_event intact", n_events(w, "TRUE") > 0)


def test_rt9b_suggestion_reject(request, refdb, src_pg, work_db, tmp_path):  # type: ignore[no-untyped-def]
    with suggestion_datasets_lock():
        svc, rest = argilla_stack(request)
        drop_suggestion_datasets(rest)
        w = bare_world(refdb, work_db, tmp_path, svc)
        try:
            tag = w.prefix
            a = plant_entity(w, "skill", f"{tag} a skill")
            b = plant_entity(w, "technology", f"{tag} b tech")
            c = plant_entity(w, "skill", f"{tag} c skill")
            s1 = plant_relation_suggestion(w, a, b, "skill_technology", "skill_technology_name")
            m1 = plant_merge_suggestion(w, a, c)
            push_cli(w, "relation_suggest")
            push_cli(w, "merge_suggest")
            rev = rest.new_user()
            recs = {int(x["metadata"]["value_id"]): x for x in server_records(rest, REL)}
            rest.submit(rev, recs[s1]["id"], {decision_question(rest, REL): "reject"}, "submitted")
            mrec = {int(x["metadata"]["value_id"]): x for x in server_records(rest, MERGE)}
            rest.submit(rev, mrec[m1]["id"], {decision_question(rest, MERGE): "reject"}, "submitted")
            r1, r2 = pull(w, "relation_suggest"), pull(w, "merge_suggest")
            apply_events(w)
            emit("RT-9h reject pulls", "INFO", f"{r1.returncode} {tail(r1, 150)} | {r2.returncode} {tail(r2, 150)}")
            st = (w.rows("SELECT status FROM work.relation_suggestion WHERE suggestion_id=%s", [s1])[0]["status"],
                  w.rows("SELECT status FROM work.merge_suggestion WHERE suggestion_id=%s", [m1])[0]["status"])
            nrel = ref_rows(w, "SELECT count(*) AS n FROM ref.entity_relation WHERE subject_id=%s", [a])[0]["n"]
            chk("RT-9i rejected suggestions: status rejected, no relation, review.reject by human",
                st == ("rejected", "rejected") and nrel == 0
                and n_events(w, "action='review.reject' AND actor_type='human'") == 2, f"{st} relations={nrel}")
            # a type that is neither: push with nothing
            r3 = push_cli(w, "relation_suggest")
            emit("RT-9j push again", "INFO", tail(r3, 150))
        finally:
            remove_entities(w)
            drop_suggestion_datasets(rest)
