"""Red-team probes of P1-S14 (round 1). Not a contract test: copied by hand to the server clone as
tests/contract/p1_s14/test_zz_rt_s14.py (untracked) so that it finds the fixtures and helpers of
the locked tests, run, then removed again. Every probe prints a `RT14 <id> ...` line; the verdict
is read from those lines (a probe does not assert what the red team wants to show)."""

from __future__ import annotations

import html
import math
import re
import threading
from pathlib import Path

import psycopg
import pytest
from p1_s04_world import ACTOR, owner_args, owner_run
from p1_s06_world import out
from p1_s14_world import (
    RESUME_TEXT,
    TYPE,
    VALUE_ID_BASE,
    argilla_stack,
    audit_world,
    current_resolved,
    dataset_records,
    draw,
    events,
    items,
    policy,
    pull,
    record_value_ids,
    report,
    rows_of,
    set_audit_rate,
    submit_verdicts,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb


def say(tag: str, text: object) -> None:
    print(f"RT14 {tag} {text}")


def env_secrets(env: Path) -> list[str]:
    keep = ("PASSWORD", "KEY", "URL", "SECRET", "TOKEN")
    vals = []
    for ln in env.read_text(encoding="utf-8").splitlines():
        k, _, v = ln.partition("=")
        if any(s in k.upper() for s in keep) and len(v) >= 8 and not v.startswith("http"):
            vals.append(v)
        elif k.upper().endswith("_URL") and "@" in v:  # a URL with credentials: its password part
            vals.append(re.sub(r"^[a-z+]+://[^:]*:([^@]*)@.*$", r"\1", v))
    return [v for v in vals if len(v) >= 8]


# ------------------------------------------------------------------ 01 statistics (no stack)


def test_rt14_01_stats_closed_forms_and_edges() -> None:
    from standard.audit import stats

    worst = 0.0
    for n in (1, 2, 5, 10, 50, 100, 298, 299, 300, 1000, 10**5, 10**6, 10**7):
        closed_upper = 1 - 0.05 ** (1 / n)  # x = 0: (1-p)^n = 0.05
        closed_lower = 0.05 ** (1 / n)  # x = n: p^n = 0.05
        worst = max(worst, abs(stats.clopper_pearson_upper(0, n) - closed_upper) / closed_upper)
        if n >= 2:
            worst = max(worst, abs(stats.clopper_pearson_lower(n, n) - closed_lower) / closed_lower)
        # upper(x) must equal the root of P(Bin(n, p) <= x) = 0.05 (checked by the cdf)
    say("01a-rel-error-vs-closed-form", f"{worst:.3e}")
    say("01b-299-298", (stats.clopper_pearson_upper(0, 299), stats.clopper_pearson_upper(0, 298)))
    bad = []
    for x, n in [(0, 0), (0, 1), (1, 1), (1, 2), (1, 5), (1, 6), (5, 100), (0, 300), (0, 299),
                 (299, 299), (0, 10**6), (10**6, 10**6)]:
        bad.append((x, n, stats.status(x, n, 0.01), stats.clopper_pearson_lower(x, n),
                    stats.clopper_pearson_upper(x, n)))
    for row in bad:
        say("01c-status", row)
    # cdf identity: P(X <= x | p = upper) = 0.05 and P(X >= x | p = lower) = 0.05
    from scipy.stats import binom

    ident = []
    for x, n in [(0, 50), (3, 100), (17, 100), (99, 100), (250, 10**4), (0, 10**6)]:
        up, lo = stats.clopper_pearson_upper(x, n), stats.clopper_pearson_lower(x, n)
        ident.append((x, n, float(binom.cdf(x, n, up)), float(binom.sf(x - 1, n, lo)) if x else None))
    say("01d-cdf-identity", ident)
    say("01e-garbage-x-gt-n", (stats.clopper_pearson_lower(5, 3), stats.clopper_pearson_upper(5, 3)))
    say("01f-nan-guard", math.isnan(stats.clopper_pearson_lower(5, 3)))
    # 1 error in 5: paused at the 1% target (the plan's rule), 1 in 6 is not
    say("01g-paused-1-of-5", stats.status(1, 5, 0.01))
    # float vs exact: the status at the boundary of the target
    t = stats.clopper_pearson_upper(0, 299)
    say("01h-boundary", (stats.status(0, 299, t), stats.status(0, 299, t * (1 - 1e-12))))


# ------------------------------------------------------------------ 02 double counting


@pytest.mark.review
def test_rt14_02_repeat_draw_pull_second_reviewer_edit(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=40, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        draw(w)
        draw(w)
        say("02a-items-after-3-draws", (len(items(w)), len(events(w, "audit.sample"))))
        ids = [r["value_id"] for r in items(w)]
        first = submit_verdicts(rest, {v: "correct" for v in ids})
        pull(w)
        pull(w)
        say("02b-after-2-pulls", (len(events(w, "audit.result")),
                                  sum(1 for r in items(w) if r["verdict"])))
        # a second reviewer answers the first 5 with wrong_entity AFTER the first reviewer: ignored?
        second = rest.new_user()
        recs = dataset_records(rest)
        for rec in recs[:5]:
            rest.submit(second, rec["id"], {"verdict": "wrong_entity"}, "submitted")
        del first
        pull(w)
        rep = report(w)
        say("02c-report-after-second-reviewer", rep.replace("\n", " | "))
        say("02d-results-events", len(events(w, "audit.result")))
        say("02e-verdicts", sorted({r["verdict"] for r in items(w)}))
        # a stray response of a different user on a record: which user is on the item?
        say("02f-reviewers", sorted({r["reviewer"] for r in items(w)}))


# ------------------------------------------------------------------ 03 stale answer on a re-drawn value


@pytest.mark.review
def test_rt14_03_redrawn_value_takes_the_old_answer(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=20, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: "correct" for v in ids})
        pull(w)
        victim = ids[0]
        # the approval of one value is replaced by another tier-0 approval (closed + new row), as a
        # later re-evaluation of a final value would do
        with w.work() as work:
            old = work.execute("SELECT * FROM work.value_mapping WHERE value_id = %s AND "
                               "valid_to IS NULL", [victim]).fetchone()
            work.execute("UPDATE work.value_mapping SET valid_to = now() WHERE mapping_id = %s",
                         [old["mapping_id"]])
            work.execute(
                "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
                "tier, ref_fingerprint, event_id) VALUES (%s, 'resolved', %s, %s, 'tier0.alias', "
                "0, %s, %s)",
                [victim, old["entity_id"], old["match_type"], old["ref_fingerprint"],
                 old["event_id"]])
        draw(w)  # top-up: the new approval is drawn and pushed as a second record of the value
        rows = items(w)
        new = [r for r in rows if r["value_id"] == victim and r["verdict"] is None]
        say("03a-new-item-open-before-pull", len(new))
        recs = [r for r in dataset_records(rest) if int(r["metadata"]["value_id"]) == victim]
        say("03b-records-of-the-value", len(recs))
        pull(w)  # nobody answered the new record
        rows = items(w)
        after = [r for r in rows if r["value_id"] == victim]
        say("03c-items-of-value-after-pull", [(r["audit_id"], r["verdict"], r["verdict_event"])
                                              for r in after])
        responses = rest.records(rest.must_dataset("std_audit_" + TYPE)["id"], "responses")
        mine = [r for r in responses if int(r["metadata"]["value_id"]) == victim]
        say("03d-responses-per-record", [len(r.get("responses", [])) for r in mine])


# ------------------------------------------------------------------ 04 concurrent pulls and draws


def _two(fn) -> list[object]:
    res: list[object] = [None, None]

    def go(i: int) -> None:
        try:
            res[i] = fn()
        except BaseException as e:  # noqa: BLE001
            res[i] = repr(e)

    ts = [threading.Thread(target=go, args=(i,)) for i in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return res


@pytest.mark.review
def test_rt14_04_two_pulls_at_once(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=300, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: ("wrong_entity" if i < 30 else "correct") for i, v in enumerate(ids)})
        before = len(policy(w))
        res = _two(lambda: run_std(["audit", "pull"], w.env))
        for i, r in enumerate(res):
            say(f"04a-pull-{i}", (getattr(r, "returncode", r), out(r)[-300:] if hasattr(r, "stdout") else r))
        say("04b-result-events", len(events(w, "audit.result")))
        say("04c-items-with-verdict", sum(1 for r in items(w) if r["verdict"]))
        say("04d-pause-events-versions", (len(events(w, "audit.pause")), len(policy(w)) - before))
        used = {r["verdict_event"] for r in items(w)}
        orphans = [e["event_id"] for e in events(w, "audit.result") if e["event_id"] not in used]
        say("04e-orphan-result-events", len(orphans))


@pytest.mark.review
def test_rt14_05_two_draws_at_once(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=2000, audit_rate=0.001,
                     offset_ids=True) as w:
        w.run_ok()
        res = _two(lambda: run_std(["audit", "draw", "--type", TYPE], w.env))
        for i, r in enumerate(res):
            say(f"05a-draw-{i}", (getattr(r, "returncode", r), out(r)[-200:] if hasattr(r, "stdout") else r))
        say("05b-items-vs-expected", (len(items(w)), math.ceil(0.001 * 2000)))
        say("05c-sample-events", len(events(w, "audit.sample")))
        say("05d-argilla-records", len(dataset_records(rest)))


# ------------------------------------------------------------------ 05 hostile values through the draw


HOSTILE = [
    '<img src=x onerror="window.__xss=1">',
    '"><svg/onload=window.__xss=2>',
    "javascript:window.__xss=3",
    "[click](javascript:window.__xss=4)",
    "‮<script>window.__xss=5</script>",
    "&lt;b&gt; &amp; &#x3c;script&#x3e;",
    "a" * 2600,
    "x'; DROP TABLE work.audit_item; --",
    "%s %(x)s {0} {{}} $1 \\x00 \\u0000",
]


@pytest.mark.review
def test_rt14_06_hostile_values_and_names_through_draw(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=0, audit_rate=1.0,
                     offset_ids=True) as w:
        for h in HOSTILE:
            norm = h.strip().lower()
            eid = w.plant_entity([norm])
            # entity name hostile too
            with w.ref() as ref:
                ref.execute("UPDATE ref.entity_name SET name = %s WHERE entity_id = %s",
                            [f"<b onmouseover=alert(1)>{h[:30]}</b>", eid])
            w.add_source_values([norm])
        r = w.std_run()
        say("06a-run", (r.returncode, out(r)[-200:]))
        say("06b-resolved", sum(1 for m in w.current().values() if m["state"] == "resolved"))
        res = run_std(["audit", "draw", "--type", TYPE], w.env)
        say("06c-draw", (res.returncode, out(res)[-300:]))
        recs = dataset_records(rest)
        say("06d-records", len(recs))
        bad = 0
        for rec in recs:
            for name, text in rec["fields"].items():
                if re.search(r"[<>\"']", text):
                    bad += 1
                    say("06e-RAW-CHAR", (name, text[:80]))
        say("06f-records-with-raw-chars", bad)
        # the stored text is exactly the escape of the cut original for the value field
        for rec in recs:
            v = rec["fields"]["value"]
            say("06g-value", (len(v), v[:60]))


# ------------------------------------------------------------------ 06 pause / resume


@pytest.mark.review
def test_rt14_07_resume_cycle_and_repause(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=100, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: ("wrong_entity" if i < 5 else "correct") for i, v in enumerate(ids)})
        out_pull = pull(w)
        say("07a-pull", out_pull)
        say("07b-paused", [p["tier0_paused"] for p in policy(w)])
        files = list((w.env.parent / "audit-reports").glob("*"))
        say("07c-report-files", [f.name for f in files])
        # secrets in the report, the pull output and the events
        secrets = env_secrets(w.env)
        blob = out_pull + "".join(f.read_text() for f in files)
        with w.work() as work:
            blob += str(work.execute("SELECT json_agg(e) AS j FROM work.decision_event e").fetchone())
        say("07d-secrets-found", [s[:3] + "..." for s in secrets if s in blob])
        say("07e-nsecrets-checked", len(secrets))
        # resume: wrong text, system actor type, no tty, unknown type
        code, text = owner_run(w.env, owner_args("audit", "resume", "--type", TYPE), RESUME_TEXT,
                               answer="resume tier0 skill ")
        say("07f-resume-wrong-text", (code, len(policy(w))))
        r = run_std(["audit", "resume", "--type", TYPE, "--actor", "x", "--actor-type", "system"],
                    w.env)
        say("07g-resume-system", (r.returncode, len(policy(w))))
        r = run_std(["audit", "resume", "--type", "nope", "--actor", ACTOR, "--actor-type", "human"],
                    w.env)
        say("07h-resume-unknown-type", (r.returncode, out(r)[-150:]))
        code, text = owner_run(w.env, owner_args("audit", "resume", "--type", TYPE), RESUME_TEXT)
        say("07i-resume", (code, [p["tier0_paused"] for p in policy(w)]))
        code, text = owner_run(w.env, owner_args("audit", "resume", "--type", TYPE), RESUME_TEXT)
        say("07j-resume-again", (code, text[-120:].replace("\n", " ")))
        # pull without a new verdict: still resumed?
        pull(w)
        say("07k-after-pull-no-new-verdict", [p["tier0_paused"] for p in policy(w)])
        # more approvals arrive, the top-up draw takes them, one is answered 'correct'
        extra = [f"{w.prefix} extra {i}" for i in range(3)]
        for n in extra:
            w.plant_entity([n])
        w.add_source_values(extra)
        w.run_ok()
        draw(w)
        new_ids = [r["value_id"] for r in items(w) if r["verdict"] is None]
        say("07l-new-items", len(new_ids))
        submit_verdicts(rest, {new_ids[0]: "correct"})
        pull(w)
        say("07m-after-one-correct-verdict", [p["tier0_paused"] for p in policy(w)])
        rep = report(w)
        say("07n-report", rep.replace("\n", " | "))


@pytest.mark.review
def test_rt14_08_tiny_n_pauses_and_unsure_only(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=20, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        # 1 wrong + 4 correct of 20 audited, the other 15 unanswered
        submit_verdicts(rest, {v: ("wrong_entity" if i == 0 else "correct")
                               for i, v in enumerate(ids[:5])})
        say("08a-pull", pull(w))
        say("08b-paused", [p["tier0_paused"] for p in policy(w)])
        say("08c-report", report(w).replace("\n", " | "))


@pytest.mark.review
def test_rt14_09_all_unsure(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=30, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: "unsure" for v in ids})
        say("09a-pull", pull(w))
        say("09b-report", report(w).replace("\n", " | ")[:300])
        say("09c-paused", [p["tier0_paused"] for p in policy(w)])
        draw(w)
        say("09d-draw-after-all-unsure", len(items(w)))


# ------------------------------------------------------------------ 07 hostile --type, Argilla down, strays


@pytest.mark.review
def test_rt14_10_hostile_type_down_argilla_stray_record(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=10, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        for t in ["skill'; DROP TABLE work.audit_item; --", "../../tmp/x", "", "SKILL", "skill "]:
            for cmd in ("draw", "report"):
                r = run_std(["audit", cmd, "--type", t], w.env)
                say("10a-hostile-type", (cmd, repr(t), r.returncode, out(r)[-120:].replace("\n", " ")))
        say("10b-table-still-there", w.scalar("SELECT count(*) AS n FROM work.audit_item"))
        # Argilla unreachable: draw rolls back?
        from p1_s04_world import set_env

        good = svc.url
        key = svc.api_key
        set_env(w.env, STD_ARGILLA_URL="http://127.0.0.1:1")
        r = run_std(["audit", "draw", "--type", TYPE], w.env)
        say("10c-draw-argilla-down", (r.returncode, out(r)[-250:].replace("\n", " ")))
        say("10d-items-after-failed-draw", (len(items(w)), len(events(w, "audit.sample"))))
        say("10e-key-in-output", key in out(r))
        set_env(w.env, STD_ARGILLA_URL=good, STD_ARGILLA_API_KEY="wrong-key-0123456789")
        r = run_std(["audit", "draw", "--type", TYPE], w.env)
        say("10f-draw-wrong-key", (r.returncode, out(r)[-250:].replace("\n", " ")))
        say("10g-items-after-wrong-key", (len(items(w)), len(events(w, "audit.sample"))))
        set_env(w.env, STD_ARGILLA_API_KEY=key)
        draw(w)
        say("10h-items", len(items(w)))
        # a stray record without metadata.value_id, answered
        ds = rest.must_dataset("std_audit_" + TYPE)
        st, body = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records",
                             [{"fields": {"value": "stray", "context": "{}", "approved_entity": "0: x"}}])
        say("10i-stray-record-post", (st, str(body)[:120]))
        stray = [r for r in rest.records(ds["id"]) if "value_id" not in (r.get("metadata") or {})]
        rev = rest.new_user()
        for s in stray:
            rest.submit(rev, s["id"], {"verdict": "wrong_entity"}, "submitted")
        for rec in dataset_records(rest)[:3]:
            if "value_id" in (rec.get("metadata") or {}):
                rest.submit(rev, rec["id"], {"verdict": "wrong_entity"}, "submitted")
        r = run_std(["audit", "pull"], w.env)
        say("10j-pull-with-stray", (r.returncode, out(r)[-250:].replace("\n", " ")))
        say("10k-verdicts-written", sum(1 for x in items(w) if x["verdict"]))


# ------------------------------------------------------------------ 08 the report file location


@pytest.mark.review
def test_rt14_11_report_file_location_and_mode(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=10, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: "wrong_entity" for v in ids})
        pull(w)
        for f in (w.env.parent / "audit-reports").glob("*"):
            st = f.stat()
            say("11a-report-file", (str(f.relative_to(w.env.parent)), oct(st.st_mode & 0o777)))
        git = Path(__file__).parents[3]
        say("11b-repo-has-audit-reports-dir", (git / "audit-reports").exists())


# ------------------------------------------------------------------ round 1b


@pytest.mark.review
def test_rt14_12_two_draws_at_once_dataset_exists(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=1000, audit_rate=0.001,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)  # 1 item, creates the dataset
        say("12a-first-draw", len(items(w)))
        set_audit_rate(w, 0.003)  # top-up: ceil(0.003 * 1000) - 1 = 2 for each of two draws
        res = _two(lambda: run_std(["audit", "draw", "--type", TYPE], w.env))
        for i, r in enumerate(res):
            say(f"12b-draw-{i}", (getattr(r, "returncode", r), out(r)[-160:].replace("\n", " ")))
        say("12c-items-vs-allowed", (len(items(w)), math.ceil(0.003 * 1000)))
        say("12d-sample-events", len(events(w, "audit.sample")))
        say("12e-argilla-records", len(dataset_records(rest)))


@pytest.mark.review
def test_rt14_13_stray_record_via_bulk_endpoint(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=10, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ds = rest.must_dataset("std_audit_" + TYPE)
        st, body = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records/bulk",
                             {"items": [{"fields": {"value": "stray", "context": "{}",
                                                    "approved_entity": "0: x"}}]})
        say("13a-stray-post", (st, str(body)[:100]))
        st2, body2 = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records/bulk",
                               {"items": [{"fields": {"value": "stray2", "context": "{}",
                                                      "approved_entity": "0: x"},
                                           "metadata": {"value_id": "abc"}}]})
        say("13b-stray-nonint-post", (st2, str(body2)[:100]))
        rev = rest.new_user()
        for rec in rest.records(ds["id"]):
            md = rec.get("metadata") or {}
            if md.get("value_id") in (None, "abc"):
                rest.submit(rev, rec["id"], {"verdict": "wrong_entity"}, "submitted")
        for rec in rest.records(ds["id"])[:3]:
            if (rec.get("metadata") or {}).get("value_id") not in (None, "abc"):
                rest.submit(rev, rec["id"], {"verdict": "correct"}, "submitted")
        r = run_std(["audit", "pull"], w.env)
        say("13c-pull-with-stray", (r.returncode, out(r)[-300:].replace("\n", " ")))
        say("13d-verdicts-written", sum(1 for x in items(w) if x["verdict"]))
