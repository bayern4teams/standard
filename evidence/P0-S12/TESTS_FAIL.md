# P0-S12 tests: failure reasons before the implementation (L3)

Tests updated for the owner answers #214-#225 (T01, T02, T03, T04, T05-T07 approval, T07, new
T08). Run: `uv run pytest tests/contract/p0_s12 --runxfail -n 4` (seed 2424679095) on the TEST
commit's tree (the strict xfail of `tests/pending.txt` removed with `--runxfail` so that each real
failure is visible): 8 failed, each on the missing behaviour after its own Given passed.
Then `bash scripts/verify.sh --cloud --step P0-S12` (seed 1497309678, at 5f45534): 8 guards
pass, lint pass, secrets pass, 359 passed, 39 xfailed (the 8 P0-S12 tests among them), 5 deferred
(P0-S08 T01-T04, T06: `release esco/1.2.1 missing`, "Release gated"), `check_cloud_deferred` and
`check_contract_ran` OK; exit 1 only from the mutation gate: `[tool.mutmut]
pytest_add_cli_args_test_selection` in `pyproject.toml` does not select P0-S12-T03 and T07 (the
implementer adds them; a TEST commit may not change `pyproject.toml`, 60-cloud-run.md §4). T08 is
not M (the table marks it `—`), so `MUTATE.txt` is unchanged.

| Test | Fails on | Exception and message excerpt |
|---|---|---|
| P0-S12-T01 | missing gate in `std refdata fetch --source wikidata` | `AssertionError: `std refdata fetch --source wikidata` did not say 'QLever terms unverified'`; the command says `error: wikidata has no files to download here (reference-data-setup.md §4.11: …, P0-S12)`. The Given (§4.11 has no line `QLever terms: verified <date>, <URL>`, #214) passed |
| P0-S12-T02 | missing queries | `AssertionError: /home/user/standard/queries/wikidata does not exist: P0-S12 puts one `.rq` file per property there (P4652, …, P249)`. Once the queries pass the static check, T02 reads the owner's release and fails in the cloud with `release wikidata/<date> missing` (deferral class "Release gated") |
| P0-S12-T03 | missing loader | `AssertionError: `std refdata load` of a release with one malformed QID (http://www.wikidata.org/entity/Q19992597492 in P856.tsv) exited 1; the rest loads (#220)`: `error: no loader for wikidata in this version` |
| P0-S12-T04 | missing loader | `AssertionError: `std refdata load --source wikidata --version 2026-10-29-ta120c5f6` exited 1: … error: no loader for wikidata in this version` (in `p0_s07_refdata.load_first`) |
| P0-S12-T05 | missing `std vocab load` | `AssertionError: `std vocab load` without any approval did not say 'owner approval missing': std vocab load: not implemented in this version` |
| P0-S12-T06 | missing `std vocab approve` | `AssertionError: `std vocab approve --file list.yaml --actor-type human` exited 2 under a pseudo-terminal: … std vocab: error: argument COMMAND: invalid choice: 'approve' (choose from 'load')`. After it, the owner's file part fails with `G-VOCAB: docs/vocab/seniority-function.yaml missing` (deferral class "Owner gate") |
| P0-S12-T07 | missing `std vocab load` (duplicate id not named) | `AssertionError: `std vocab load` of a file with a duplicate id did not name the id 'job_function-03deda1b' (#224): std vocab load: not implemented in this version` (the non-zero exit holds already, vacuously) |
| P0-S12-T08 | missing loader | `AssertionError: `std refdata load --source wikidata --version 2026-10-29-t9b8d4f03` exited 1: … error: no loader for wikidata in this version` (in `p0_s07_refdata.load_first`) |

The malformed QID, the vocabulary ids and the versions are drawn from the run seed
(`STD_TEST_SEED`, printed in the pytest header), so they differ per run.
