# P2-S06 tests (tier 3 only): failure before the implementation

Scope (owner 2026-11-15: decision model not available for now): tier 2 is not written. Skipped
test ids: **T01** (tier 2 on 50 values; needs the decision model, review date 2026-11-30). T04 needs
the decision model too and is written with the `gpu` marker (03 §5 mechanism of P2-S02: it fails
with "endpoint down", it never skips).

Run on the server clone at commit bcb88077a (`--runxfail`, the step is in `tests/pending.txt`):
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
