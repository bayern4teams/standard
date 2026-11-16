"""P2-S07 contract test T03 (30-phase-2.md P2-S07), marker `review_browser`: 25 records submitted in
one bulk action in the Argilla web UI give 25 `review.approve` events with the reviewer's name
(D29: each record is its own response and its own event).

The method is the bulk-submit spike of P1-S13 T05 (Playwright, headless Chromium; its login,
mode and URL helpers are imported). The records are pushed by `std review push` first, so the
missing command fails the test before any browser starts. The bulk view shows no suggestions, so
the three required questions are answered once for all selected records.

Chromium needs system libraries that the test server does not have (P1-S13 T02 and T05 are in the
same state): there this test can show the missing command, and passes only where Chromium starts.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest
from p2_s07_world import (
    argilla_stack,
    by_value,
    plant_candidates,
    plant_entity,
    pull_and_apply,
    push,
    review_world,
    server_records,
    value_ids,
)
from support.containers import PgServer, WorkDb
from test_p1_s13_browser import LOAD_MS, WAIT_MS, dataset_url, login, set_mode

COUNT = 25
ANSWERS = ("c1", "exact", "binding")  # choice, match_type, alias_scope: each label shown once


@pytest.mark.review_browser
def test_P2_S07_T03_bulk_submit_of_25_records_gives_25_review_approve_events(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    etype = "technology"
    ds = f"std_review_{etype}"
    svc, rest = argilla_stack(request)
    with review_world(refdb, src_pg, work_db, tmp_path, svc, entity_type=etype, count=COUNT) as w:
        w.run_ok("--phase", "tier0")
        vids = value_ids(w)
        target = plant_entity(w, etype, f"{w.prefix} bulk target")
        for vid in vids:
            plant_candidates(w, vid, [target])
        push(w, etype)
        ds_id = rest.must_dataset(ds)["id"]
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
                # the bulk view shows 10 records per page; its page-size menu has 25
                page.locator('[data-title="Page size"]').click()
                page.locator(".page-size__options").get_by_text("25", exact=True).click()
                page.get_by_text(re.compile(rf"of {COUNT}\b")).first.wait_for(timeout=LOAD_MS)
                page.wait_for_timeout(WAIT_MS)
                page.locator('[data-title="Select all"] .checkbox__container').click()
                for label in ANSWERS:
                    page.get_by_text(label, exact=True).first.click()
                page.get_by_role("button", name=re.compile("submit", re.I)).click(timeout=LOAD_MS)
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    done = [r for r in rest.records(ds_id, "responses") if r.get("responses")]
                    if len(done) >= COUNT:
                        break
                    page.wait_for_timeout(1000)
                page.screenshot(path=str(shot))
            finally:
                browser.close()

        stored = by_value(server_records(rest, ds, "responses"))
        pull_and_apply(w, etype)
        events = w.rows("SELECT * FROM work.decision_event WHERE action = 'review.approve'")
        mappings = w.rows(
            "SELECT m.state, m.entity_id FROM work.value_mapping m WHERE m.valid_to IS NULL "
            "AND m.value_id = ANY(%s)",
            [vids],
        )
    answered = [v for v, r in stored.items() if len(r.get("responses", [])) == 1]
    assert len(answered) == COUNT, (
        f"{len(answered)} of {COUNT} records have one response after one bulk action "
        f"(screenshot {shot}; stop and ask the owner if the UI has no bulk submit, D29)"
    )
    assert len(events) == COUNT, f"{len(events)} review.approve events, expected {COUNT}"
    assert sorted(int(e["subject_id"]) for e in events) == sorted(vids), "one event per value"
    assert {(e["actor"], e["actor_type"]) for e in events} == {(reviewer["username"], "human")}, (
        f"actors {sorted({e['actor'] for e in events})}, expected the reviewer "
        f"{reviewer['username']!r}"
    )
    assert [(m["state"], m["entity_id"]) for m in mappings] == [("resolved", target)] * COUNT, (
        f"mappings {mappings[:3]}"
    )
