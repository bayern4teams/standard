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

## Fix round 1 (REDTEAM F1)

Run on the server clone (`srv-test.sh ... --runxfail tests/contract/p2_s09/test_p2_s09_fix1.py`): `3 failed`.
Each test refuses a list of configs; it stops at the first one the harness accepts. Every refusal must be
non-zero, one `error:` line with `Fix:` that names `k_values` or `pool`, no traceback, no report folder and no
`benchmark.run` event. Controls (a valid config still runs; an empty or `null` `k_values` is refused, as today) sit
after the failing cases.

| Test | Failure reason |
|---|---|
| `test_P2_S09_X04_a_k_of_zero_or_less_is_refused_at_config_load` | `AssertionError: k_values [0], pool 50: the config was accepted (exit 0)` |
| `test_P2_S09_X05_a_k_that_is_not_an_integer_is_refused_at_config_load` | `AssertionError: k_values [1.9], pool 50: the config was accepted (exit 0)` (`int()` truncates it to 1) |
| `test_P2_S09_X06_a_pool_below_one_or_not_an_integer_is_refused_at_config_load` | `AssertionError: k_values [1, 5], pool 0: the config was accepted (exit 0)` |

Questions for the lead (not decided here):

- The plan (30-phase-2.md P2-S09) states no range for `k_values` or `pool`; k >= 1 and pool >= 1 are derived, not quoted.
- `pool >= k` is not in the plan: not tested.
- Exit code: the tests assert non-zero only. Today every `BenchError` exits 1 (`cli.py`, `std bench run`); exit 2 there means usage (missing `--config`, not implemented). Exit 2 for a refused config was asked for but has no support in the plan.
- Approve side: P2-S10 does not say that `std policy approve` refuses k <= 0 or k NULL (`policy.py::_report` accepts `k is None`). Owner decision; no test.
- "A run that ends with no usable k per type": with a valid config it happens when no label maps (k NULL). The plan does not say whether the run is refused or the recommendation is marked unapprovable; no test.
