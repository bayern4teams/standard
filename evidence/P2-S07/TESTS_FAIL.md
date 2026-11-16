# P2-S07 tests: failure before the implementation

Run on server clone B at commit a614309 with `--runxfail` (the step is in `tests/pending.txt`):
`9 failed in 50.17s`. Every test builds its world first (source database, confirmed binding,
`std run --tiers 0`, planted entities and suggestions; T05 also checks its tier-1 precondition) and
fails at the first call of the missing behaviour, `std review push`:
`AssertionError: ... exited 2: std review push: not implemented in this version`.

| Test | Failure reason |
|---|---|
| `test_P2_S07_T01_push_30_values_answer_them_and_pull_one_event_per_response` | `std review push --type job_title` exited 2: not implemented in this version |
| `test_P2_S07_T02_alias_growth_tier_0_resolves_twins_with_no_value_going_to_tier_1` | same (`--type job_title`, the world of T01) |
| `test_P2_S07_T03_bulk_submit_of_25_records_gives_25_review_approve_events` | same (`--type technology`), before any browser starts; on the server Chromium is also missing (P1-S13 state) |
| `test_P2_S07_T04_priority_one_when_tier_2_and_3_agree_by_probability_descending` | same (`--type industry`) |
| `test_P2_S07_T05_reject_note_stores_a_rejection_and_the_candidate_leaves_tier_1` | same (`--type language`), after the tier-1 precondition (both candidates found) passed |
| `test_P2_S07_T06_approve_for_an_entity_merged_in_the_meantime_is_stored_against_the_survivor` | same (`--type country`) |
| `test_P2_S07_X01_no_duplicate_push_one_event_per_response_and_none_stays_out` | same (`--type seniority`) |
| `test_P2_S07_X02_suggestions_prefill_choice_and_match_type_from_the_best_tier` | same (`--type field_of_study`) |
| `test_P2_S07_X03_reject_a_relation_and_accept_a_merge_suggestion_stores_the_decision_only` | same (`--type relation_suggest`) |

No test needs the embedder, reranker or decision model; none is `gpu` or blocked-owner.
Assertions after the push were not reached; they were checked only by reading (not run).

## Fix round 1

New file `tests/contract/p2_s07/test_p2_s07_fix1.py` (X04 to X08, findings F1 to F5 of `REDTEAM.md`; F6 to F9 are owner items and have no test). Run on server clone B at the WIP head `be4f7fa` (`srv-test.sh`, small fixtures only): `5 failed in 56.99s`. P2-S07 is not in `tests/pending.txt` (the step is implemented), and it is not added: adding it would make the passing locked tests strict XPASS. Each test fails at the assertion of the missing behaviour, after its world, push, answers and pull ran.

| Test | Failure reason |
|---|---|
| `test_P2_S07_X04_concurrent_pulls_apply_each_response_once` (F1) | `AssertionError: review.approve events per value {2: 2, 3: 2, ... 13: 2}; D29: exactly one each`; the other pulls report `duplicate key value violates unique constraint "value_mapping_current"` |
| `test_P2_S07_X05_new_entity_from_a_display_value_with_control_characters_has_a_valid_name` (F2) | `the name of the new entity for 'zz... trail\n' is stored as 'zz... trail\n': control characters ['\n']` |
| `test_P2_S07_X06_two_global_aliases_for_one_name_in_one_pull_are_not_both_global` (F3) | `alias rows [{'entity_id': 28, 'scope_binding_id': None}, {'entity_id': 29, 'scope_binding_id': None}]`: both global, `[True, True] == [False, True]` |
| `test_P2_S07_X07_accepted_relation_with_one_survivor_is_refused_at_pull_and_the_outbox_runs` (F4) | `statuses {1: 'accepted', 2: 'accepted'}` (the same-survivor relation is accepted), `pull exit 0: relation_suggest: 2 responses applied` |
| `test_P2_S07_X08_an_other_entity_id_that_is_no_id_is_refused_and_later_responses_apply` (F5) | `a Python exception reached the user: ... Detail: ValueError: invalid literal for int() with base 10: '²'` |

Choices to confirm: X05 asserts `name.split() == display.split()` and no Unicode `Cc` character (the plan and the norm definition fix no exact stored form); NUL is not tested (PostgreSQL text cannot hold it). X08 does not demand a `Fix:` hint for the 30-digit ID (that is F9b, an owner item); it demands the item names `value <id>` in the pull output.
