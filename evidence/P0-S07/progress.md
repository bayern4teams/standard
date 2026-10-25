# P0-S07 progress

## Test writer

Graphs (#164): graft (`graft/INDEX.md`, the cards of `refdata/sources.py`, `refdata/fetch.py` and
`tests/support/*`) found the registry, the fetch helpers and the fixtures; graphify's report was
only grepped (it has no P0-S07 symbols); codebase-memory-mcp not needed. Raw files read:
`tests/support/{containers,cli,evidence,gen}.py`, `tests/conftest.py`, the P0-S05 and P0-S06
contract tests, `src/standard/refdata/sources.py`, `register_manual`/`write_release` in
`fetch.py`, the stdref/stdwork migrations, `docker/refdb/init/01-databases.sql.in`.

Real releases: fetched with `std refdata fetch` (P0-S06) into a scratch `STD_DATA_DIR` outside the
repository (isco08, isic5, isic4, cip2020, iscedf2013, isced2011). `naics2022` could not be
fetched: census.gov times out from the cloud (`ReadTimeout`, 2026-10-25).

Done:

- `tests/contract/p0_s07/p0_s07_refdata.py` (fresh migrated stdref per test, load helpers,
  generated CIP releases, SHA256SUMS/MANIFEST writer)
- T01-T05 `test_p0_s07_loaders.py`; `P0-S07` in pending.txt; first run with `--runxfail`: T01-T04
  fail on `std refdata load: not implemented in this version` (exit 2) after their file oracles
  passed on the real files; T05 fails on `release naics2022/2022 missing`

- T06-T08 `test_p0_s07_staging.py` (generated cip2020 releases); `MUTATE.txt` (stage.py and the
  six loaders of 02 §2; T06, T07); first run with `--runxfail`: T06 no release row (load exits 2,
  "not implemented"), T07 no "checksum mismatch", T08 the first load exits 2

- T09-T10 `test_p0_s07_crosswalk_events.py`; first run with `--runxfail`: both fail on the first
  `std refdata load` (exit 2, "not implemented")

Next: a plan-literal implementation in a scratch clone (positive check, wrong implementations),
verify.sh, TESTS_FAIL.md.

Open questions: see the list at the end of this section (filled in as the tests are written).
