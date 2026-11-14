"""Red-team probes of P1-S13 (round 1). Not a contract test: copied by hand to the server clone as
tests/contract/p1_s13/test_zz_rt_s13.py (untracked) so that it finds the fixtures and helpers of
the locked tests, run, then removed again. Every probe prints `RT13 <id> ...` lines."""

from __future__ import annotations

import html
import logging
import re
import time
from pathlib import Path
from typing import Any

import pytest
from p1_s13_world import Rest, adapter, new_type, squash
from test_p1_s13_browser import dataset_url, login, set_mode

OWASP = [
    "<script>window.__xss=1</script>",
    '<IMG SRC="javascript:window.__xss=2">',
    "<IMG SRC=javascript:window.__xss=3>",
    "<IMG SRC=`javascript:window.__xss=4`>",
    '<IMG """><SCRIPT>window.__xss=5</SCRIPT>">',
    '<IMG SRC=# onmouseover="window.__xss=6">',
    '<IMG SRC=/ onerror="window.__xss=7"></img>',
    "<IMG SRC=&#106;&#97;&#118;&#97;&#115;&#99;&#114;&#105;&#112;&#116;&#58;window.__xss=8>",
    '<IMG SRC="jav&#x09;ascript:window.__xss=9">',
    "<BODY ONLOAD=window.__xss=10>",
    "<svg/onload=window.__xss=11>",
    '<iframe src="javascript:window.__xss=12"></iframe>',
    '<INPUT TYPE="IMAGE" SRC="javascript:window.__xss=13">',
    '<LINK REL="stylesheet" HREF="javascript:window.__xss=14">',
    "<STYLE>@import'javascript:window.__xss=15';</STYLE>",
    '<DIV STYLE="background-image: url(javascript:window.__xss=16)">x</DIV>',
    '<A HREF="javascript:window.__xss=17">x</A>',
    '<META HTTP-EQUIV="refresh" CONTENT="0;url=javascript:window.__xss=18">',
    "<details open ontoggle=window.__xss=19>x</details>",
    '<math><mtext><table><mglyph><style><!--</style><img title="--&gt;&lt;img src=1 '
    'onerror=window.__xss=20&gt;">',
    '<video><source onerror="window.__xss=21"></video>',
    '<object data="data:text/html,<script>window.__xss=22</script>"></object>',
    "{{constructor.constructor('window.__xss=23')()}}",
    "${window.__xss=24}",
    '<a href="data:text/html;base64,PHNjcmlwdD53aW5kb3cuX194c3M9MjU8L3NjcmlwdD4=">x</a>',
    "<img src=x onerror=&#x77;indow.__xss=26>",
    "<scr<script>ipt>window.__xss=27</scr</script>ipt>",
    "<svg><animate onbegin=window.__xss=28 attributeName=x dur=1s></svg>",
    "</textarea><img src=x onerror=window.__xss=29>",
    "[a](<javascript:window.__xss=30>)",
    "<!--<img src=\"--><img src=x onerror=window.__xss=31>",
    "<a href=\"&#x6A;avascript:window.__xss=32\">x</a>",
    "‮<img src=x onerror=window.__xss=33>‬",
    "<plaintext>window.__xss=34",
    "<xmp><img src=x onerror=window.__xss=35></xmp>",
]


def say(tag: str, text: object) -> None:
    print(f"RT13 {tag} {text}")


def _open_all(svc: Any, rest: Rest, names: list[str], n: int, shot_dir: Path, tag: str,
              views: tuple[str, ...] = ("annotation",)) -> tuple[list[str], list[str], dict[str, str]]:
    from playwright.sync_api import sync_playwright

    reviewer = rest.new_user()
    dialogs: list[str] = []
    ran: list[str] = []
    seen: dict[str, str] = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
            page.on("popup", lambda p: ran.append(f"popup {p.url}"))
            login(page, svc, reviewer)
            for name in names:
                ds_id = rest.must_dataset(name)["id"]
                for view in views:
                    for i in range(1, n + 1):
                        page.goto(dataset_url(svc, ds_id, i))
                        set_mode(page, view == "bulk", shot_dir / f"{tag}-{name}-{view}-{i}.png")
                        page.wait_for_timeout(3000)
                        t = page.evaluate("typeof window.__xss")
                        if t != "undefined":
                            ran.append(f"{name}/{view}/{i}: typeof __xss = {t}")
                        seen[f"{name}/{view}/{i}"] = squash(page.inner_text("body"))
        finally:
            browser.close()
    return dialogs, ran, seen


@pytest.mark.review_browser
def test_rt13_01_owasp_payloads_in_ui(request: pytest.FixtureRequest, tmp_path: Path) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    etype = new_type()
    for i, p in enumerate(OWASP, 1):
        ad.push_audit(etype, [{"value_id": i, "batch": 1, "value": p, "context": p,
                               "approved_entity": p}])
        ad.push_review(etype, [{"value_id": i, "batch": 1, "value": p, "context": p,
                                "candidates": [p, p + "2"], "ai_opinions": p}])
    names = [f"std_audit_{etype}", f"std_review_{etype}"]
    say("01a-payloads", len(OWASP))
    dialogs, ran, seen = _open_all(svc, rest, names, len(OWASP), tmp_path, "owasp")
    say("01b-dialogs", dialogs)
    say("01c-xss-ran", ran)
    # literal text visible? (payload text after squash appears in the page of its record)
    missing = []
    for name in names:
        for i, p in enumerate(OWASP, 1):
            if squash(p)[:25] not in seen[f"{name}/annotation/{i}"]:
                missing.append((name, i))
    say("01d-payload-text-not-visible-as-literal", missing)


@pytest.mark.review_browser
def test_rt13_02_unescaped_paths_suggestions_and_agent(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    etype = new_type()
    pl = OWASP[:8]
    for i, p in enumerate(pl, 1):
        try:
            ad.push_review(
                etype,
                [{"value_id": i, "batch": 1, "value": "v", "context": "c", "candidates": ["a"],
                  "ai_opinions": "o",
                  "suggestions": {"choice": "c1", "match_type": "exact", "alias_scope": "binding",
                                  "note": p, "other_entity_id": p}}],
                agent=p,
            )
        except Exception as e:  # noqa: BLE001
            say("02a-push-error", repr(e)[:300])
    ds = rest.must_dataset(f"std_review_{etype}")
    recs = rest.records(ds["id"], "suggestions")
    stored = [(s["question_id"] and s.get("value"), s.get("agent")) for r in recs
              for s in r.get("suggestions", [])]
    say("02b-suggestions-stored-raw", [x for x in stored if x[0] and "<" in str(x[0])][:3])
    say("02c-agent-stored-raw", [x[1] for x in stored if x[1] and "<" in str(x[1])][:3])
    dialogs, ran, seen = _open_all(svc, rest, [f"std_review_{etype}"], len(pl), tmp_path, "sugg")
    say("02d-dialogs", dialogs)
    say("02e-xss-ran", ran)


def test_rt13_03_inputs_edge(request: pytest.FixtureRequest) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    et = new_type()

    def attempt(tag: str, fn: Any) -> None:
        try:
            r = fn()
            say(tag, f"ok {str(r)[:100]}")
        except Exception as e:  # noqa: BLE001
            say(tag, f"ERROR {type(e).__name__}: {str(e)[:200]}")

    base = {"value_id": 1, "batch": 1, "value": "v", "context": "c", "ai_opinions": "o"}
    attempt("03a-empty-value", lambda: ad.push_audit(et, [{**base, "value": "", "approved_entity": "x"}]))
    attempt("03b-nul-char", lambda: ad.push_audit(et, [{**base, "value": "a\x00b", "approved_entity": "x"}]))
    attempt("03c-none-value", lambda: ad.push_audit(et, [{**base, "value": None, "approved_entity": "x"}]))
    attempt("03d-lone-surrogate", lambda: ad.push_audit(et, [{**base, "value": "a\ud800b", "approved_entity": "x"}]))
    attempt("03e-25-candidates", lambda: ad.push_review(
        et, [{**base, "candidates": [f"cand {i}" for i in range(25)]}]))
    ds = rest.dataset(f"std_review_{et}")
    if ds:
        recs = rest.records(ds["id"])
        say("03f-candidates-field-of-25", recs[0]["fields"]["candidates"].count("\n") + 1 if recs else None)
        say("03f2-has-c21-line", bool(recs and "c21:" in recs[0]["fields"]["candidates"]))
    et2 = new_type()
    attempt("03g-newline-spoof", lambda: ad.push_review(
        et2, [{**base, "candidates": ["Alpha", "Beta\nc1: Gamma (spoofed)"]}]))
    ds = rest.dataset(f"std_review_{et2}")
    if ds:
        say("03h-spoofed-field", repr(rest.records(ds["id"])[0]["fields"]["candidates"]))
    et3 = new_type()
    attempt("03i-big-candidates", lambda: ad.push_review(
        et3, [{**base, "candidates": ["<" * 5000] * 20}]))
    ds = rest.dataset(f"std_review_{et3}")
    if ds:
        say("03j-big-field-len", len(rest.records(ds["id"])[0]["fields"]["candidates"]))
    et4 = new_type()
    attempt("03k-value-id-str", lambda: ad.push_audit(et4, [{**base, "value_id": "1'; DROP", "approved_entity": "x"}]))
    attempt("03l-missing-key", lambda: ad.push_audit(et4, [{"value_id": 1, "batch": 1, "value": "v"}]))
    attempt("03m-unknown-key", lambda: ad.push_audit(et4, [{**base, "approved_entity": "x", "evil": "y"}]))
    ds = rest.dataset(f"std_audit_{et4}")
    if ds:
        say("03n-fields-of-unknown-key-record", [list(r["fields"]) for r in rest.records(ds["id"])][:3])
    attempt("03o-long-type", lambda: ad.push_audit("t" * 300, [{**base, "approved_entity": "x"}]))
    attempt("03p-type-with-space", lambda: ad.push_audit("a b/c", [{**base, "approved_entity": "x"}]))
    attempt("03q-pull-missing-dataset", lambda: ad.pull("std_audit_nonexistent"))
    attempt("03r-escape-literal", lambda: html.escape("x"))
    # the 2000 cut: boundary and entity-halving
    et5 = new_type()
    attempt("03s-cut", lambda: ad.push_audit(et5, [{**base, "value": "&" * 2001, "approved_entity": "x"}]))
    ds = rest.dataset(f"std_audit_{et5}")
    if ds:
        r0 = rest.records(ds["id"])[0]
        say("03t-cut-field-len-and-meta", (len(r0["fields"]["value"]), r0["metadata"]))
        say("03u-no-half-entity", bool(re.fullmatch(r"(&amp;)+", r0["fields"]["value"])))


@pytest.mark.review
def test_rt13_04_pull_pagination_and_settings_reuse(request: pytest.FixtureRequest) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    et = new_type()
    n = 450
    recs = [{"value_id": i, "batch": 1, "value": f"v{i}", "context": "c", "approved_entity": "x"}
            for i in range(n)]
    for k in range(0, n, 150):
        ad.push_audit(et, recs[k : k + 150])
    ds = rest.must_dataset(f"std_audit_{et}")
    server = rest.records(ds["id"])
    user = rest.new_user()
    for r in server:
        rest.submit(user, r["id"], {"verdict": "correct"}, "submitted")
    t0 = time.time()
    got = ad.pull(f"std_audit_{et}")
    say("04a-pull-450", (len(got), len({g["record_id"] for g in got}),
                         len({g["value_id"] for g in got}), f"{time.time() - t0:.1f}s"))
    # same timestamp ties: how many distinct inserted_at do the records have?
    say("04b-distinct-record-inserted_at", len({r["inserted_at"] for r in server}))
    # settings reuse: a dataset made with markdown fields is reused unchecked
    import argilla as rg

    name = f"std_audit_{new_type()}"[len("std_audit_"):]
    client = rg.Argilla(api_url=svc.url, api_key=svc.api_key)
    settings = rg.Settings(
        fields=[rg.TextField(name=f, use_markdown=True) for f in ("value", "context", "approved_entity")],
        questions=[rg.LabelQuestion(name="verdict", labels=["correct", "wrong_entity",
                                                            "wrong_match_type", "invalid_value", "unsure"])],
        allow_extra_metadata=True,
    )
    rg.Dataset(name=f"std_audit_{name}", workspace=svc.env["WORKSPACE"], settings=settings,
               client=client).create()
    try:
        ad.push_audit(name, [{"value_id": 1, "batch": 1, "value": "[x](javascript:alert(1))",
                              "context": "c", "approved_entity": "x"}])
        d2 = rest.must_dataset(f"std_audit_{name}")
        say("04c-reused-fields-use_markdown", {k: v["settings"].get("use_markdown")
                                               for k, v in rest.fields(d2["id"]).items()})
    except Exception as e:  # noqa: BLE001
        say("04c-error", repr(e)[:300])
    # a dataset with a missing question: reused, push ok, pull?
    name2 = new_type()
    rg.Dataset(name=f"std_audit_{name2}", workspace=svc.env["WORKSPACE"], client=client,
               settings=rg.Settings(fields=[rg.TextField(name="value")],
                                    questions=[rg.LabelQuestion(name="other", labels=["a", "b"])],
                                    allow_extra_metadata=True)).create()
    try:
        ad.push_audit(name2, [{"value_id": 1, "batch": 1, "value": "v", "context": "c",
                               "approved_entity": "x"}])
        say("04d-mismatch-push", "ok (no error)")
    except Exception as e:  # noqa: BLE001
        say("04d-mismatch-push", f"error {type(e).__name__}: {str(e)[:200]}")


def test_rt13_05_secret_in_logs(request: pytest.FixtureRequest, caplog: Any) -> None:
    svc = request.getfixturevalue("argilla")
    ad_logger = logging.getLogger()
    caplog.set_level(logging.DEBUG)
    ad = adapter(svc)
    et = new_type()
    ad.push_audit(et, [{"value_id": 1, "batch": 1, "value": "v", "context": "c", "approved_entity": "x"}])
    ad.pull(f"std_audit_{et}")
    text = "\n".join(r.getMessage() for r in caplog.records)
    say("05a-log-lines", len(caplog.records))
    say("05b-key-in-log", svc.api_key in text)
    say("05c-repr-of-adapter", svc.api_key in repr(ad) or svc.api_key in repr(ad.http.headers))
    del ad_logger
