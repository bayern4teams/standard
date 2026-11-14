# P1-S13: tests fail first (L3)

Run: server clone A at `dc88bcf`, `uv run pytest -q -p no:randomly --runxfail tests/contract/p1_s13`,
log `a-s13-test-2.log` (also `a-s13-test-1.log` at `4373fca`): **`10 failed in 24.19s`**. The
Argilla stack of `docker/argilla/compose.yml` starts for every test that needs it (fixture `argilla`
works: no fixture or setup error). Every test fails for the missing behaviour: the step's
module `review/argilla_adapter.py` does not exist.

| Test | Failure |
|---|---|
| `test_P1_S13_T01_audit_push_pull_escaped_fields_and_reviewer_response` | `ModuleNotFoundError: No module named 'standard.review'` |
| `test_P1_S13_T02_xss_payloads_never_run_and_show_as_literal_text` | same (the adapter push comes before the browser starts) |
| `test_P1_S13_T03_argilla_port_is_loopback_only_on_the_running_stack` | same |
| `test_P1_S13_T04_argilla_is_imported_only_in_the_adapter` | `AssertionError: modules that import argilla: []; the adapter src/standard/review/argilla_adapter.py must import it ...` |
| `test_P1_S13_T05_bulk_submit_of_25_prefilled_records_gives_25_responses` | `ModuleNotFoundError: No module named 'standard.review'` |
| `test_P1_S13_X01_audit_dataset_layout` | same |
| `test_P1_S13_X02_review_dataset_layout_and_numbered_candidates` | same |
| `test_P1_S13_X03_suggestions_carry_the_agent` | same |
| `test_P1_S13_X04_long_values_are_cut_at_2000_characters_and_the_length_is_noted` | same |
| `test_P1_S13_X05_pull_returns_only_submitted_responses_with_their_own_user` | same |

## Proof that the test bodies are not the cause (probe)

A throwaway REST-only stand-in for the adapter (outside the repository, loaded by a pytest plugin
into `sys.modules`; `~/std-run/probe-s13/probe_s13.py` on the server) made T01, T03, X01-X05 pass
against the real Argilla 2.8.0 stack (`a-s13-probe-8.log`: T01 and X05, `2 passed`; earlier runs
`a-s13-probe-3.log`: X01-X04 and T03, `5 passed`). The probe found three wrong REST calls in the
tests' own helpers (dataset list, workspace membership), now fixed. T04 fails until the adapter
imports `argilla`.

**Not proven: T02 and T05.** They fail at the missing adapter before a browser starts. Playwright
Chromium is not installed on the test server, so the UI locators (login, `Bulk` toggle, select-all,
`Submit`, the page URL) have never run against Argilla's web UI (progress.md, open question 2).

## 2026-11-14: T02 and T05 run against the real UI (locator fix, lead decision)

Before: with Chromium working, the locked locators did not fit Argilla 2.8.0 and both browser tests
failed on a test defect, not on missing behaviour: `no 'Bulk' toggle in the annotation view of
http://127.0.0.1:<port>/dataset/<id>/annotation-mode?... (screenshot ...)` (the toggle is an
icon-only button, `get_by_text("Bulk", exact=True)` finds 0; probe logs `~/std-run/probe-s13-{1,2,3}.log`
on the server). Only locators and navigation were changed; every assertion and expected value of
the plan is untouched. What the real UI needed:

- Toggle: `get_by_label("Switch to Bulk Mode")` / `"Switch to Focus Mode"`; the UI keeps the mode.
- URL parameters are `page` and `status` (the UI rewrites `_page`, `_status` and ignores them, so
  every page showed the same record).
- The pages of one pushed batch come in an unstable order (same timestamp), so T02 pushes one
  record per call; each payload then sits on its own page.
- Bulk view shows 10 records per page; its page-size menu has 25, so T05 submits all 25 in ONE
  bulk action (select all, Submit once). No per-page fallback was needed.
- Product limit for D29: the bulk view does not show the suggestions (no prefilled answers); the
  required questions (`choice`, `match_type`, `alias_scope`) are empty and "Submit" stays disabled
  until a reviewer answers them once for all selected records. T05 answers them once with the
  labels the 25 records carry as suggestions (`c1`, `exact`, `binding`).

Result on the server (clone A, `s13-loc-4.log`): `10 passed, 155 warnings in 162.91s`.

Assertions still bite (L3), two temporary mutations of a server-side copy of the test file (deleted
again, never committed; log `~/std-run/s13-mut.log`):

| Mutation | Result |
|---|---|
| T05: page-size option `25` replaced by `10` (only 10 records selected and submitted) | `AssertionError: 10 of 25 records have exactly one response after one bulk action (40 %)` |
| T02: payload 7 pushed as `benign text` to the audit dataset, expectation unchanged | `AssertionError: std_audit_... (annotation view): payload not visible as literal: ['[![x](javascript:window.__xss=7)](javascript:window.__xss=8)']` |

## Red-team regression tests (round 2) fail first (L3)

Run: server clone A at `3d46f423` (tests only, adapter unchanged), `uv run --extra review pytest -q
-p no:randomly --runxfail tests/regression/p1_s13/test_rt3_rt4_rt5_adapter_limits.py`, log
`~/std-run/a-lowfix-fail2.log`: `6 failed in 24.98s`. (A first run, `a-lowfix-fail.log`, showed the
same failures for RT3 and RT5; the two RT4 cases failed on my fixture, a label question needs two
options, fixed in commit 3d46f423 before this run.)

| Test | Failure | Finding |
|---|---|---|
| `test_RT3_suggestion_values_are_escaped` | stored `{'note': '<img src=x onerror="window.__xss=1">', ...}` instead of the escaped text | S13-RT3 |
| `test_RT5_more_candidates_than_labels_are_refused` | `DID NOT RAISE ValueError` (25 candidates pushed) | S13-RT5 |
| `test_RT5_a_candidate_with_a_line_break_is_refused` | `DID NOT RAISE ValueError` | S13-RT5 |
| `test_RT5_a_cut_candidate_notes_the_full_length` | `candidates_full_length` missing, metadata `{'value_id': '1', 'batch': '1'}` | S13-RT5 |
| `test_RT4_..._refused_with_a_fix[other-fields]` | `KeyError: 'value'` | S13-RT4 |
| `test_RT4_..._refused_with_a_fix[markdown-on]` | `DID NOT RAISE ValueError` (Markdown dataset reused) | S13-RT4 |
