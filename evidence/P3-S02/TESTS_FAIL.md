# P3-S02 tests: failure before the implementation

Run on the server clone at the WIP commit (`srv-test.sh ... --runxfail tests/contract/p3_s02`, the step is in
`tests/pending.txt`): `7 failed`. Every test builds its world without error first: the generated v1 and v2 releases load
(v1 `active`, v2 `validated` by the P0-S07 rule), the GeoNames world is seeded and every deleted feature has an entity.
Each test then stops at its first use of the missing behaviour: `std release diff` is not a command and
`ref.release_diff` does not exist. No test needs a model, so none is blocked-owner; nothing is skipped.

| Test | Failure reason |
|---|---|
| `test_P3_S02_T01_gleif_delta_changes_exactly_the_leis_of_the_delta_file` | `AssertionError: std release diff --source gleif --version 2026-11-18-s02-delta --delta exited 2: ... invalid choice: 'diff' (choose from 'daily', 'impact', 'apply')` |
| `test_P3_S02_T02_diff_lists_exactly_the_added_removed_and_renamed_codes` | same, `--source cip2020 --version 2020-s02b` |
| `test_P3_S02_T02b_diff_lists_the_reparented_code_with_old_and_new_parent` | same, `--source isic4 --version 4-s02b` |
| `test_P3_S02_T03_version_rows_only_for_added_and_changed_concepts` | same, `--source cip2020` |
| `test_P3_S02_T04_geonames_deletes_remove_the_features_and_leave_their_entities` | same, `--source geonames --version 2026-11-18-s02-delta --delta` |
| `test_P3_S02_X01_release_diff_table_has_the_planned_columns` | `AssertionError: ref.release_diff has columns {}, the plan says {'release_id': 'integer', 'external_id': 'text', 'change': 'text', 'detail': 'jsonb'}` |
| `test_P3_S02_X02_diff_of_a_release_that_was_not_loaded_fails_and_names_the_fix` | `AssertionError: exit code 2, expected 1` (argparse: invalid choice `diff`) |

Not shown by this run: everything after the diff (the rows, the detail, the version rows, the entity snapshot, the GLEIF API
key check at the end of T01), because the missing command stops each test first. The GLEIF API keys were read once by hand on
2026-11-17: `data.lei2.delta_files` and `data.rr.delta_files` hold `IntraDay`, `LastDay`, `LastWeek`, `LastMonth`, each with
`csv`, `json`, `xml` and a `url`; T01 uses `LastDay` (24 h).
