# P1-S08 tests fail first (L3)

Run `a-s08-test-2.log` on the test server (clone A, commit `295ff4b`), `pytest -p no:randomly
--runxfail tests/contract/p1_s08`: `20 failed in 59.97s`. Every test fails for the missing
behaviour. In 18 of 20 the whole test pipeline up to the plan ran before the failure: profile,
suggest, set-context, binding confirm, write mode confirm, action suggest and action confirm
(owner-only commands under a pseudo-terminal), then `std writeback plan --binding N` exits 2 with
`std writeback plan: not implemented in this version`. The `ClickHouse` and `hostile` cases did
this with the hostile database, schema, table and column names too, so earlier steps hold for them.

| Test | Failure reason |
|---|---|
| `test_P1_S08_T01_alias_over_complex_key_dictionary_maps_ids_and_null` | `AssertionError: std writeback plan --binding 1 exited 2: std writeback plan: not implemented in this version` |
| `test_P1_S08_T02_arraymap_alias_over_array_string_column` | same, binding 1 (`native_array`) |
| `test_P1_S08_T03_chained_context_dictionary_gives_context_dependent_ids` | same, binding 2 (`people.skills`, with `ch_context_dicts`) |
| `test_P1_S08_T04_mode_d_plan_is_exact_and_apply_needs_the_dba_script` | same, binding 1 (PostgreSQL, mode D) |
| `test_P1_S08_T05_postgres_hostile_identifiers_survive_the_script[quote-semicolon-comment]` | same |
| `test_P1_S08_T05_postgres_hostile_identifiers_survive_the_script[single-len63-quote]` | same |
| `test_P1_S08_T05_postgres_hostile_identifiers_survive_the_script[fixed-unicode-fixed]` | same |
| `test_P1_S08_T05_postgres_hostile_identifiers_survive_the_script[unicode-space-single]` | same |
| `test_P1_S08_T05_postgres_hostile_identifiers_survive_the_script[semicolon-fixed-backtick]` | same |
| `test_P1_S08_T05_clickhouse_hostile_identifiers_survive_the_script[backtick-quote-single]` | same |
| `test_P1_S08_T05_clickhouse_hostile_identifiers_survive_the_script[semicolon-comment-backtick]` | same |
| `test_P1_S08_T05_clickhouse_hostile_identifiers_survive_the_script[unicode-fixed-space]` | same |
| `test_P1_S08_T05_clickhouse_hostile_identifiers_survive_the_script[fixed-single-semicolon]` | same |
| `test_P1_S08_T06_postgres_add_column_keeps_relfilenode` | same |
| `test_P1_S08_T06_clickhouse_alias_columns_keep_the_parts` | same |
| `test_P1_S08_in_place_confirmed_adds_the_update_grant_on_the_value_column` | same |
| `test_P1_S08_multi_value_binding_uses_array_types` | same |
| `test_P1_S08_mode_w_plan_has_the_alter_and_no_grant` | same |
| `test_P1_S08_plan_folder_is_git_ignored` | `AssertionError: writeback-plans/ is not in .gitignore ... (exit 1)` (`git check-ignore`) |
| `test_P1_S08_env_example_lists_the_dict_password_key` | `AssertionError: .env.example has no SRC_<NAME>_DICT_PASSWORD` |

## Probe: the lines the tests do not reach before `plan` exists

The tests stop at `plan`, so the rest of their bodies was proved with a probe (not committed;
`~/std-run/probe-s08/test_probe_s08.py` on the server, logs `a-s08-probe-4.log` and
`a-s08-probe-5.log`). The probe replaces `run_plan` and `run_apply` with a hand-written plan (the
plan's own text for PostgreSQL; the template of 20-phase-1.md P1-S08 for ClickHouse, with the two
changes below) and runs the real tests against the real containers: `17 passed` plus T04 passed
alone with a fake `apply` (`1 passed`). So the test bodies work on PostgreSQL 16.15 and ClickHouse
26.8.2.7: only the real `plan` and `apply` are missing. The probe also shows two defects in the
plan's ClickHouse template (see progress.md, "Open questions for the lead"):

1. `entity_ids Array(UInt64) DEFAULT []` in `CREATE DICTIONARY` is a syntax error on 26.8.2.7
   (`Code: 62 ... failed at position 127 (]): ])`). `DEFAULT [0]` and no `DEFAULT` parse.
2. `GRANT SYSTEM RELOAD DICTIONARY ON std.* TO <app_user>` fails: `Code: 509 ... SYSTEM RELOAD
   DICTIONARY cannot be granted on the database level. (INVALID_GRANT)`. It is a global privilege
   (`ON *.*`).

With no `DEFAULT` on the two array attributes and the grant `ON *.*`, the ALIAS expressions of the
plan work (T01-T03 spikes pass on the hand-written script).
