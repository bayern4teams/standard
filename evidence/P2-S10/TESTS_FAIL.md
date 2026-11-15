# P2-S10 tests: failure before the implementation

Run on the server clone at commit 8c52417 (`srv-test.sh p2s10-test-1 ... --runxfail tests/contract/p2_s10`,
the step is in `tests/pending.txt`): `10 failed`. The tests only need the empty `refdb` and `work_db`
(no `refdb_loaded`). The four models register in setup, so the failures come from the step, not the fixtures.
Today `std policy approve` is a planned command: it prints "not implemented in this version" and exits 2.

| Test | Failure reason |
|---|---|
| `test_P2_S10_T01_without_a_tty_exit_3` | `AssertionError: exit 2, expected 3:` `std policy approve: not implemented in this version` |
| `test_P2_S10_T01_wrong_confirmation_changes_nothing[other_verb]` | `AssertionError: the command never printed a type exactly: ... prompt:` `std policy approve: not implemented in this version` |
| `test_P2_S10_T01_wrong_confirmation_changes_nothing[last_digit_changed]` | same as above |
| `test_P2_S10_T01_wrong_confirmation_changes_nothing[trailing_space]` | same as above |
| `test_P2_S10_T01_wrong_confirmation_changes_nothing[empty]` | same as above |
| `test_P2_S10_T01_right_text_writes_the_recommended_version_and_both_events` | `AssertionError: std policy approve exited 2:` `not implemented in this version` |
| `test_P2_S10_T01_error_target_option_changes_only_the_error_target` | `AssertionError: std policy approve --error-target 0.02 exited 2:` `not implemented in this version` |
| `test_P2_S10_T02_changed_report_file_is_refused[metrics.json]` | the tampered run passes by exit 2 (code != 0, nothing changed); the test then restores the file and fails: `AssertionError: the intact report was refused (exit 2): not implemented in this version` |
| `test_P2_S10_T02_changed_report_file_is_refused[recommendation.json]` | same as above |
| `test_P2_S10_T03_only_policy_and_pause_insert_a_policy_version` | `AssertionError: INSERT INTO work.match_policy_version is in ['audit/pause.py'], expected exactly ['audit/pause.py', 'match/policy.py']` |

T03 measured state: in `*.py` under `src/standard` the INSERT is only in `audit/pause.py`; `match/policy.py`
does not exist. The SQL seed in `migrations/stdwork/0004_bindings_values.sql` also contains the INSERT
(version 1 of every type); the guard looks at Python files only (question to the lead).
