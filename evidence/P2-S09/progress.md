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

## Implementer

- Graphs: not used for lookups (graphify and graft folders exist; the code read directly: `match/policy.py`, `tier0.py`, `tier1.py`, `tier3.py`, `phases.py`, `models/client.py`, `events.py`).
- Built `src/standard/bench/{metrics,harness,report}.py` and `std bench run --config FILE [--final]` (`cli.py::bench_command`; `bench report` stays unbuilt). The surface is the test writer's, unchanged (items 1 to 8 above).
- Choices the plan does not make (owner items): (a) tier 3 sees the top k of tier 1, k = the smallest k with recall >= 99%, else the cap k, else the first k of the config; (b) a tier-0 answer exists only for states `resolved` (exact) and `invalid`, other states abstain (precision over decided, coverage = decided / all); (c) recommendation: k as above, `enabled_tiers` [0, 1] plus 3 when a tier-3 model ran, tier-3 model = best run-0 accuracy, tier 2, embedder, reranker, band: none, calibration `{}`; (d) a config that lists embedders, rerankers or tier-2 models is refused (not built); (e) no isotonic calibration or error-per-threshold table (no system gives p(correct)); ECE is computed when a row has a confidence; (f) no resume, GPU snapshot or model load time; (g) a value of a multi-part cell is its own item `<value_id>#<part_index>`; (h) a final-run is refused by the SHA-256 of the config file content, recorded in the payload of `benchmark.final`; (i) `git_commit` is read from `.git`, no subprocess; (j) `tests/unit/test_cli.py` listed `bench run` as unbuilt: it now lists `bench report`; (k) `pyproject.toml` mypy override extended to `pyarrow.*` (same C5 text as `pyarrow`).
- Server runs: `tests/contract/p2_s09` 10 passed; `tests/contract/p2_s10` and `tests/unit` pass except 3 live-network tests of `test_refdata_live.py` (publicsuffix.org ETag changed; unrelated).

## Red team (round 1)

- Graphs: not used (three small files read directly). Probes: `evidence/P2-S09/redteam/test_rt_p2s09_metrics.py`, `test_rt_p2s09_run.py`; raw logs in `evidence/P2-S09/redteam/raw/`; report `evidence/P2-S09/REDTEAM.md`.
- Done: metrics recomputed independently (fractions, scikit-learn, Decimal, own SQL), tamper and approve end to end, final once-only, read-only check by row counts, config/label/path matrices, refdata_live at parent and head.
- Result: 30 pass, 7 fail (F1 k/pool range, F3 label tracebacks, F4 output folder after the run, F5 silent unmappable labels, F7 C5, F8 unknown keys, F10 tier-0 per lang/db), 8 limit, 2 owner (O1 test split reuse and final-report approval, O2 unbuilt plan metrics), 3 deferred (local).
- Next: the lead sends F1, F3, F4, F5, F7, F8, F10 to the implementer; O1 and O2 to the owner. Local ref `refs/rt/p2s09-parent` (c4a261d) was created for the parent-commit test run; it is not a branch.

## Red team (round 2)

- Graphs (E1): not used (the fix diff is 23 lines of `harness.py` + one pyproject comment, read directly).
- Done: byte-level re-check of all seven round-1 FAILs and O1/O2 against the fix `0c30cee` (bench `report.py`/`metrics.py` byte-identical to 36be830; `harness.py` byte-identical to 0c30cee at head); contract suite re-run (13 passed, X04-X06 included); the whole round-1 run-probe file re-run; seven new probes N1-N7 on the fixed region (`redteam/test_rt2_p2s09.py`); guards `run_all.sh --cloud 3bd0067` 8 of 8 exit 0. Raw: `redteam/raw/{contract_suite,rt2_probes,rerun_round1_probes,guards-cloud}.log`.
- Result: PASS 6 (F1 and F7 fixed; N1-N4 pass), FAIL 6 (F3, F4, F5, F10 unchanged; F8 only partly fixed; new low F11: `_is_count` has no upper bound - `k: 1e9` reaches the approvable report, `k: 1e30` runs and only fails at `std policy approve` with the wrong Fix), LIMIT 0, OWNER 3 (O1, O2 carried; O3 new: `pool < k` silently saturates recall, `pool >= k` undecided). Round 2 appended to `REDTEAM.md`.
- Next (lead): F11 goes to the implementer with F3/F4/F5/F8/F10 (all still open lows); O3 with O1/O2 to the owner; the 2026-12-01 C5 review date of F7 has passed - owner action. If F11 is fixed, exact re-check: `pytest -q -p no:randomly -n 0 -s evidence/P2-S09/redteam/test_rt2_p2s09.py::test_rt2_no_upper_bound_and_pool_lt_k`.
