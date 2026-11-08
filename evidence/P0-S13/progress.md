# P0-S13 progress (PROCESS-1: one agent writes the tests, then implements)

Graph use: graphify/graft/codebase-memory were consulted lightly (codebase-memory hits only
confirmed `refdb_loaded` and `concept_type` symbols); the code was read directly from `src/standard`
(`events.py`, `cli.py`, `refdata/stage.py`, the loaders) because the plan names the exact files.

## Test writer (done: see git log)

- Tests: `tests/contract/p0_s13/` (T01 Hypothesis on `refdata/crosswalk.py`; T04-T10 on a loaded
  and seeded "world"; T02/T03 on `refdb_loaded` after `std refdata seed --type occupation`).
- Plan readings the tests fix (to report to the lead): `crosswalk.one_to_one` /
  `crosswalk.chain_attach` as the API; `entity.seed` payload `id_ranges` = inclusive
  `[first, last]` pairs and `counts` = dict of ints; `subject_kind='release'`, `subject_id` =
  release_id; `via` = `crosswalk:<code>` for one hop, `chain:<a>+<b>+...` for more.
- MUTATE.txt lists `crosswalk.py` only (seed.py has no fast M test).
