"""Round 2 follow-up of RT13 01d: the literal-visibility check of probe 01 compared with the
unescaped payload, so it proves nothing. This probe prints what the page really shows for a few
payloads (text around 'xss', count of injected elements and handler attributes). Copied by hand to
tests/contract/p1_s13/test_zz_rt3_s13.py on the server, run, removed again."""

from __future__ import annotations

import html
from pathlib import Path

import pytest
from p1_s13_world import Rest, adapter, new_type, squash
from test_p1_s13_browser import dataset_url, login, set_mode

PAY = [
    '<img src=x onerror="window.__xss=1">',
    "<svg/onload=window.__xss=11>",
    "<scr<script>ipt>window.__xss=27</scr</script>ipt>",
    "[a](<javascript:window.__xss=30>)",
    "<script>window.__xss=1</script>",
]


@pytest.mark.review_browser
def test_rt13c_render(request: pytest.FixtureRequest, tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    et = new_type()
    for i, p in enumerate(PAY, 1):
        ad.push_audit(et, [{"value_id": i, "batch": 1, "value": p, "context": p, "approved_entity": p}])
        ad.push_review(et, [{"value_id": i, "batch": 1, "value": p, "context": p,
                             "candidates": [p], "ai_opinions": p}])
    reviewer = rest.new_user()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_context().new_page()
        page.on("dialog", lambda d: (print("RT13c DIALOG", d.message), d.dismiss()))
        login(page, svc, reviewer)
        for name in (f"std_audit_{et}", f"std_review_{et}"):
            ds_id = rest.must_dataset(name)["id"]
            recs = rest.records(ds_id)
            print("RT13c", name, "stored:", [r["fields"].get("value") for r in recs][:5])
            for i in range(1, len(PAY) + 1):
                page.goto(dataset_url(svc, ds_id, i))
                set_mode(page, False, tmp_path / f"s{i}.png")
                page.wait_for_timeout(3500)
                text = squash(page.inner_text("body"))
                k = text.find("xss")
                inj = page.evaluate(
                    "[document.querySelectorAll('img[src=x]').length,"
                    " document.querySelectorAll('[onerror],[onload],[onmouseover]').length,"
                    " document.querySelectorAll('svg[onload]').length,"
                    " typeof window.__xss]")
                print("RT13c", name, i, "text-around:", repr(text[max(0, k - 40): k + 40]) if k >= 0 else "NO 'xss' IN PAGE TEXT",
                      "injected:", inj, "len", len(text))
        browser.close()
