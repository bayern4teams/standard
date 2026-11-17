# P3-S08 tests: failure before the implementation

Run on the server clone at commit def4052 (`srv-test.sh p3s08a --runxfail -q -p no:randomly tests/contract/p3_s08`, the step is in
`tests/pending.txt`): `16 failed in 36.50 s`. In every test the world builds without error first: the fresh stdref is migrated, CIP
v1 is loaded and seeded, the values and mappings are planted, each orphan is inserted with the test's own SQL (stdwork or stdref), and in
T03 `std refdata seed` dies after the stdref commit and the test sees exactly one event in the crash window (`ref.applied_event` with
`outbox_state.applied_at` NULL). No test needs the embedder, the reranker or the decision model, and no test needs a real source
database, so nothing is skipped and nothing is blocked-owner. Each test then stops at its first use of the missing behaviour: `std ops
orphan-check` is the unbuilt stub. The helper `orphan_check` fails on the stub's own text, so that no exit-code assertion passes by the
stub's non-zero exit (T02, T02a, T02b, T03a).

Every row has the same failure: `AssertionError: `std ops orphan-check` is not built yet: std ops orphan-check: not implemented in this version`
(`tests/contract/p3_s08/p3_s08_world.py::orphan_check`).

| Test | What it plants, then stops at |
|---|---|
| `test_P3_S08_T01_a_clean_state_reports_all_counts_0_and_exits_0` | the clean seeded world, checked non-empty (entities, names, mappings) |
| `test_P3_S08_T02_a_planted_orphan_is_reported_exactly_and_exits_non_zero` | a `value_mapping` row with a missing `entity_id` |
| `test_P3_S08_T02a_every_listed_reference_is_checked[value_mapping.entity_id]` | a `value_mapping` row, missing entity |
| `test_P3_S08_T02a_every_listed_reference_is_checked[candidates.name_id]` | a `value_mapping.candidates` entry with a missing `name_id` |
| `test_P3_S08_T02a_every_listed_reference_is_checked[suggestion.entity_id]` | a `suggestion` row (and its `work.model` row), missing entity |
| `test_P3_S08_T02a_every_listed_reference_is_checked[candidate_rejection.entity_id]` | a `candidate_rejection` row, missing entity |
| `test_P3_S08_T02a_every_listed_reference_is_checked[merge_suggestion.entity_b]` | a `merge_suggestion` row, `entity_b` missing |
| `test_P3_S08_T02a_every_listed_reference_is_checked[relation_suggestion.object_id]` | a `relation_suggestion` row, `object_id` missing |
| `test_P3_S08_T02a_every_listed_reference_is_checked[release_impact_item.entity_id]` | a `release_impact_item` row, missing entity |
| `test_P3_S08_T02a_every_listed_reference_is_checked[entity.created_event_id]` | a `ref.entity` row, `created_event_id` in no event |
| `test_P3_S08_T02a_every_listed_reference_is_checked[entity_name.event_id]` | a `ref.entity_name` row (no release), `event_id` in no event |
| `test_P3_S08_T02a_every_listed_reference_is_checked[entity_relation.event_id]` | a `ref.entity_relation` row (no release), `event_id` in no event |
| `test_P3_S08_T02b_counts_every_orphan_and_lists_at_most_100_ids` | 120 `value_mapping` rows with missing entities |
| `test_P3_S08_T03_the_crash_window_is_repaired_and_reported_as_1_repaired` | the real crash of `std refdata seed` (hook `STD_TEST_CRASH_AFTER_REF_COMMIT=1`) |
| `test_P3_S08_T03a_an_event_older_than_1_hour_and_not_applied_is_reported` | an outbox event made 2 hours ago, not applied |
| `test_P3_S08_T03b_an_event_younger_than_1_hour_and_not_applied_is_not_an_orphan` | an outbox event made 5 minutes ago, not applied |

Not shown by this run, because each test stops at its first missing behaviour: the exit code, the `ops.orphan_check` event (one per
run), its counts and listed IDs, that the check changes no row (T02), the repair of `applied_at` and the clean run after it (T03), the cap
of 100 IDs (T02b). Owner items (no test, the plan is silent): evidence/P3-S08/progress.md.
