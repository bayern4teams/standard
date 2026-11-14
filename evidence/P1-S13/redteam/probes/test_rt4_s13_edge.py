"""Round 2 follow-up of RT13 02 and 03: probe 03 sent `ai_opinions` to audit pushes (a probe
error, KeyError), and probe 02 used hostile `agent` names that Argilla refuses (422), so the
suggestion VALUES were never shown to the UI. This probe repeats them with correct records.
Copied by hand to tests/contract/p1_s13/test_zz_rt4_s13.py on the server, run, removed again."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from p1_s13_world import Rest, adapter, new_type, squash
from test_p1_s13_browser import dataset_url, login, set_mode


def say(tag: str, text: object) -> None:
    print(f"RT13d {tag} {text}")


A = {"value_id": 1, "batch": 1, "value": "v", "context": "c", "approved_entity": "x"}


def attempt(tag: str, fn: Any) -> None:
    try:
        say(tag, f"ok {str(fn())[:100]}")
    except Exception as e:  # noqa: BLE001
        say(tag, f"ERROR {type(e).__name__}: {str(e)[:200]}")


def test_rt13d_edges(request: pytest.FixtureRequest) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    et = new_type()
    attempt("03a-empty", lambda: ad.push_audit(et, [{**A, "value": ""}]))
    et = new_type()
    attempt("03b-nul", lambda: ad.push_audit(et, [{**A, "value": "a\x00b"}]))
    ds = rest.dataset(f"std_audit_{et}")
    say("03b2-stored", [r["fields"]["value"] for r in rest.records(ds["id"])] if ds else None)
    et = new_type()
    attempt("03c-none", lambda: ad.push_audit(et, [{**A, "value": None}]))
    et = new_type()
    attempt("03d-surrogate", lambda: ad.push_audit(et, [{**A, "value": "a\ud800b"}]))
    et = new_type()
    attempt("03e-value_id-str", lambda: ad.push_audit(et, [{**A, "value_id": "1'; DROP"}]))
    ds = rest.dataset(f"std_audit_{et}")
    say("03e2-meta", [r["metadata"] for r in rest.records(ds["id"])] if ds else None)
    et = new_type()
    attempt("03f-unknown-key", lambda: ad.push_audit(et, [{**A, "evil": "y"}]))
    et = new_type()
    attempt("03g-type-space", lambda: ad.push_audit("a b/c", [A]))
    et = new_type()
    attempt("03h-cut-2001-amp", lambda: ad.push_audit(et, [{**A, "value": "&" * 2001}]))
    ds = rest.dataset(f"std_audit_{et}")
    if ds:
        r0 = rest.records(ds["id"])[0]
        say("03h2-len-meta-halfentity", (len(r0["fields"]["value"]), r0["metadata"],
                                         bool(re.fullmatch(r"(&amp;)+", r0["fields"]["value"]))))
    et = new_type()
    attempt("03i-surrogate-pair-cut", lambda: ad.push_audit(et, [{**A, "value": "😀" * 2001}]))
    et = new_type()
    attempt("03j-multi-record-one-bad", lambda: ad.push_audit(et, [A, {**A, "value_id": 2, "value": None}]))
    ds = rest.dataset(f"std_audit_{et}")
    say("03j2-records-after-partial-failure", len(rest.records(ds["id"])) if ds else "no dataset")
    et = new_type()
    attempt("03k-empty-list", lambda: ad.push_audit(et, []))
    say("03k2-dataset-after-empty", rest.dataset(f"std_audit_{et}") is not None)


@pytest.mark.review_browser
def test_rt13d_suggestions_in_ui(request: pytest.FixtureRequest, tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    et = new_type()
    pay = ['<img src=x onerror="window.__xss=1">', "<svg/onload=window.__xss=2>",
           "</textarea><img src=x onerror=window.__xss=3>", "[x](javascript:window.__xss=4)"]
    for i, p in enumerate(pay, 1):
        ad.push_review(et, [{"value_id": i, "batch": 1, "value": "v", "context": "c",
                             "candidates": ["a"], "ai_opinions": "o",
                             "suggestions": {"choice": "c1", "match_type": "exact",
                                             "alias_scope": "binding", "note": p,
                                             "other_entity_id": p}}], agent="claude-opus")
    ds = rest.must_dataset(f"std_review_{et}")
    recs = rest.records(ds["id"], "suggestions")
    say("02b-suggestion-values-stored", sorted({str(s.get("value")) for r in recs for s in r.get("suggestions", []) if "<" in str(s.get("value"))})[:4])
    reviewer = rest.new_user()
    seen = {}
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        page = b.new_context().new_page()
        page.on("dialog", lambda d: (say("02d-DIALOG", d.message), d.dismiss()))
        login(page, svc, reviewer)
        for i in range(1, len(pay) + 1):
            page.goto(dataset_url(svc, ds["id"], i))
            set_mode(page, False, tmp_path / f"s{i}.png")
            page.wait_for_timeout(3500)
            text = squash(page.inner_text("body"))
            vals = page.evaluate("Array.from(document.querySelectorAll('textarea,input')).map(e=>e.value).filter(v=>v.includes('xss'))")
            inj = page.evaluate("[document.querySelectorAll('img[src=x]').length, document.querySelectorAll('[onerror],[onload]').length, typeof window.__xss]")
            say("02e-page", (i, "xss in text" if "xss" in text else "no xss in text", vals[:2], inj))
        b.close()


@pytest.mark.review_browser
def test_rt13d_reused_markdown_dataset_and_reprs(request: pytest.FixtureRequest, tmp_path: Path) -> None:
    """A dataset that exists already with `use_markdown=True` (made by hand or by an older release)
    is reused unchecked by `_push`; does the escaped payload still become a live link?"""
    import argilla as rg
    from playwright.sync_api import sync_playwright

    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    say("05d-repr-adapter-has-key", svc.api_key in repr(ad))
    say("05e-repr-http-headers-has-key", svc.api_key in repr(ad.http.headers))
    say("05f-repr-client-has-key", svc.api_key in repr(ad.client) or svc.api_key in str(vars(ad.client)))
    name = new_type()
    client = rg.Argilla(api_url=svc.url, api_key=svc.api_key)
    rg.Dataset(name=f"std_audit_{name}", workspace=svc.env["WORKSPACE"], client=client,
               settings=rg.Settings(
                   fields=[rg.TextField(name=f, use_markdown=True) for f in ("value", "context", "approved_entity")],
                   questions=[rg.LabelQuestion(name="verdict", labels=["correct", "wrong_entity", "wrong_match_type", "invalid_value", "unsure"])],
                   allow_extra_metadata=True)).create()
    pay = "[click](javascript:window.__xss=1) ![i](x \"onerror=window.__xss=2\") <b>bold</b> **strong**"
    ad.push_audit(name, [{**A, "value": pay, "context": pay, "approved_entity": pay}])
    ds = rest.must_dataset(f"std_audit_{name}")
    say("04c-stored", rest.records(ds["id"])[0]["fields"]["value"])
    reviewer = rest.new_user()
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        page = b.new_context().new_page()
        login(page, svc, reviewer)
        page.goto(dataset_url(svc, ds["id"], 1))
        set_mode(page, False, tmp_path / "m.png")
        page.wait_for_timeout(3500)
        say("04e-live-links-and-tags", page.evaluate(
            "[Array.from(document.querySelectorAll('a')).map(a=>a.getAttribute('href')).filter(h=>h&&h.includes('xss')),"
            " document.querySelectorAll('strong,b').length, document.querySelectorAll('img[src=x]').length]"))
        page.evaluate("Array.from(document.querySelectorAll('a')).filter(a=>(a.getAttribute('href')||'').includes('xss')).forEach(a=>a.click())")
        page.wait_for_timeout(1000)
        say("04f-xss-after-click", page.evaluate("typeof window.__xss"))
        b.close()
