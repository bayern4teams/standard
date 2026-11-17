# P3-S04 tests: failure before the implementation

Run on the server clone at the WIP commit 351b010 (`srv-test.sh p3s04b --runxfail -q -p no:randomly tests/contract/p3_s04`, the step is
in `tests/pending.txt`): `10 failed in 59 s`. In every test the generated world builds without error first: the releases load (v1
`active`, v2 `validated`), the seed makes one entity per concept, `std release diff` and `std release impact` run, and the values,
bindings and mappings are planted (the world of P3-S03; the three Argilla tests also start the stack and clear the dataset). Each test
then stops at its first use of the missing behaviour: `std release apply` is a stub. No test needs a model, so none is blocked-owner;
nothing is skipped.

| Test | Failure reason |
|---|---|
| `test_P3_S04_T01_mappings_are_unchanged_by_apply_and_every_decided_mapping_has_a_review_event` | `AssertionError: std release apply --source cip2020 --version 2020-s03b exited 2: std release apply: not implemented in this version` |
| `test_P3_S04_T02_deciding_changes_exactly_the_affected_mappings_each_with_its_own_event` | same |
| `test_P3_S04_T03_a_new_cip_code_is_resolvable_by_tier_0_in_the_next_run` | same (the `std run` before the apply already ran and left the code not resolved) |
| `test_P3_S04_T04_prune_lists_sizes_deletes_after_confirmation_keeps_active_and_previous` | same, at the first apply of the three-release world (`--version 2020-s04b`) |
| `test_P3_S04_X01_safe_changes_new_entities_new_names_and_status_changes_apply_automatically` | same |
| `test_P3_S04_X02_the_release_becomes_active_through_a_release_activate_event` | same |
| `test_P3_S04_X02b_a_changed_parent_applies_automatically` | same, `--source isic4 --version 4-s02b` |
| `test_P3_S04_X03_touching_changes_wait_in_a_dataset_and_the_old_names_stay_valid` | same |
| `test_P3_S04_X04_keep_keeps_the_mapping_and_the_old_name_as_a_scoped_alias` | same |
| `test_P3_S04_X05_accept_change_applies_the_new_names` | same |

Not shown by this run: everything after the apply command (the safe changes, the dataset, the decisions and their events, the prune
steps), because the stub stops each test first. T04 stops inside its world (the first of two applies), so the prune checks themselves
are not shown to fail yet. Owner items (no test, the plan is silent): evidence/P3-S04/progress.md.
