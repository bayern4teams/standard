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

## Red team round 1 tests (`test_p3_s02_redteam1.py`, run on the server against IMPL e12b7f2, 8 failed in 30 s)

Run: `srv-test.sh rt1fix -q -p no:randomly -n 0 tests/contract/p3_s02/test_p3_s02_redteam1.py`. Every test fails for the
finding it covers (the diff runs; the behaviour is wrong).

| Test | Finding | Failure |
|---|---|---|
| `test_P3_S02_T05_diff_does_not_depend_on_an_earlier_diff_of_another_release` | MULTI1 | `diff of v3 lists {'01.0104': 'added', '03.0103': 'added'}` (expected `{}`) |
| `test_P3_S02_T06_geonames_modification_of_the_population_only_is_not_a_change` | GNNOOP1 | `population-only modifications are listed: {'3098087': 'changed', '3186028': 'changed', '7580489': 'changed'}` |
| `test_P3_S02_T07_a_failed_rerun_keeps_the_diff_of_the_first_run` | ATOM1 | `a failed re-run lost or changed the diff: {2 removed rows} -> {}` (counts still say 2 removed) |
| `test_P3_S02_T08_a_killed_rerun_keeps_the_diff_of_the_first_run` | KILL1 | `the second run was killed and left 0 rows; the first run's 20000 rows must stay` |
| `test_P3_S02_T09_delta_on_a_full_validated_release_leaves_it_as_it_was` | MISUSE1 | `the refused --delta changed the release: validated -> staged` |
| `test_P3_S02_T10_refused_delta_of_a_folder_that_was_never_loaded_leaves_no_release_row` | MISUSE1, DBAD1 | `the refused --delta left a staged row` (first assertion; the GeoNames missing-file case is not reached) |
| `test_P3_S02_T11_gleif_rr_delta_of_an_lei_that_lei2_does_not_list_is_in_the_diff` | GLRR1 | diff lists only the renamed LEI; the LEI with the new parent is missing |
| `test_P3_S02_T12_gleif_delta_and_full_release_of_the_same_change_give_the_same_diff` | GLCLR1 | delta lists 1 LEI, the full release lists 2 (the LEI with the cleared legal-form code is missing) |

Not covered by a test (lead's order): RO1, SEED1, the crosswalk-row diff (owner items), RELOAD1, ORDER1 and the lows.
`tests/contract/p3_s02/MUTATE.txt` (T02b) is a locked file outside `evidence/P3-S02/`: not changed.
