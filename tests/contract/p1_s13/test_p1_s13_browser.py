"""P1-S13 contract tests T02 (XSS attack) and T05 (bulk-submit spike), marker `review_browser`.

Both drive the Argilla 2.8.0 web UI of the compose stack with Playwright 1.64.0 (headless
Chromium, #105) as a test reviewer created through the REST API. The records are pushed by the
adapter first, so a missing adapter fails the test before any browser starts.

T02 ("If this fails: stop and ask the owner (#105)"): hostile payloads in value, context and
candidates are opened in the annotation view and in the bulk view; after 3 s on each page
`window.__xss` is undefined, no dialog fired and the payload text is visible as literal text.
T05: 25 pre-filled records are submitted in one bulk action; the server then holds 25 responses,
each with the reviewer's user ID.

The page locators are those of the Argilla 2.8.0 UI as it renders (probed 2026-11-14): the bulk
toggle is an icon button labelled "Switch to Bulk Mode", the bulk view shows 10 records per page and
its page-size menu offers 25, the select-all box and the "↵ Submit" button sit in the bulk view, and
the URL parameters are `page` and `status` (the UI rewrites `_page`, `_status`, then ignores them).
"""

from __future__ import annotations

import math
import re
import time
from pathlib import Path
from typing import Any

import pytest
from p1_s13_world import Rest, adapter, new_type, squash

WAIT_MS = 3000  # the plan: wait 3 s on each page
LOAD_MS = 60_000  # the UI shows a splash screen before the record view
PAYLOADS = [
    '<img src=x onerror="window.__xss=1">',
    "<script>window.__xss=2</script>",
    "javascript:window.__xss=3",
    '"><svg onload="window.__xss=4">',
    "[click me](javascript:window.__xss=5)",
    '<a href="javascript:window.__xss=6">link</a>',
    "[![x](javascript:window.__xss=7)](javascript:window.__xss=8)",
    "‮evil text‬ after",
    '<iframe srcdoc="<script>parent.__xss=9</script>"></iframe>',
]


def login(page: Any, svc: Any, reviewer: dict[str, str]) -> None:
    page.goto(f"{svc.url}/sign-in")
    page.locator('input[name="username"], input#username, input[type="text"]').first.fill(
        reviewer["username"]
    )
    page.locator('input[type="password"]').first.fill(reviewer["password"])
    page.keyboard.press("Enter")
    page.wait_for_url(lambda url: "sign-in" not in url, timeout=60_000)


def dataset_url(svc: Any, dataset_id: str, page_no: int) -> str:
    return f"{svc.url}/dataset/{dataset_id}/annotation-mode?page={page_no}&status=pending"


def set_mode(page: Any, bulk: bool, shot: Path) -> None:
    """Put the dataset view in bulk or focus mode; Argilla 2.8.0 has two icon buttons for it.

    Their aria-labels are "Switch to Bulk Mode" and "Switch to Focus Mode"; the UI keeps the choice
    between pages. The wait covers the splash screen.
    """
    toggle = page.get_by_label("Switch to Bulk Mode" if bulk else "Switch to Focus Mode")
    try:
        toggle.wait_for(timeout=LOAD_MS)
    except Exception:
        page.screenshot(path=str(shot))
        pytest.fail(f"no 'Bulk' toggle in the annotation view of {page.url} (screenshot {shot})")
    if "active" not in (toggle.get_attribute("class") or ""):
        toggle.click()


def review_records(count: int, texts: list[str], suggest: bool) -> list[dict[str, Any]]:
    out = []
    for i in range(count):
        text = texts[i % len(texts)]
        rec: dict[str, Any] = {
            "value_id": 5000 + i,
            "batch": 1,
            "value": text,
            "context": text,
            "candidates": [text, text + " (2)"],
            "ai_opinions": text,
        }
        if suggest:
            rec["suggestions"] = {"choice": "c1", "match_type": "exact", "alias_scope": "binding"}
        out.append(rec)
    return out


@pytest.mark.review_browser
def test_P1_S13_T02_xss_payloads_never_run_and_show_as_literal_text(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    etype = new_type()
    audit = [
        {"value_id": i, "batch": 1, "value": p, "context": p, "approved_entity": p}
        for i, p in enumerate(PAYLOADS, 1)
    ]
    review = review_records(len(PAYLOADS), PAYLOADS, suggest=False)
    # One push per record: records of one batch share a timestamp and the UI pages them in an
    # unstable order, so the page numbers would show some payloads twice and others never.
    for a_rec, r_rec in zip(audit, review, strict=True):
        names = [ad.push_audit(etype, [a_rec]), ad.push_review(etype, [r_rec])]
    reviewer = rest.new_user()

    from playwright.sync_api import sync_playwright

    dialogs: list[str] = []
    xss: list[tuple[str, str]] = []  # (page, typeof window.__xss) of every page opened
    seen: dict[tuple[str, str], str] = {}  # (dataset, view) -> squashed text of all its pages
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
            login(page, svc, reviewer)
            for name in names:
                ds_id = rest.must_dataset(name)["id"]
                for view in ("annotation", "bulk"):
                    text = ""
                    for n in range(1, len(PAYLOADS) + 1):
                        page.goto(dataset_url(svc, ds_id, n))
                        set_mode(page, view == "bulk", tmp_path / f"{name}-{view}-{n}.png")
                        page.wait_for_timeout(WAIT_MS)
                        xss.append((f"{name}/{view}/{n}", page.evaluate("typeof window.__xss")))
                        text += " " + squash(page.inner_text("body"))
                    seen[(name, view)] = text
        finally:
            browser.close()

    assert dialogs == [], f"{len(dialogs)} dialog(s) fired: {dialogs}"
    ran = [(p, t) for p, t in xss if t != "undefined"]
    assert ran == [], f"window.__xss was set on {len(ran)} page(s): {ran}"
    assert len(xss) == 2 * 2 * len(PAYLOADS), f"{len(xss)} pages opened"
    for (name, view), text in seen.items():
        missing = [p for p in PAYLOADS if squash(p) not in text]
        assert missing == [], f"{name} ({view} view): payload not visible as literal: {missing}"


@pytest.mark.review_browser
def test_P1_S13_T05_bulk_submit_of_25_prefilled_records_gives_25_responses(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    count = 25
    ad = adapter(svc)
    records = review_records(count, ["bulk value"], suggest=True)
    name = ad.push_review(new_type(), records, agent="spike-model")
    ds_id = rest.must_dataset(name)["id"]
    reviewer = rest.new_user()

    from playwright.sync_api import sync_playwright

    shot = tmp_path / "bulk-submit.png"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            login(page, svc, reviewer)
            page.goto(dataset_url(svc, ds_id, 1))
            set_mode(page, True, shot)
            # the bulk view shows 10 records per page ("1 - 10 of 25"); its page-size menu has 25
            page.locator('[data-title="Page size"]').click()
            page.locator(".page-size__options").get_by_text("25", exact=True).click()
            page.get_by_text(re.compile(rf"of {count}\b")).first.wait_for(timeout=LOAD_MS)
            page.wait_for_timeout(WAIT_MS)
            page.locator('[data-title="Select all"] .checkbox__container').click()
            # the bulk view does not show the suggestions: the required questions are answered once
            # for all selected records, with the labels the 25 records carry as suggestions
            for label in records[0]["suggestions"].values():
                page.get_by_text(label, exact=True).first.click()
            submit = page.get_by_role("button", name=re.compile("submit", re.I))
            submit.click(timeout=LOAD_MS)  # waits until the button is enabled
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                done = [r for r in rest.records(ds_id, "responses") if r.get("responses")]
                if len(done) >= count:
                    break
                page.wait_for_timeout(1000)
            page.screenshot(path=str(shot))
        finally:
            browser.close()

    stored = rest.records(ds_id, "responses")
    assert len(stored) == count, f"{len(stored)} records, {count} pushed"
    with_one = [r for r in stored if len(r.get("responses", [])) == 1]
    assert len(with_one) == count, (
        f"{len(with_one)} of {count} records have exactly one response after one bulk action "
        f"({math.floor(100 * len(with_one) / count)} %); screenshot {shot} (stop and ask the "
        "owner if the UI has no bulk submit for this many records, D29)"
    )
    for rec in with_one:
        resp = rec["responses"][0]
        assert str(resp["user_id"]) == reviewer["id"], f"response user {resp['user_id']}"
        assert resp["status"] == "submitted", f"response status {resp['status']}"
    pulled = ad.pull(name)
    assert len(pulled) == count, f"pull gave {len(pulled)} responses, {count} were submitted"
    assert {p["username"] for p in pulled} == {reviewer["username"]}, "pull: reviewer's name"
    assert {str(p["user_id"]) for p in pulled} == {reviewer["id"]}, "pull: reviewer's user ID"
