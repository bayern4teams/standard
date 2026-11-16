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
