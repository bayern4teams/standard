# P2-S08 progress

## Test writer (tier0, tier1 lexical, tier3 only)

- Graphs: not used (the code is small; `cli.py::run_command`, `match/tier1.py`, `match/tier3.py`, `match/pipeline.py`, the P2-S06 and P1-S06 test worlds read directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model not available. Skipped, nothing written: the phases `rerank` and `tier2`, and plan test T01 (gpu, the full sequence tier0 to tier3).
- Tests in `tests/contract/p2_s08/`: T02 (tier3 with the LLM down; tier1 of a vector type with the embedder down), T03 (re-run of tier1 and tier3 makes 0 model calls; re-run of tier1 rewrites nothing), X01 to X06 (the rules the table does not name). No test needs a real model, so none is marked blocked-owner.
- Questions for the owner or lead (the plan names no surface; all documented at the top of `p2_s08_world.py`):
  1. `std run --db NAME --phase P` runs every `confirmed` binding of the database; a `suggested` binding is not run.
  2. Events: one `phase.start` and one `phase.end` per phase run, `subject_kind = 'binding'`, `subject_id = str(binding_id)`, `payload.phase` (both) and `payload.processed` (int, `phase.end`). A re-run that has nothing to do still records the pair, with `processed` 0. X02 expects `processed` of tier 0 to be the number of distinct values.
  3. Exit 5 is checked for `tier3` (LLM down) and for `tier1` of a vector type (`skill`, embedder down). The message names the model key (equal to the served name): `start <key> on the GPU (90-owner-actions.md §5), then re-run`. The tier-1 vector case needs only the endpoint check, not the vector search (P2-S04 skipped); it is the only test of this step that touches the embedder, and it needs no model.
  4. "Without changing any state" = `value_mapping`, `candidate_set`, `suggestion` and `work_queue` unchanged. Runs and events are not compared.
  5. "0 model calls" = no POST to the endpoint (the `/models` health check is a GET).
  6. Skipped tier: exit 0, a printed line with "skipped" and the entity type (X03). This contradicts the open item F4 of P2-S06 (tier 3 runs when not enabled); the plan text of this step is explicit.
  7. "Queued values first" (carried open item, HANDOFF): X05 expects a value with a `work_queue` row for the phase to be processed first. It does not assert that the queue row is removed afterwards (the plan says nothing).
  8. tier1 for organization needs no endpoint: its `.env` embedder URL is a closed port (X01, X04, T03).
- `P2-S08` is in `tests/pending.txt`; all tests of the step are expected to fail until the implementation (checked in TESTS_FAIL.md).

## Implementer

- Graphs: not used. Done: `src/standard/match/phases.py`, `tier3.py` (queue first, `check_models`, returns count), `cli.py` (`--phase`, `--db`, exit 5); 10 contract tests pass on the server. See `.handoff/P2-S08.impl.md` for the owner items.
