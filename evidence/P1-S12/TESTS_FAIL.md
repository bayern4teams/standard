# P1-S12 tests fail first (L3)

Run: clone A of the test server at `07489c9` (the tests are identical in the final commit), log
`a-s12-test-3`: `12 failed in 55.75s`, exit 1. Every test fails for a missing behaviour. Before it,
`a-s12-test-1` (`ValueError: env_file must be named .env`, a typo of the test world) was fixed in
`WIP TEST P1-S12: the app's .env is env/.env`. The test bodies were also run against a hand-written
`apply` done in SQL by the admin (log `a-s12-probe-1`, `a-s12-probe-2`, scratch file left in
`~/std-run/probe-s12/`): the native-array, JSON-array and chained-context bodies and the
atomic body (swap, `REVOKE`, failed reload, swap back) passed, so the tests can pass.

Current `std writeback apply` for ClickHouse stops after "columns skills_std_id and
skills_std_status exist" (nothing is written, exit 0): the P1-S08 state.

| Test | Failure (log `a-s12-test-3`) | Class |
|---|---|---|
| `test_P1_S12_T01_alias_values_equal_the_oracle_for_every_row` | `AssertionError: 2973 rows that have a mapping show (NULL, NULL)` | apply writes no map |
| `test_P1_S12_T01_a_missing_dictionary_stops_apply_with_the_plan_hint` | `AssertionError: apply ran although std.dict_3 is missing: std writeback apply: binding 3: columns skills_std_id and skills_std_status exist` / `assert 0 != 0` | apply does not check the dictionary (step 1) |
| `test_P1_S12_T01_a_second_apply_swaps_in_the_new_map_and_leaves_no_helper_table` | `AssertionError: 2972 rows that have a mapping show (NULL, NULL)` | apply writes no map |
| `test_P1_S12_T01_a_map_of_more_than_one_insert_is_complete` | `AssertionError: assert 0 == 100120` (`count('std.map_3')`) | apply writes no map |
| `test_P1_S12_T01_history_keys_hold_the_old_map_content_and_the_new_one` | `AssertionError: 2974 rows that have a mapping show (NULL, NULL)` | apply writes no map |
| `test_P1_S12_T02_apply_writes_no_byte_into_the_source_table` | `AssertionError: apply made no ALIAS value visible: nothing was tested` / `assert 0 > 0` | apply writes no map |
| `test_P1_S12_T03_a_dictionary_load_failure_keeps_the_previous_mapping` | `AssertionError: 1978 rows that have a mapping show (NULL, NULL)` (the first apply, before the `REVOKE`) | apply writes no map |
| `test_P1_S12_T04_same_value_in_companies_of_different_countries_gets_different_ids` | `AssertionError: 34 rows that have a mapping show (NULL, NULL)` | apply writes no map |
| `test_P1_S12_T04_apply_reloads_the_chained_context_dictionaries` | `AssertionError: 34 rows that have a mapping show (NULL, NULL)` | apply writes no map |
| `test_P1_S12_T04_a_context_table_with_duplicate_keys_makes_its_values_ambiguous` | `std writeback plan --binding 2 exited 1: error: context key 'country' of binding 2 needs the join, and a ClickHouse ALIAS column cannot join. Fix: the owner adds a ch_context_dicts entry for it` | dropped ALIAS context: `plan` (P1-S08 `ddl.ch_context`) refuses the stored context; see progress.md |
| `test_P1_S12_T05_native_array_binding_gives_arrays_equal_to_the_oracle` | `AssertionError: 126 wrong rows, first: row 1 [...]: got ([0, 0, 0, 0], ['', '', '', '']), want ([20001, 20001, 0, 20003], ['resolved', 'resolved', 'invalid', 'resolved'])` | apply writes no map |
| `test_P1_S12_T05_json_array_binding_gives_arrays_equal_to_the_oracle` | `AssertionError: 150 wrong rows, first: row 1 [...]: got ([], []), want ([20001, 0, 0], ['resolved', 'needs_review', 'needs_review'])` | apply writes no map |

The assertions on `write_batch`, `write_history_key`, `system.parts`, `system.mutations`,
`system.dictionaries`, the exception text and the restored map come after the first ALIAS check, so
they are not reached today. The probe ran the ALIAS, dictionary-state, `std` table-name,
exception-name and restore checks on a real server.
