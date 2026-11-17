# P3-S03 tests: failure before the implementation

Run on the server clone at the WIP commit 9b255d6 (`srv-test.sh p3s03a --runxfail -q -p no:randomly tests/contract/p3_s03`, the step is
in `tests/pending.txt`): `26 failed in 68 s`. In the 25 tests that run `std release impact`, the generated world builds without error
first: v1 and v2 load (v1 `active`, v2 `validated`), the seed makes one entity per concept, `std release diff` runs and lists exactly the
planned rows (the test asserts that), and the values, bindings and mappings are planted. Each of those tests then stops at its first use
of the missing behaviour: `std release impact` is a stub. X01 stops at the missing table. No test needs a model, so none is
blocked-owner; nothing is skipped.

| Test | Failure reason |
|---|---|
| `test_P3_S03_T01_...[concept_added]` and the 4 negative cases `[concept_added_no_equal_value]`, `[concept_added_value_needs_review_now]`, `[concept_added_value_resolved_by_review]`, `[concept_added_value_of_another_entity_type]` | `AssertionError: std release impact --source cip2020 --version 2020-s03b exited 2: std release impact: not implemented in this version` |
| `...[name_added]`, `[name_added_no_equal_value]` | same |
| `...[name_removed_matched_by_a_mapping]`, `[name_removed_but_the_mapping_matched_the_code]`, `[name_removed_written_by_an_in_place_correction]`, `[name_removed_other_text_written_in_place]` | same |
| `...[name_made_untrusted]`, `[untrusted_name_removed]` | same, `--source gleif --version 2026-11-11-s03b` |
| `...[concept_removed_with_a_mapping]`, `[concept_removed_mapping_of_another_entity]` | same, cip2020 |
| `...[concept_deprecated_with_a_mapping]`, `[concept_deprecated_mapping_of_another_entity]` | same, gleif |
| `...[parent_changed_with_a_mapping]` | same, `--source isic4` (ISIC world) |
| `...[attribute_changed_org_rule]`, `[attribute_changed_loc_rule]`, `[attribute_changed_mapping_without_a_rule]`, `[attribute_changed_rule_mapping_of_another_entity]` | same, gleif |
| `test_P3_S03_T02_a_name_added_to_b_equal_to_a_value_resolved_to_a_touches` | same, cip2020 |
| `test_P3_S03_T03_a_removed_concept_with_no_mappings_is_safe` | same, cip2020 |
| `test_P3_S03_X01_release_impact_item_has_the_planned_columns_and_statuses` | `AssertionError: work.release_impact_item has columns [], the plan says ['affected_value_ids', 'change', 'entity_id', 'event_id', 'external_id', 'release_id', 'status']` |
| `test_P3_S03_X02_report_names_the_touching_items_and_the_affected_rows` | same stub message, cip2020 |

Counts from the log: 25 tests end with `std release impact: not implemented in this version` (16 on cip2020, 8 on gleif, 1 on ISIC) and 1
(X01) with the missing table.

Not shown by this run: everything after the impact command (the item rows, `affected_value_ids`, the event, the report), because the
stub stops each test first. Owner items (no test, the plan is silent): evidence/P3-S03/progress.md.

## Red team round 1 (tests/contract/p3_s03/test_p3_s03_redteam1.py)

Server run `rt1-p3s03`, 2 failed. Both fail for the missing behaviour, after the command ran.

| Test | Failure reason |
|---|---|
| `test_P3_S03_RT01_a_mapping_matched_via_any_row_of_a_duplicate_name_touches` (RT-S03-01) | `AssertionError: affected_value_ids [2], planted {'via_en': 1, 'via_de': 2}`: `classify` keeps one `name_id` per (entity, text); the value matched via the other name row is lost |
| `test_P3_S03_RT02_impact_refuses_a_release_that_was_never_diffed` (RT-S03-02) | `AssertionError: impact of a never-diffed release exited 0 (all-clear): ... 0 of 0 diff rows touching`: no refusal, no "run `std release diff` first" |
