# P0-S12 tests: failure reasons before the implementation (L3)

Run: `uv run pytest tests/contract/p0_s12 --runxfail -n 4` on the TEST commit's tree (the strict
xfail of `tests/pending.txt` removed with `--runxfail` so that each real failure is visible);
then `scripts/verify.sh --cloud --step P0-S12` (seed 565723102, at c0e1f20): 8 guards pass,
343 passed, 28 xfailed (7 of them P0-S12), 0 failed, 0 deferred, `check_contract_ran` OK; exit 1
only from the mutation gate: `[tool.mutmut] pytest_add_cli_args_test_selection` in
`pyproject.toml` does not select P0-S12-T03 and T07 (the implementer adds them; a TEST commit may
not change `pyproject.toml`, 60-cloud-run.md §4).

| Test | Fails on | Exception and message excerpt |
|---|---|---|
| P0-S12-T01 | missing gate in `std refdata fetch --source wikidata` | `AssertionError: `std refdata fetch --source wikidata` did not say 'QLever terms unverified'`; the command says `error: wikidata has no files to download here (reference-data-setup.md §4.11: the Wikidata extract comes from its queries, P0-S12)`. The Given (§4.11 marks the QLever terms UNVERIFIED) passed |
| P0-S12-T02 | missing queries | `AssertionError: /home/user/standard/queries/wikidata does not exist: P0-S12 puts one `.rq` file per property there (P4652, …, P249)`. Once the queries exist, T02 reads the owner's release and fails in the cloud with `release wikidata/<date> missing` (deferral class "Release gated") |
| P0-S12-T03 | missing loader | `AssertionError: the malformed QID 'Q62961579224' (http://www.wikidata.org/entity/Q62961579224 in P1278.tsv) is not reported (exit 1; release row None; …)`; `std refdata load` says `error: no loader for wikidata in this version` |
| P0-S12-T04 | missing loader | `AssertionError: `std refdata load --source wikidata --version 2026-10-28-te5cd0de1` exited 1: … error: no loader for wikidata in this version` (in `p0_s07_refdata.load_first`) |
| P0-S12-T05 | missing `std vocab load` | `AssertionError: `std vocab load` without any approval did not say 'owner approval missing': std vocab load: not implemented in this version` |
| P0-S12-T06 | missing `std vocab approve` | `AssertionError: `std vocab approve --file list.yaml --actor-type human` exited 2 under a pseudo-terminal: … std vocab: error: argument COMMAND: invalid choice: 'approve' (choose from 'load')`. After it, the owner's file part fails with `G-VOCAB: docs/vocab/seniority-function.yaml missing` (deferral class "Owner gate") |
| P0-S12-T07 | missing `std vocab approve` (control) | the duplicate-id file is not loaded (vacuously, nothing is built), then the control approval fails: `AssertionError: `std vocab approve --file unique.yaml --actor-type human` exited 2 under a pseudo-terminal: … invalid choice: 'approve' (choose from 'load')` |

The malformed QID and versions are drawn from the run seed (`STD_TEST_SEED`, printed in the pytest
header), so they differ per run.
