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
