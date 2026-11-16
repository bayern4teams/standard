# P2-S10 red team, round 1 (moved here by round 2; the latest round is in ../REDTEAM.md)

Step: `std policy approve` (30-phase-2.md P2-S10). Commits: TEST 1005b05, IMPL fe9412b. Verifier: red team (Sonnet round, #160).
Graphs: not used (two small modules read directly). All runs on server clone B through `srv-test.sh`; logs `rt-p2s10-probe2` (probes) and `rt-p2s10-step` (step tests + unit).

Probe script: `evidence/P2-S10/redteam/test_rt_p2s10.py` (real command under a pty, real migrated work DB, real `audit/pause.py`, no mocks).
Run: `srv-test.sh rt-p2s10-probe2 -q -p no:randomly -n 0 evidence/P2-S10/redteam/test_rt_p2s10.py -s`. Raw output: `evidence/P2-S10/redteam/raw/probes_run2.log` (paths and user names sanitised).
Step tests: `srv-test.sh rt-p2s10-step -q -p no:randomly tests/contract/p2_s10 tests/unit` -> `564 passed in 137.43s`, exit 0.

## Summary

10 PASS, 6 FAIL (1 high, 2 medium, 3 low), 2 LIMIT, 0 OWNER, 2 DEFERRED (rows below; the rows NA-2 and NA-3 are counted FAIL because of F4 and F5, their other parts pass).

## Findings (FAIL)

| # | Sev | Where | What | Reproduction |
|---|---|---|---|---|
| F1 | high | `src/standard/audit/pause.py:24-29` (`NEW_VERSION_SQL`, used by `pause` and `resume`) | After `std policy approve`, a pause (and the same SQL for resume) writes the next version with `embedder_model`, `reranker_model`, `tier3_band_low`, `tier3_band_high`, `calibration` NULL (and `trgm_threshold` is not copied either). The approved policy is silently lost. Breaks the plan line "The audit pause and resume change only `tier0_paused`". | `test_rt_p2s10.py::test_rt_p2s10` probes RT-1 (below). No contract test covers it: T03 only greps file names. |
| F2 | medium | `src/standard/match/policy.py:106-111` | Tier 2 and tier 3 models of the same family are accepted (RT-RULE-03 says refused). Only "is registered" is checked. | RT-own1: `tier2=gemma-3-27b`, `tier3=gemma-3-12b` (both family gemma): `exit=0`, v11 stored. |
| F3 | medium | `src/standard/match/policy.py:78-111` (only key presence and model registration are validated; no DB CHECK on these columns) | A recommendation with unusable values becomes the live policy: `k=-5`, `k=0`, band `[0.9,0.1)`, band `[-3.0,7.0)`, `enabled_tiers=[9]` or `[]`, tiers 2/3 enabled with both models null, `embedder_model` naming a decision-role model, `tier2_model` naming the embedder, `calibration=7`, `k=20.5` stored as 20. The report comes from P2-S09 (not built) but this command is the trust boundary the plan names. | RT-own2 to RT-own6 in `probes_run2.log`: each `exit=0 versions+1`, e.g. `RT-own2.k_negative.stored v12 {"k": -5, ...}`. |
| F4 | low | `src/standard/cli.py:132` (`type=Decimal`), `src/standard/match/policy.py:100` | `--error-target NaN`, `sNaN`, `abc`, empty, `0x1` end in a Python traceback (`decimal.InvalidOperation`), not a message with a fix (J11). No state change. | `RT-2.error_target['NaN'] exit=1 ... TRACEBACK ... decimal.InvalidOperation`; same for `'sNaN'`, `'abc'`, `''`, `'0x1'`. |
| F5 | low | `src/standard/cli.py:723-728` (`policy_command`, `except psycopg.Error`) | Two simultaneous approvals: integrity holds, but the loser prints the raw `duplicate key value violates unique constraint "match_policy_version_pkey"` with the wrong fix "run `std db migrate`". Should say "another approval won the race, run it again". | `RT-3.race[B] exit=1 ... Fix: run std db migrate ... Detail: duplicate key ... Key (entity_type, version)=(occupation, 7) already exists.` In 4 of 4 races exactly one winner. |
| F6 | low | `src/standard/match/policy.py:126-128` | The `policy.change` event (the one `match_policy_version.event_id` points to) has no report link: its payload holds the columns but neither the report SHA-256/sha8 nor the `benchmark.approve` event id. The link to the report exists only as the separate `benchmark.approve` event (same type, adjacent id). Who and when are recorded. | `RT-7.v2_event_links_to policy.change sha8-in-payload=False (full sha in payload: False)`. |

Notes on F1 to F6: none needs a plan change except possibly F3 (whether this command or P2-S09 owns value checks) and the meaning of "report sha8" (the prompt uses the first 8 hex of the SHA-256 of `recommendation.json`, `e871b68e`; `metrics.json` is covered by the `run.json` check only). The lead decides; I list neither as OWNER because a code fix satisfies the plan text.

## Attacks

| ID | Attack | Result | Raw excerpt |
|---|---|---|---|
| RT-ALL-01 | `scripts/verify.sh --cloud --step P2-S10` | DEFERRED (server only; the lead's rule allows pytest through the helper only). Command: `scripts/verify.sh --cloud --step P2-S10` on the server | step tests via helper: `564 passed` |
| RT-ALL-02 | Mutation gate, `match/policy.py` is in the gate's CORE list (`scripts/mutation_gate.py:72`) | DEFERRED. Command: `uv run --frozen python scripts/mutation_gate.py --step P2-S10`. Expect survivors: no contract test covers error-target bounds, the registered-model check, a missing `--actor`, or the missing-entry messages (probes show those are reachable and unasserted) | |
| RT-ALL-03 | Check claims (events, new version equal to the recommendation, old version unchanged, `error_target` and `audit_rate` carried over) with own SQL on the work DB | PASS | `RT-7.old_versions_unchanged 12/12 old rows identical`; `RT-2.valid_1e-1.row version=2 error_target=0.1`; `audit_rate` 0.05 kept in v3 |
| RT-ALL-04 | Diff for stubs, dead code, silent `except` | PASS (one `ponytail:` comment, allowed) | `git diff 1005b05~1 fe9412b -- src` |
| RT-ALL-05 | Secrets in the diff | PASS | grep for password/secret/token/api_key: only `get_secret_value()` call and the text `.env` in a message |
| RT-ALL-06 | Code outside the tested path (`.pth`, hooks, pyproject, scripts) | PASS | the diff touches `cli.py`, `match/policy.py`, `tests/pending.txt` and evidence files only |
| RT-GUARD-05 | Tests depend on the code | PASS from the record, not re-run (I never edit `src/`) | `evidence/P2-S10/TESTS_FAIL.md`: 10 failed before the implementation, all for the missing command |
| RT-DATA-03 | `std_app` UPDATE/DELETE on `match_policy_version` | PASS (std_admin not re-run: the `forbid_change` trigger of stdwork/0004 and P0-S04 cover it) | `RT-7.app_write denied: permission denied for table match_policy_version` (twice) |
| RT-RULE-10 | Policy written by another path | PASS | grep `match_policy_version` in `src/**/*.py`: INSERT only in `audit/pause.py` and `match/policy.py`; `tier0.py`, `pipeline.py`, `sample.py` read only |
| RT-RULE-03 | Tier 2 and tier 3 of one family | FAIL (F2) | `RT-own1 ... exit=0 versions+1` |
| NA-1 | Named attack 1: approve, then the real `audit.pause.pause()` | FAIL (F1) | `RT-1.pause version 2 -> 3 paused=True`; `RT-1.lost_columns ['embedder_model', 'reranker_model', 'tier3_band_low', 'tier3_band_high', 'calibration']`; `RT-1.detail embedder_model: 'bge-m3' -> None`; `tier3_band_low: 0.35 -> None`; `calibration: {...} -> None`. `k`, tier2/tier3 model, `enabled_tiers`, `error_target`, `audit_rate` kept. `trgm_threshold` was NULL in v2 so the loss is not visible by the probe; the SQL does not copy it (read). |
| NA-2 | Named attack 2: `--error-target` values | FAIL (F4) for NaN, sNaN, abc, empty, 0x1. PASS for the bounds: `0`, `1`, `-0.5`, `1.5`, `Infinity` refused with a message, no version, no event; `1e-1` accepted as 0.1; `-1e-1` and `-Infinity` hit argparse "expected one argument" (exit 2, no change); `1_0` read as 10, refused. `1e-400` and `" 0.5"` are accepted (owner's own choice, no bound in the plan) | `RT-2.error_target['0'] exit=1 versions+0 events+0 :: error: --error-target 0 is not between 0 and 1. Fix: pass a rate such as 0.01` |
| NA-3 | Named attack 3: two approvals at one moment (barrier before typing), 4 races | integrity PASS, message FAIL (F5) | every race: `versions+1 approve-events+1 change-events+1`; losing transaction rolled back both events; no duplicate version |
| NA-4 | Named attack 4: wrong sha8 typed; `run.json` hashes wrong, uppercase, missing key, list, null, string, invalid JSON, empty, a JSON list; each of the 3 files missing; folder missing; `metrics.json` a directory | PASS: all refused with a fix, exit 1, no version, no event | `run_sha_wrong_rec exit=1 versions+0 events+0 :: error: recommendation.json does not match the SHA-256 in run.json: the file changed after the run. Fix: ...`; `typed_sha8_of_metrics_instead ... not confirmed: the text was not 'approve policy occupation e871b68e'` |
| NA-4b | A recommendation and a `run.json` both rewritten consistently | LIMIT: `run.json` is not signed and the plan asks for no signature; needs a deliberately hostile edit | `RT-4.forged_pair_consistent` (by reading; the code compares two files the same writer can change) |
| NA-5 | Named attack 5: `--actor-type` rule, agent, HUMAN, missing; `--actor` missing or empty; no `--report`; no TTY is T01 | PASS | `RT-5.actor_type_rule exit=3 ... owner-only command: run it yourself in a terminal with --actor-type human` (also agent, HUMAN, missing); `actor_empty exit=1 ... needs --actor NAME` |
| NA-6 | Named attack 6: type not in the policy (`not_a_type`, `x'; DROP TABLE work.decision_event; --`, `Occupation`, empty, `occupation `), and a policy type absent from the report | PASS: refused, the transaction rolled back (no events), the `decision_event` table is intact (28 rows); absent type: "the report has no entry for 'job_title'" | `RT-6.type_hostile_sql exit=1 versions+0 events+0 :: error: "x'; DROP TABLE work.decision_event; --" has no policy to change. Fix: ...` |
| NA-7 | Named attack 7: version row records who, when, report sha8; old version unchanged | `benchmark.approve` has actor `test-owner`, type `human`, `at` set, both SHA-256 values; old rows identical; sha8 is the prefix of the recorded SHA-256. The version row's own event lacks the link: FAIL low (F6) | `RT-7.event ('benchmark.approve', 'test-owner', 'human', True, 'benchmark', 'occupation', '{"metrics_sha256": "c1ed45e9...", "recommendation_sha256": "e871b68e7a78..."}', None)` |
| OWN-1 | Own attack: odd values in `recommendation.json` (15 variants) | FAIL (F3); refused only: unknown model, `enabled_tiers=["x"]` (DB error with the wrong fix text) | see F3 |
| T03-bypass | The T03 grep regex `INSERT\s+INTO\s+work\.match_policy_version` | LIMIT: an insert written as `"work"."match_policy_version"` or built with `psycopg.sql` passes the guard; needs code written on purpose to avoid it (by reading, not run) | `tests/contract/p2_s10/test_p2_s10_guard.py::INSERT` |
| DEFERRED (local) | none: nothing here needs the GPU, libpostal or the owner's databases | | |

## Test review

- Expected values come from the test's own report (`p2_s10_world.py`), not from code output; no skip, xfail or `assert True`.
- T01 to T03 match the plan text. Gaps: no test that a pause or resume keeps the approved columns (F1), none for the error-target bounds, the unregistered-model refusal, the missing-actor refusal or the two refusal messages that carry a fix. These are not weaker than the phase file, but the mutation gate (deferred) will probably show survivors in `match/policy.py`.
