# P0-S08 progress

## Test writer

Graphs (#164): graphify queried (it holds the plan documents, no P0-S08 symbols); graft and
codebase-memory-mcp not needed. Raw files read: the P0-S07 contract tests and
`p0_s07_refdata.py` (reused), `tests/support/{containers,evidence,gen}.py`, the `esco` and `onet`
entries of `src/standard/refdata/sources.py`, `register_manual` in `fetch.py`,
`LOADER_MODULES`/`KNOWN_KINDS` in `stage.py`.

Releases: `onet/31.0` and `isco08/08-2021` fetched with `std refdata fetch` on 2026-10-28 into a
scratch `STD_DATA_DIR` outside the repository, named by the git-ignored `.env`. `esco/1.2.1` is
missing (gate G-ESCO, manual download): the ESCO tests fail with `release esco/1.2.1 missing`
(deferred, 60-cloud-run.md §5).

Done:

- helpers `tests/contract/p0_s08/p0_s08_refdata.py` (ESCO and O*NET readers, the test's own
  `norm_value` from the P0-S03 text, generated ESCO release, hard-linked release copies); the
  P0-S07 staging helpers are imported from `contract.p0_s07.p0_s07_refdata` (F5)
- T01-T04, T07 `test_p0_s08_esco.py`; T05, T06 `test_p0_s08_onet.py`; `MUTATE.txt` (loaders
  `esco.py`, `onet.py`; T07); `P0-S08` in pending.txt
- first run, `pytest tests/contract/p0_s08 --runxfail`: 7 failed; T01-T04, T06 on
  `release esco/1.2.1 missing`; T05 on `no loader for onet` after its file oracle passed on the
  real O*NET files; T07 on `no loader for esco` (the column is not named)

Next: dry run of the ESCO-side test code against a generated scratch esco folder (never
committed), verify run, TESTS_FAIL.md.

Open questions: see the list at the end of this section (filled as found).
