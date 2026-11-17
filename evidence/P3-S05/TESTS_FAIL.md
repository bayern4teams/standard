# P3-S05 tests: failure before the implementation

Run on the server clone at the WIP commit e3f2c7d (`srv-test.sh p3s05b --runxfail -q -p no:randomly tests/contract/p3_s05`, the step is
in `tests/pending.txt`): `12 failed in 57 s`. In every test the generated world builds without error first: the CIP release loads
(`active`), the seed makes one entity per concept, the values, bindings and mappings are planted, and the preconditions of the tests
(entities `active`, no redirect, A's external-map rows and public names exist, the planted mappings are current) hold. X07 also starts
the Argilla stack, pushes the two merge suggestions, submits the responses and pulls them. Each test then stops at its first use of the
missing behaviour: `std entity merge` is a stub. No test needs a model, so none is blocked-owner; nothing is skipped.

| Test | Failure reason |
|---|---|
| `test_P3_S05_T01_merge_makes_a_redirect_marks_merged_and_resolves_in_views_and_tier_0` | `AssertionError: std entity merge --from 4 --into 8 exited 2: std entity merge: not implemented in this version` |
| `test_P3_S05_T02_cycle_merge_into_a_merged_entity_and_across_types_are_refused` | same (the control merge A into B, before any refusal) |
| `test_P3_S05_T03_mappings_move_to_b_with_the_merge_event_and_the_old_rows_are_closed` | same |
| `test_P3_S05_T04_a_chain_x_to_a_then_a_to_b_resolves_x_to_b` | same, `--from 5 --into 4` (X into A) |
| `test_P3_S05_X01_the_command_is_owner_only_and_merges_only_after_the_typed_confirmation` | `AssertionError: without a terminal the exit is 2` (expected 3, 02 §4) |
| `test_P3_S05_X02_one_entity_merge_event_by_the_owner_applied_through_the_outbox` | same as T01 |
| `test_P3_S05_X03_the_external_map_rows_of_a_are_closed_and_reopened_on_b_via_merge` | same |
| `test_P3_S05_X04_the_names_of_a_stay_on_a_and_the_public_view_shows_them_under_b` | same |
| `test_P3_S05_X05_..._cannot_merge_again[deprecated]`, `[split]` | same (the control merge, before the refusals) |
| `test_P3_S05_X06_b_must_not_redirect_anywhere_and_the_cycle_check` | same (the control merge) |
| `test_P3_S05_X07_an_accepted_merge_suggestion_merges_by_the_reviewer_a_rejected_one_does_not` | `AssertionError: 0 entity.merge events, expected 1 (the accepted one)`, after push, submit, pull and `std events apply` all exited 0 and the suggestions were `accepted` and `rejected` |

Not shown by this run: everything after the first merge (the redirect, the views, tier 0, the mappings and their event, the point-in-time
reading, the external map, the names, the refusals themselves), because the stub stops each test first. The refusal tests start with a
successful merge as a control so that the stub cannot satisfy them; the checks that a refused merge changes nothing are therefore not
shown to fail yet. Owner items (no test, the plan is silent) and one conflict with P2-S07 X03: evidence/P3-S05/progress.md.
