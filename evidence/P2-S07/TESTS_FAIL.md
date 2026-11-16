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

## Fix round 2

New file `tests/contract/p2_s07/test_p2_s07_fix2.py` (X09 to X11, findings F10 and F11 of `REDTEAM.md` round 2; F12 to F14 are accepted lows and have no test). Run on server clone B at the WIP head `749a342` (`srv-test.sh`, small fixtures only): `3 failed in 45.86s`. Each test fails at the assertion of the missing behaviour, after its world, push, answers and pull ran. P2-S07 stays out of `tests/pending.txt` (as in round 1).

| Test | Failure reason |
|---|---|
| `test_P2_S07_X09_reference_names_with_control_characters_do_not_fail_the_push` (F10, RT-6h) | `AssertionError: std review push --type seniority exited 1 with reference names that hold a line break or a control character (the whole type is not pushed): ... ValueError: candidate c1 contains a line break` |
| `test_P2_S07_X10_new_entity_then_global_alias_for_one_name_in_one_pull` (F11, new entity first) | `AssertionError: 'zz.. mix new_first' is a global trusted name of entities [1, 2] [{'entity_id': 1, 'name_type': 'alias', 'scope_binding_id': None}, {'entity_id': 2, 'name_type': 'common', 'scope_binding_id': None}]`: `assert 2 <= 1` |
| `test_P2_S07_X11_global_alias_then_new_entity_for_one_name_in_one_pull` (F11, alias first) | same, entities `[6, 7]` (`alias` and `common`, both `scope_binding_id None`) |

Choices to confirm: X11 asserts only "at most one global holder" because the plan fixes no rule for which side is blocked when the alias comes first (a new entity's name is never scoped); X10 (new entity first) also asserts the alias is scoped to its binding with the "global blocked" note, as X06 does. X09 asserts the pushed label holds the same words on one line with no Cc character (the third planted name has its control character next to a space, so dropping it or replacing it by a space both pass), the planted IDs appear in `review_item.candidates` (any JSON shape), and an answer for the clean label resolves the value.
