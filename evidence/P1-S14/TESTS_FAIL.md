# P1-S14 tests fail first (L3)

Run: server clone A at `fa41e9c9`, `uv run --extra review pytest -q -p no:randomly --runxfail
tests/contract/p1_s14`, log `~/std-run/a-s14-test-2.log` (on the test server): `17 failed in 61.08s`.
Every failure is the missing behaviour: the `standard.audit` package, the `std audit` commands
(exit 2 "not implemented in this version"), the table `work.audit_item` and the `.gitignore` rule.
No failure is an import typo or a fixture error: the Docker stack, the worlds, the planted data
and the Argilla stack all start (the setup code of T03, X03, X04, X06 runs up to the draw).

| Test | Failure (exception, message) | Missing behaviour |
|---|---|---|
| T01 `..._clopper_pearson_bounds_match_scipy_and_the_300_item_rule` | `ModuleNotFoundError: No module named 'standard.audit'` | `audit/stats.py` |
| T02 `..._status_certified_paused_or_not_yet_certified[5-100-paused]` | `ModuleNotFoundError: No module named 'standard.audit'` | `audit/stats.py::status` |
| T02 `[0-50-not_yet_certified]` | `ModuleNotFoundError: No module named 'standard.audit'` | same |
| T02 `[0-300-certified]` | `ModuleNotFoundError: No module named 'standard.audit'` | same |
| T03 `..._draw_takes_5_percent_once_and_records_the_seed` | `AssertionError: std audit draw --type skill exited 2: std audit draw: not implemented in this version` | `std audit draw` |
| T04 `..._five_wrong_in_100_pause_tier0_until_the_owner_resumes` | `AssertionError: std audit draw --type skill exited 2: ... not implemented in this version` | draw, pull, pause, resume |
| T05 `..._unsure_verdicts_are_not_counted_and_are_listed_separately` | `AssertionError: std audit draw --type skill exited 2: ... not implemented in this version` | draw, pull, report |
| X01 `..._status_follows_the_two_bounds_at_the_edges` | `ModuleNotFoundError: No module named 'standard.audit'` | `audit/stats.py::status` |
| X02 `..._bounds_at_the_ends_and_the_closed_form_at_zero_errors` | `ModuleNotFoundError: No module named 'standard.audit'` | `audit/stats.py` |
| X03 `..._sample_size_is_the_rounded_up_rate_and_the_selection_is_random` | `AssertionError: std audit draw --type skill exited 2: ... not implemented in this version` | `std audit draw` |
| X04 `..._population_is_the_current_tier0_approvals_only` | `AssertionError: std audit draw --type skill exited 2: ... not implemented in this version` (the planted `review` approval is in place) | `std audit draw` |
| X05 `..._report_prints_n_x_bounds_and_status_per_type[95-5-paused]` | `psycopg.errors.UndefinedTable: relation "work.audit_item" does not exist` | migration of `work.audit_item` |
| X05 `[50-0-not_yet_certified]` | `psycopg.errors.UndefinedTable: relation "work.audit_item" does not exist` | same |
| X05 `[300-0-certified]` | `psycopg.errors.UndefinedTable: relation "work.audit_item" does not exist` | same |
| X06 `..._pull_twice_writes_each_result_and_the_pause_once` | `AssertionError: std audit draw --type skill exited 2: ... not implemented in this version` | draw, pull, pause |
| X07 `..._resume_needs_a_terminal_and_the_exact_text` | `AssertionError: exit 2: std audit resume: not implemented in this version` (`assert 2 == 3`) | `std audit resume` |
| X08 `..._audit_reports_are_git_ignored` | `AssertionError: audit-reports/ is not in .gitignore (git check-ignore exit 1)` | `.gitignore` rule |

Not proven yet (T04, T05, X06 stop at the first `draw`): the parts after it (the REST answers of the
reviewer, the pull, the pause, the report, the resume under a pseudo-TTY and the report text
format). They use the P1-S04 pseudo-TTY helper and the P1-S13 REST helper, which are proven by
their own steps, but the P1-S14 combination first runs against the implementer's code.

## Red-team regression tests (round 1) fail first (L3)

Run: server clone A at `f4e4a8b2` (before the fix), `uv run --extra review pytest -q -p no:randomly
--runxfail tests/regression/p1_s13 tests/regression/p1_s14`, log `~/std-run/rt-fix-fail.log`:
`6 failed in 111.83s` (5 of them in `tests/regression/p1_s14`, 1 in `p1_s13`). Each failure is the
finding's behaviour. After this run only the check for "500" in the output was tightened to the
whole word (`\b500\b`: a seed can contain the digits).

| Test | Failure | Finding |
|---|---|---|
| `test_rt1_rt3_concurrent_runs.py::test_RT1_two_pulls_at_once_write_one_result_per_item` | `600 audit.result events for 300 items` | S14-RT1 |
| `..::test_RT3_two_draws_at_once_stay_within_the_audit_rate` | `5 items` (3 allowed) | S14-RT3 |
| `..::test_RT2_two_first_draws_create_the_dataset_once` | exit 1, Argilla HTTP 500 (`dataset_status_enum` insert) | S13-RT2 (timing dependent, failed in this run) |
| `test_rt2_redrawn_value.py::test_RT2_a_redrawn_value_does_not_take_the_old_answer` | `assert ('correct' is None)`: the new item got the old verdict | S14-RT2 |
| `test_rt4_foreign_records.py::test_RT4_pull_skips_and_counts_foreign_records` | exit 1, `TypeError: 'NoneType' object is not subscriptable` | S14-RT4 |
| `tests/regression/p1_s13/test_rt1_record_without_metadata.py::test_RT1_pull_survives_a_record_without_metadata` | `TypeError: 'NoneType' object is not subscriptable` | S13-RT1 |

## Red-team regression test (round 2) fails first (L3)

Run: server clone A at `8edbce12` (tests only, code unchanged), `uv run --extra review pytest -q
-p no:randomly --runxfail tests/regression/p1_s14/test_rt5_missing_dataset.py`, log
`~/std-run/a-lowfix-fail.log`: failed for the missing behaviour.

| Test | Failure | Finding |
|---|---|---|
| `test_rt5_missing_dataset.py::test_RT5_a_type_without_a_dataset_is_reported_and_the_others_are_pulled` | `assert 0 == (10 - 1)`: no verdict of the healthy type was written | S14-RT5 |
