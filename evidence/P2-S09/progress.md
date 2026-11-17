# P2-S09 progress

## Test writer (T01, T02, T03, T04, T06; T05 skipped)

- Graphs: not used (the tests read `tests/contract/p2_s08`, `p2_s10` and `p2_s06` worlds and `src/standard/match/policy.py` directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. T05 (gpu, G-GT, tier-0 + tier-1 baseline on the real calibration split) is SKIPPED: nothing written (C5 text in `p2_s09_world.py`, review date 2026-11-30). T01, T02, T03, T04 and T06 need no real model, so none is marked blocked-owner. T06 uses the fake LLM of `tests/unit/model_server.py` (network boundary, L5).
- Tests in `tests/contract/p2_s09/`: `test_p2_s09_metrics.py` (T01, three tables), `test_p2_s09_run.py` (T02, T03, T06, X01 tier-0 numbers on planted labels, X02 split of a run, X03 report format accepted by `std policy approve`), `test_p2_s09_final.py` (T04).
- Questions for the owner or lead (the plan names no surface; all documented at the top of `p2_s09_world.py`):
  1. Metrics API: `standard.bench.metrics.compute(rows, k_values)` with rows of the `predictions.parquet` columns (listed in the world file); result `{"systems": {system: {recall_at_k {"<k>"}, smallest_k, cap, ece, flip_rate}}, "pairs": {"A|B": {error_correlation, kappa}}}`. `cap` is `{"k","recall"}` or None/absent when a k reaches 0.99. `metrics.json[type]` = this plus `tier0 {precision, coverage}`.
  2. Accuracy metrics use run 0; flips compare run 0 with run 1 (answer entity or match type changes). The T01 table is built so that pooling both runs gives the same numbers.
  3. Tier 1 always runs lexically; empty `embedders`/`rerankers` lists mean the lexical configuration alone (the end-to-end world is an `organization`, not a vector type).
  4. Label versions: checked from the label column `authority_version` against the active `ref.authority_release` of the authority. The plan says "in `run.json`", but `run.json` is written by the benchmark; the ground truth has `manifest.json` (guide 1.3, no schema given), which the tests do not write. Message: `ground truth was labelled against <v>; active is <v>`; exit code only required non-zero.
  5. `run.json`: `git_commit` (HEAD of the repository the app runs from) and `prompts` = `{name: {sha256, text}}`; T06 also requires that the system message the model received appears in some prompt text.
  6. `--final`: forces the test split; the config hash is of the config file content; a second `--final` is refused with non-zero exit and a message containing "final"; events `benchmark.run` (every run) and `benchmark.final` (a final run).
  7. Split files: `splits/<type>.json` with `{"calibration": [...], "test": [...]}` (guide 4.3 gives no schema). Labels are `labels/<type>.parquet` with the guide 5 columns.
  8. Report folder `benchmark/<YYYYMMDD-HHMM>-<name>/`; the benchmark recommends a policy that `std policy approve` accepts (X03 runs it, and compares the new policy row with `recommendation.json`).
- `P2-S09` is in `tests/pending.txt`; every test of the step fails until the implementation (see TESTS_FAIL.md).
