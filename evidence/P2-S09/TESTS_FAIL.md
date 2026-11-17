# P2-S09 tests: failure before the implementation

Run on the server clone at commit f73c03c (`srv-test.sh ... --runxfail tests/contract/p2_s09`, the step is in
`tests/pending.txt`): `10 failed`. The tests need only the empty `refdb` and `work_db`; the planted world
(authority, release, entities, concepts, labels) builds without a fixture error. Today `std bench run` is a
planned command (prints "not implemented in this version", exit 2) and `standard.bench` does not exist.
T05 is skipped (owner scope, embedder and reranker not available); no test is blocked-owner.

| Test | Failure reason |
|---|---|
| `test_P2_S09_T01_recall_at_k_and_the_cap_when_no_k_reaches_99_percent` | `ModuleNotFoundError: No module named 'standard.bench'` |
| `test_P2_S09_T01_smallest_k_with_recall_at_least_99_percent_includes_the_boundary` | same |
| `test_P2_S09_T01_ece_error_correlation_kappa_and_flips` | same |
| `test_P2_S09_T02_a_label_version_mismatch_stops_with_the_message` | `AssertionError: 'ground truth was labelled against 1.0; active is 2.0' is missing:` `std bench run: not implemented in this version` (the exit code 2 passes the non-zero check) |
| `test_P2_S09_T03_the_suggestions_of_blind_items_are_in_no_output_and_no_log` | `AssertionError: std bench run exited 2:` `not implemented in this version` |
| `test_P2_S09_T04_a_second_final_with_the_same_config_is_refused` | same (the first `--final` run) |
| `test_P2_S09_T06_run_json_has_the_git_commit_and_prompts_with_their_hashes` | same |
| `test_P2_S09_X01_tier_0_precision_and_coverage_match_the_planted_labels` | same |
| `test_P2_S09_X02_a_run_uses_the_split_of_its_config_and_final_uses_the_test_split` | same |
| `test_P2_S09_X03_the_report_is_the_folder_that_std_policy_approve_reads` | same |
