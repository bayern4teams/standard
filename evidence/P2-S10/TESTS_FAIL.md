# P2-S10 tests: failure before the implementation

Run on the server clone at commit 8c52417 (`srv-test.sh p2s10-test-1 ... --runxfail tests/contract/p2_s10`,
the step is in `tests/pending.txt`): `10 failed`. The tests only need the empty `refdb` and `work_db`
(no `refdb_loaded`). The four models register in setup, so the failures come from the step, not the fixtures.
Today `std policy approve` is a planned command: it prints "not implemented in this version" and exits 2.

| Test | Failure reason |
|---|---|
| `test_P2_S10_T01_without_a_tty_exit_3` | `AssertionError: exit 2, expected 3:` `std policy approve: not implemented in this version` |
| `test_P2_S10_T01_wrong_confirmation_changes_nothing[other_verb]` | `AssertionError: the command never printed a type exactly: ... prompt:` `std policy approve: not implemented in this version` |
| `test_P2_S10_T01_wrong_confirmation_changes_nothing[last_digit_changed]` | same as above |
| `test_P2_S10_T01_wrong_confirmation_changes_nothing[trailing_space]` | same as above |
| `test_P2_S10_T01_wrong_confirmation_changes_nothing[empty]` | same as above |
| `test_P2_S10_T01_right_text_writes_the_recommended_version_and_both_events` | `AssertionError: std policy approve exited 2:` `not implemented in this version` |
| `test_P2_S10_T01_error_target_option_changes_only_the_error_target` | `AssertionError: std policy approve --error-target 0.02 exited 2:` `not implemented in this version` |
| `test_P2_S10_T02_changed_report_file_is_refused[metrics.json]` | the tampered run passes by exit 2 (code != 0, nothing changed); the test then restores the file and fails: `AssertionError: the intact report was refused (exit 2): not implemented in this version` |
| `test_P2_S10_T02_changed_report_file_is_refused[recommendation.json]` | same as above |
| `test_P2_S10_T03_only_policy_and_pause_insert_a_policy_version` | `AssertionError: INSERT INTO work.match_policy_version is in ['audit/pause.py'], expected exactly ['audit/pause.py', 'match/policy.py']` |

T03 measured state: in `*.py` under `src/standard` the INSERT is only in `audit/pause.py`; `match/policy.py`
does not exist. The SQL seed in `migrations/stdwork/0004_bindings_values.sql` also contains the INSERT
(version 1 of every type); the guard looks at Python files only (question to the lead).

## Fix round 1

Source: `evidence/P2-S10/REDTEAM.md` (red team round 1, commit 362f9cd). New file `tests/contract/p2_s10/test_p2_s10_fix1.py`: X01 to X05, 13 test cases. Server run `p2s10-fix1-a` at `1ba0219f` with `--runxfail`: `13 failed in 28.37s`. Only the small `refdb` and `work_db` are used. `tests/pending.txt` is unchanged (empty): it is keyed by step, so adding P2-S10 would turn the passing T01 to T03 into strict XPASS failures; the X tests simply fail until the fix lands. Like P2-S03 X01 to X08, X tests are not matched by the contract guards (`T<nn>` IDs only).

| Test | Finding | Failure reason (measured) |
|---|---|---|
| `test_P2_S10_X01_pause_and_resume_after_an_approval_change_only_tier0_paused` | F1 | `AssertionError: std audit pause changed columns other than tier0_paused (old, new): {'tier3_band_low': (0.35, None), 'tier3_band_high': (0.875, None), 'embedder_model': ('bge-m3', None), 'reranker_model': ('qwen3-reranker-4b', None), 'calibration': ({...}, None), 'trgm_threshold': (0.42, None)}`. The approval, the pause and all setup ran; the resume step is not reached. |
| `test_P2_S10_X02_..._refused[other_model_same_family]` | F2 | `AssertionError: tier 2 and tier 3 of one family were approved` (`assert 0 not in (0, 3)`: exit 0, version stored). |
| `test_P2_S10_X02_..._refused[same_model_for_both_tiers]` | F2 | same: exit 0. |
| `test_P2_S10_X03_..._refused[k_not_an_integer]` | F3 | `AssertionError: {'k': 20.5} was approved` (exit 0; stored as 20). |
| `test_P2_S10_X03_..._refused[k_a_string]` | F3 | `AssertionError: {'k': '20'} was approved` (exit 0). |
| `test_P2_S10_X03_..._refused[tier_9_is_no_tier]` | F3 | `AssertionError: {'enabled_tiers': [0, 1, 2, 9]} was approved` (exit 0). |
| `test_P2_S10_X03_..._refused[tier_not_a_number]` | F3 | refused with the field named and a `Fix:`, but the fix is wrong: `error: std policy approve failed. Fix: run std db migrate and check STD_WORK_URL in .env. Detail: invalid input syntax for type smallint: "x"`; fails on `assert 'std db migrate' not in ...`. |
| `test_P2_S10_X04_..._without_a_traceback[nan]`, `[snan]`, `[abc]`, `[empty]`, `[hex]` | F4 | `AssertionError: a traceback instead of a message:` `Traceback (most recent call last): ... decimal.InvalidOperation`. |
| `test_P2_S10_X05_the_loser_of_two_racing_approvals_is_told_to_read_the_version_and_retry` | F5 | `AssertionError: raw database text for the loser b:` `error: std policy approve failed. Fix: run std db migrate ... Detail: duplicate key value violates unique constraint "match_policy_version_pkey"`. The race is forced (the test holds an uncommitted version 2 so both commands wait at the unique index), so a loser always exists. |

Rules of the tests and their sources (each docstring cites them): X01 P2-S10 "The audit pause and resume change only `tier0_paused`"; all columns come from `information_schema.columns`, only `version`, `tier0_paused`, `event_id` may differ. X02 D26, #62, P2-S06 "Family rule" (message text), RT-RULE-03. X03 P2-S10 T01 "a new version equal to `recommendation.json`" plus the column types `k int`, `enabled_tiers smallint[]` (P2-S01, P1-S01) and D25 (tiers 0 to 4); message says how to fix (02 §4, J11, "Fix:"). X04 exit 2 as `cli.py::policy_command` (missing options) and argparse give for bad options. X05 the lead's wording: the loser's message contains "another approval" and "retry", no "duplicate key", no "std db migrate".

### Needs owner decision (no test written: the rule is in no plan, design or decision-log text)

- F3, `k` <= 0 (and `k` NULL): searched `docs/design.md`, `docs/decision-log.md`, `docs/implementation/*.md` for "k_values", "smallest k", "k NULL". Found only `k_values: [1, 5, 10, 20, 50]` (30-phase-2.md P2-S09), "the smallest k with recall >= 0.99", "Until the owner approves a benchmark (D30a), `k` is NULL" (P2-S05). No text says an approved k must be >= 1 or not NULL.
- F3, inverted band (`low >= high`) and band outside [0, 1]: found "values whose calibrated top probability is in `[tier3_band_low, tier3_band_high)`" (P2-S06) and "the band `[low, high)` (the calibrated range where the tier-2 error is above the type's error target)" (P2-S09 item 5). No text states bounds or an order rule; the table has no CHECK on these columns (stdwork/0011_ai.sql).
- F3, `enabled_tiers` empty or without 0: found "Tier 0 is the only auto-approver" and "Fixed: Tier 0 ..." (matching-architecture.md, D25) and the seed `enabled_tiers '{0}'`. No text says the array must contain 0 or be non-empty.
- F3, tier 2 or 3 enabled with a NULL model: found "tier2 | the decision model (policy `tier2_model` must equal `STD_DECISION_MODEL`)" and "When the policy doesn't enable a tier for the type, that phase skips" (P2-S08); "tier 2 on or off" (P2-S09 item 5). No text says approve must refuse an enabled tier without a model.
- F3, `embedder_model` / `reranker_model` / `tier2_model` / `tier3_model` naming a model of another role: found the `work.model.role` CHECK list (P2-S01) and phase names "the embedder", "the reranker", "the decision model", "the LLM" (P2-S08, P2-S06). No text ties a policy column to a role or says approve must check it.
- F3, `calibration` not a JSON object (7): found `calibration jsonb -- fitted calibration per tier` (P2-S01). No text fixes its shape.
- F6, `policy.change` event carrying the report sha8 or the `benchmark.approve` event ID: found P2-S10 "records the events `benchmark.approve` (with the report's SHA-256 of `metrics.json` and `recommendation.json`) and `policy.change`". The plan puts the hashes on `benchmark.approve` only (already tested, T01). Also open: "report sha8" is the first 8 hex of `recommendation.json` today; the plan does not say which file.

## Fix round 2

Source: `evidence/P2-S10/REDTEAM.md` (red team round 2, commit 09db0b0, findings F7 and F10). New file `tests/contract/p2_s10/test_p2_s10_fix2.py`: X06 and X07, 5 test cases. Server run `p2s10-fix2-a` at `f0b0831` with `--runxfail`: `5 failed in 13.16s`. Only the small `refdb` and `work_db` are used. `tests/pending.txt` is unchanged (see Fix round 1).

| Test | Finding | Failure reason (measured) |
|---|---|---|
| `test_P2_S10_X06_a_column_added_by_alter_table_alone_is_carried_over_by_pause_and_resume` | F7 | `AssertionError: std audit pause lost `ex`: None, not 'custom'`. Setup: approve, `ALTER TABLE work.match_policy_version ADD COLUMN ex text DEFAULT 'dflt'` (view not recreated), version 3 with `ex = 'custom'`, real `audit.pause.pause()`. The resume step is not reached. |
| `test_P2_S10_X07_the_family_rule_ignores_case_and_surrounding_whitespace[other_case]` | F10 | `AssertionError: family 'Gemma' was taken for another family than gemma` (`assert 0 not in (0, 3)`: exit 0, version 2 stored). |
| `...[upper_case]` | F10 | same, family `'GEMMA'`. |
| `...[trailing_space]` | F10 | same, family `'gemma '`. |
| `...[leading_space]` | F10 | same, family `' gemma'`. |

Rules: X06 the comment in `audit/pause.py` ("a column added later is carried over") and P2-S10 "pause and resume change only `tier0_paused`". X07 D26, #62, P2-S06 "Family rule" (same message as X02). Not covered: a generated or identity-always column (RT2-06, LIMIT, no rule text).
