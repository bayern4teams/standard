# P3-S01 tests: failure before the implementation

Run on the server clone at the WIP commit of this step (T03 strengthened to plant early failures and a later changed source) (`srv-test.sh ... --runxfail tests/contract/p3_s01`, the step is in
`tests/pending.txt`): `6 failed`. The tests need only the empty `refdb` and `work_db`; the fixtures and the ESCO
registration build without error. The migration `work.release_check` does not exist and `std release daily` is a
planned command, so every test stops at its first use of the missing behaviour. No test is blocked-owner (no model
is needed); nothing is skipped.

| Test | Failure reason |
|---|---|
| `test_P3_S01_T01_due_sources_are_those_whose_cadence_has_passed` | `psycopg.errors.UndefinedTable: relation "work.release_check" does not exist` (seeding the history) |
| `test_P3_S01_T02_manual_source_with_new_version_raises_event_and_stdout_line` | same (seeding the check history before the run) |
| `test_P3_S01_T03_one_failing_source_does_not_stop_the_others` | same |
| `test_P3_S01_X01_release_check_table_and_phase3_action_types` | `AssertionError: work.release_check has columns [], plan: ['changed', 'checked_at', 'event_id', 'remote_version', 'source']` |
| `test_P3_S01_X02_a_source_never_checked_is_due` | `UndefinedTable: relation "work.release_check" does not exist` |
| `test_P3_S01_X03_unchanged_source_records_a_row_and_nothing_else` | same as T02 |

Not shown by this run: the behaviour of `std release daily` itself (`--dry-run`, the stdout line, the exit code), because
the missing table stops each test first. Today the command prints "not implemented" and exits 2.

## Fix round 1 (F1, F2, F3 of REDTEAM.md)

Run on the server clone at the WIP commit (`srv-test.sh ... --runxfail tests/contract/p3_s01/test_p3_s01_fix1.py`): `6 failed`
(X05 has four parameters). Each test runs the real `std release daily` against a local `http.server` through the existing seam
`STD_TEST_SOURCE_URL_ISCO08`; X04 and X06 load into their own migrated stdref database. Question for the lead: the seam today
reaches the probe only. After the F1 fix the download must also use the seam URL (the registry URL is the publisher's), or X04 and
X06 reach the real network.

| Test | Failure reason |
|---|---|
| `test_P3_S01_X04_changed_automatic_source_is_fetched_and_loaded` (F1) | `AssertionError: std release daily exited 1: checked 0 of 1 due source(s); 1 failed ... FAILED: isco08: RuntimeError: Cannot open a client instance more than once.` |
| `test_P3_S01_X05_probe_http_error_is_a_failure_not_an_unchanged_check[404]` (F2) | `AssertionError: first run: HEAD answered 404 and std release daily exited 0: checked 1 of 1 due source(s)` |
| `..._X05_...[429]` | same, HEAD answered 429 (Retry-After 3600), exit 0 |
| `..._X05_...[500]` | same, HEAD answered 500, exit 0 |
| `..._X05_...[503]` | same, HEAD answered 503, exit 0 |
| `test_P3_S01_X06_failed_load_is_retried_on_the_next_run` (F3) | `AssertionError: run 1 left no fetched release in .../releases/isco08/08-2021: the fetch did not happen` (run 1 dies at F1 before the fetch; the F3 assertions after it need the F1 fix to be reached) |

## Fix round 2 (F7, F8 of REDTEAM.md)

Run on the server clone at the WIP commit `e072e768d` (`srv-test.sh ... tests/contract/p3_s01/test_p3_s01_fix2.py`): `3 failed`.
X07 serves a generated GLEIF golden copy (lei2 and rr zips, P0-S09 format) behind the API seam `STD_TEST_SOURCE_URL_GLEIF`. X08 and X09
use psl behind `STD_TEST_SOURCE_URL_PSL`, set up with `std refdata fetch/load` at the old versions 2026-11-10 and 2026-11-12, then two
due `std release daily` runs. Not run with `--now`: the version of a download is the real date, and `--now` ahead would make the other
sources due (real network); the check rows of psl are reset to 400 days ago before each run instead.

| Test | Failure reason |
|---|---|
| `test_P3_S01_X07_changed_gleif_is_fetched_and_loaded_by_the_job` (F7) | `AssertionError: std release daily exited 1: ... FAILED: gleif: RefdataError: gleif takes its version from the API. Fix: omit --version` |
| `test_P3_S01_X08_validated_release_is_not_downloaded_again_on_every_run` (F8) | `AssertionError: GET requests after the setup and after run 1 and 2: 2, [3, 3]: a release that is fetched and validated is downloaded again by the daily job` |
| `test_P3_S01_X09_fetched_never_loaded_release_is_loaded_not_downloaded_again` (F8) | `AssertionError: GET requests after run 1 and 2: [2, 2], expected the one of the setup only: the job downloads a fetched release again instead of loading it` |
| `test_P3_S01_X10_validated_release_is_not_restaged_or_re_evented` (F11) | `AssertionError: release.* events: 5 after the setup, 9 after two due runs: the job staged and validated the waiting release again` (the check row also fails: `changed` is true) |
