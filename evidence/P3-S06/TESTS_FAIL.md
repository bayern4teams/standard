# P3-S06 tests: failure before the implementation

Run on the server clone at the WIP commit cb5bda88 (`srv-test.sh p3s06a --runxfail -q -p no:randomly tests/contract/p3_s06`, the step is
in `tests/pending.txt`): `6 failed in 39 s`. In every test the generated world builds without error first: the CIP release loads
(`active`), the seed makes one entity per concept, the values, bindings and mappings are planted, A gets four more names and two more
concepts (checked: A has the concepts 01.0102, 01.0198 and 01.0199), and the preconditions of the tests (A `active`, no `entity_split` row,
the planted mappings of A are current and `resolved`) hold. T02 also starts the Argilla stack and clears the dataset first.
Each test then stops at its first use of the missing behaviour: `std entity split` is a stub in `cli.py`. No test needs a model, so none
is blocked-owner; nothing is skipped.

| Test | Failure reason |
|---|---|
| `test_P3_S06_T01_split_makes_the_mappings_of_a_needs_review_with_the_new_entities_as_candidates` | `AssertionError: std entity split --entity 4 --into-new 2 exited 2: std entity split: not implemented in this version` |
| `test_P3_S06_T02_the_reviewer_assigns_each_value_and_each_has_its_own_review_approve_event` | same (after the Argilla setup, at the split) |
| `test_P3_S06_T03_the_public_views_show_a_as_split_with_no_redirect_and_resolve_a_to_a` | same |
| `test_P3_S06_X01_the_command_is_owner_only_and_splits_only_after_the_typed_confirmation` | `AssertionError: without a terminal the exit is 2` (expected 3, 02 §4) |
| `test_P3_S06_X02_one_entity_split_event_by_the_owner_applied_through_the_outbox` | same as T01 |
| `test_P3_S06_X03_into_new_creates_n_entities_with_the_chosen_names_and_concepts` | same as T01, `--into-new 3` |

Not shown by this run: everything after the first split (the entities, `entity_split`, the mappings and their candidates, the review
push and the reviewer's assignments, the views, the names and concepts, the event), because the stub stops each test first, and the
dialogue driver (`split_dialogue`) has not met a real prompt: its answers to the prompts are a reading the owner must confirm (owner item 1
in evidence/P3-S06/progress.md). The declined-confirmation part of X01 is not shown to fail yet (the test stops at the no-terminal check).

## Red team round 1 (tests in `test_p3_s06_redteam1.py`)

Run on the server clone at the WIP commit e220c4b (`srv-test.sh p3s06rt1 --runxfail -q -p no:randomly
tests/contract/p3_s06/test_p3_s06_redteam1.py`): `5 failed in 55 s`. The world builds, the planted failure (a trigger the test creates in
its own `stdref`) applies, and every precondition holds in each test; each test stops at the missing behaviour.

| Test | Failure reason |
|---|---|
| `test_P3_S06_RT1_F1_a_concept_typed_twice_in_one_prompt_is_refused_at_input_time` | `AssertionError: an entity.split event was recorded for a concept typed twice` (payload `concepts: [4, 4]`, event 18) |
| `test_P3_S06_RT1_F2_a_merge_of_or_into_a_is_refused_while_a_split_of_a_is_unapplied` | `AssertionError: an entity.merge event was recorded for 4 -> 8 over an unapplied split of 4` (event 19) |
| `test_P3_S06_RT1_F3_a_split_of_a_is_refused_while_a_merge_into_a_is_unapplied` | `AssertionError: an entity.split event was recorded for 4 over an unapplied merge 8 -> 4` (event 19) |
| `test_P3_S06_RT1_F4_std_run_after_a_split_does_not_assign_the_values_of_a_to_a_new_entity` | `AssertionError: [(1,)] mappings point to the new entities [14, 15] after std run` (the `needs_review` row closed, a `resolved` tier0.alias row on new entity 14); round 1 follow-up: the test asserts only this plan sentence (the history-unchanged assertion was removed) |
| `test_P3_S06_RT1_F5_a_value_with_tier_one_suggestions_is_pushed_with_the_new_entities` | `AssertionError: a1 has a tier-1 suggestion of A: candidate lines ['c1: Craft Delta (id 4)'], expected the two new entities 14 and 15` |
