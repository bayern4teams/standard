# P2-S06 tests (tier 3 only): failure before the implementation

Scope (owner 2026-11-15: decision model not available for now): tier 2 is not written. Skipped
test ids: **T01** (tier 2 on 50 values; needs the decision model, review date 2026-11-30). T04 needs
the decision model too and is written with the `gpu` marker (03 §5 mechanism of P2-S02: it fails
with "endpoint down", it never skips).

Run on the server clone at commit b2ac1a2 (`--runxfail`, the step is in `tests/pending.txt`):
`5 failed`. The server's LLM endpoint is up and its decision endpoint is down.

| Test | M | Failure reason |
|---|---|---|
| `test_P2_S06_T02_every_tier_3_suggestion_has_a_transcript_of_executed_calls` | gpu | `AssertionError: tier 3 exited 1: error: no input database 'p2s06' in .env` (`std run` has no `--phase`; it streams the source instead of running tier 3) |
| `test_P2_S06_T03_same_family_for_tier_2_and_tier_3_is_refused` | no | `AssertionError: the refusal message is missing: error: no input database 'p2s06' in .env` (no "tier 3 must use a different model family than tier 2 (D26)") |
| `test_P2_S06_T04_the_tier_3_prompt_never_contains_the_tier_2_answer` | gpu | `GPU endpoint decision unreachable or not configured; owner must start the decision model (90-owner-actions.md §5)`: blocked by the decision model; behind it the failure would be the same as T02 |
| `test_P2_S06_T05_tools_without_embedder_capped_children_unknown_name` | no | `ModuleNotFoundError: No module named 'standard.match.tier3'` |
| `test_P2_S06_T06_tools_give_the_same_results_without_a_network` | no | `ModuleNotFoundError: No module named 'standard.match.tier3'` |

The plumbing T06 and T05 use (planted stdref rows, the Unix-socket forwarder, the container with
`--network none`, the embedder client against the real HTTP server) was checked separately with a
temporary probe that ran a program of its own in the container: it passed (container network mode
`none`, no network, 63 planted ids read through the socket). The probe is not kept.

## Fix round 1 (X-series, `tests/contract/p2_s06/test_p2_s06_fix1.py`)

Red-team findings F1 and F2 (REDTEAM.md, medium). Run on server clone B (head bcf43df, re-run after the guard fix, same reasons):
`9 failed`. P2-S06 is not in `tests/pending.txt` (the step is implemented), so they fail hard and are
not xfail; adding the step would turn the locked passing tests into strict XPASS, so it is not added.
Expected run states come from `work.run.status CHECK ('running','done','failed')`
(0001_core.sql) and the precedents `pipeline.run` and tier 3's own `ModelError` path (both close the
row `failed` with the error text). Three scenarios of 3 values each; the second value gets the bad reply.

| Test | Failure reason |
|---|---|
| `test_P2_S06_X01_...[no_function]` | `the run row stays 'running' after the run ended` (`Detail: KeyError: 'function'`; CLI Fix is the generic "std db migrate ... SRC_*") |
| `test_P2_S06_X01_...[no_id]` | same, `KeyError: 'id'` |
| `test_P2_S06_X01_...[arguments_object]` | same, `TypeError: the JSON object must be str, bytes or bytearray, not dict` |
| `test_P2_S06_X01_...[tool_calls_string]` | same, `TypeError: string indices must be integers, not 'str'` |
| `test_P2_S06_X02_...[nul_search]` | `the value after the bad one was never processed` (`DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes` out of `call_tool`; run `failed`, only value 0 has a suggestion) |
| `test_P2_S06_X02_...[nul_entity_type]` | same, `DataError` |
| `test_P2_S06_X02_...[nul_argument]` | same, `UntranslatableCharacter` at the evidence INSERT (NUL in the stored tool arguments) |
| `test_P2_S06_X02_...[nul_reason]` | same, `UntranslatableCharacter` at the evidence INSERT |
| `test_P2_S06_X02_...[nan_answer]` | same, `InvalidTextRepresentation` at the evidence INSERT (`NaN` in the answer JSON) |

Accepted fixes (the tests allow both): X01 the run ends `failed` with a model-reply `Fix:` (exit 1),
or `done` with the value queued (exit 0); X02 the bad value is refused or sanitised, the other two
values get their suggestion in the same run.

## Fix round 2 (Y-series, `tests/contract/p2_s06/test_p2_s06_fix2.py`)

Red-team round 2 findings F10, F11, F12 (REDTEAM.md, medium; F13 low and the owner item: no test).
Run on server clone B (head after the last WIP commit, same 17 failures): `17 failed`. Same world and oracle as X01/X02 (imported from
`test_p2_s06_fix1.py`: `Scenario`, `check_run_closed`, `WRONG_FIX`): the run row is final, the values
before and after the bad one get their suggestion, no input-database Fix. Y02 answer cases also need
`invalid_answer: true` on the bad value (the way the `NaN` case ends); Y03 and the `tool_name` case
also rerun against a healthy model: rerun `done`, 3 of 3 values answered, no `running` row.
Content nested 5,000 deep is not tested: Python 3.13's decoder reads it (the answer is a list, so
`invalid_answer` today) and a test for it cannot fail first (L3); measured, it passed on the unfixed
code, the other five Y03 cases fail.

| Test | Failure reason |
|---|---|
| `Y01[reason]` | `the value after the bad one was never processed` (`InvalidTextRepresentation: Unicode low surrogate must follow a high surrogate` at the evidence INSERT; run `failed`, rc 1, wrong Fix "std db migrate ... SRC_*") |
| `Y01[evidence_key]` | same |
| `Y01[get_entity_argument]` | same (the surrogate in the stored tool arguments) |
| `Y01[search_argument]` | same |
| `Y01[raw_text_of_invalid_answer]` | same (the surrogate in `evidence.raw`) |
| `Y01[tool_name]` | `the run row stays 'running' after the run ended` (`UnicodeEncodeError: 'utf-8' codec can't encode character '\ud800'` in the next chat request, outside the `except`) |
| `Y02[inf_in_evidence]`, `[neg_inf_in_evidence]`, `[inf_in_evidence_list]` (answer) | `the value after the bad one was never processed` (`InvalidTextRepresentation: Token "Infinity"/"-Infinity" is invalid`; run `failed`) |
| `Y02[inf_in_arguments]`, `[neg_inf_in_arguments]`, `[inf_as_entity_id_argument]` (tool arguments) | same (`Token "Infinity" is invalid` at the transcript in the evidence INSERT) |
| `Y03[content-50000]`, `[evidence-5000]`, `[evidence-50000]`, `[arguments-5000]`, `[arguments-50000]` | `the run row stays 'running' after the run ended` (`RecursionError: maximum recursion depth exceeded ...` out of `json.loads` or `Jsonb`; rc 1, wrong Fix) |

## Fix round 3 (Z-series, `tests/contract/p2_s06/test_p2_s06_fix3.py`)

Red-team round 3 finding F14 (REDTEAM.md, medium; F15 to F17 and R3-17 are accepted lows: no test).
Run on server clone B (`4 failed`). The fake LLM answers every chat request with garbage (own stdlib
server in the test file, because `tests/unit/model_server.py` fixes its headers): a body with
`Content-Encoding: gzip` that is not gzip (`httpx.DecodingError`) and a 200 body nested 100,000 deep
(`RecursionError`). Oracle: the same class (HTTP 400/401/302, non-JSON 200, `choices: []`) already
fails the run (REDTEAM.md R3-08), with a `Fix:` naming the model endpoint (X01). A single bad
answer stays that value's `invalid_answer` (X02, Y01 to Y03 unchanged).

| Test | Failure reason |
|---|---|
| `Z01[gzip_bad_body]` | `the run is done, not failed` (run `done`, rc 0, 3 values stored `invalid_answer` with `DecodingError: Error -3 while decompressing data`) |
| `Z01[json_nested_100000_deep]` | same, error `RecursionError: maximum recursion depth exceeded while decoding a JSON array` |
| `Z02[gzip_bad_body]` | `endpoint garbage was stored as an invalid_answer for 3 value(s); the fingerprint skip would never retry them` (the healed rerun is only reached after the fix) |
| `Z02[json_nested_100000_deep]` | same |

## Round: #294 registry gate off (test writer, 2026-12-05)

| Test | Failure |
|---|---|
| test_P2_S06_T03_same_family_for_tier_2_and_tier_3_is_refused | `AssertionError: \`std model register p2s06-decision\` exited 1` — `error: not registered: the confirmation was not 'register model p2s06-decision'` (setup registration now runs without the typed answer, #294; the family refusal itself is unchanged code) |
| test_P2_S06_T03_tier3_accepts_models_that_are_not_registered | `tier 3 still demands registered models: error: the policy names models that are not registered: q1-registry-off-decision, q1-registry-off-llm` (the tier-3 model_key/served_name lookups still fire, #294) |

Red run: `~/std-logs/q1-registry-off-red.log` — `4 failed, 2 passed in 8.27s` (with the P2-S01 rows).
