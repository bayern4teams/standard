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
