# P1-S11: tests fail first (L3)

Run: server clone B at `5fa424a`, `uv run pytest -q -p no:randomly --runxfail tests/contract/p1_s11`,
log `b-s11-test-2.log` (earlier run `b-s11-test-1.log` at `cbaec73`, same result):
**`9 failed in 35.97s`**. Containers, world builder and `std writeback apply` all work (no import,
fixture or setup error): the apply runs today in the add-column way and leaves every source value
as loaded, so each test fails at its value assertion, the missing behaviour (in-place replace).
No test is marked xfail; the run uses `--runxfail` only because `P1-S11` is in `tests/pending.txt`.

Helper check: probe `tests/contract/p1_s11/probe_s11_1.py` (server only, not committed; log
`b-s11-probe-3.log`, `1 passed`) simulates the in-place step by hand (new values, history rows,
audit event) and passes the tests' own value, history and skipped-count helpers. So the failures
above are not helper defects.

| Test | Failure |
|---|---|
| `test_P1_S11_T01_exact_values_change_to_the_chosen_name_and_all_get_ids` | `AssertionError: 900 of 1506 rows are wrong, first: id 1: got ('  cvbly 0019 ', 124, 'resolved'), want ('std xhhqg 0019', 124, 'resolved') (loaded '  cvbly 0019 ')` |
| `test_P1_S11_T02_organizations_get_the_legal_name_exactly_as_registered` | `AssertionError: 11 of 16 rows are wrong, first: id 1: got ('ysksghip 0008', ...), want ('Institute of qrprbhm 0002', ...)` |
| `test_P1_S11_T03_no_history_row_means_no_change_and_history_comes_first` | `AssertionError: 0 / assert 0 == 960 where 0 = len(set())`: no `in_place` history rows exist |
| `test_P1_S11_T04_zero_or_two_candidates_at_the_deciding_rule_keep_the_value[skill]` | `AssertionError: 16 of 32 rows are wrong, first: id 1: got ('mzvtble 0012', ...), want ('wrldlhikoy 0402 std', ...)` (rows with exactly one candidate are not replaced) |
| `...T04...[organization]` | same, `16 of 32 rows are wrong` |
| `...T04...[technology]` | same, `16 of 32 rows are wrong` |
| `test_P1_S11_T05_a_table_without_a_row_key_is_refused_and_the_column_is_unchanged` | `AssertionError: std writeback apply exited 0 for in-place without a key: ... 72 rows updated in this run` (`assert 0 != 0`) |
| `test_P1_S11_a_second_apply_changes_nothing_and_adds_no_history` (extra) | `AssertionError: 144 of 144 rows are wrong, first: id 1: got ('qdmijcq 0007', ...), want ('std ihcaejl 0007', ...)` (fails at the first apply) |
| `test_P1_S11_in_place_runs_in_mode_d_with_the_grants_of_the_plan` (extra) | `AssertionError: 60 of 60 rows are wrong, first: id 1: got ('zyimoxvb 0005', ...), want ('std fgtezwo 0005', ...)` |
