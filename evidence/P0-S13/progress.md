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

## Implementer (done: seed.py, crosswalk.py, CLI, trust table into seed.py)

- Server run (clone B, `tests/contract/p0_s13`, full data cached): 11 passed, 1 failed (T02).
  Unit tests (`tests/unit/test_refdata_seed.py`, `test_refdata_stage.py`) pass.
- **T02 blocked on a test/plan contradiction.** The ESCO to O*NET file has 14 ESCO-coded 1:1 pairs;
  13 are attached. The 14th is `7215.4` -> `47-3019.00`: ESCO 1.2.1 `occupations_en.csv` has no code
  `7215.4`, so the loader drops the row (counts.unmatched) and no ESCO entity exists to attach to.
  T02 counts pairs in the xlsx whatever their ESCO side. A server-only copy of T02 that counts only
  pairs whose ESCO code is a loaded occupation passes with the rest of T02 (own entities, links in
  both directions), and so does T03. Test not changed (L1); options in the report.
- Open choices taken (ponytail comments or docstrings in seed.py): subtype "per authority" = the
  authority code; attributes copy only concept attributes with an allowed key (no lei/ror/
  geonames_id/iso639_3 derived from external_id); deprecated concept -> entity status
  'deprecated'; a name is stored once per (concept, norm, lang, kind); links to an entity that does
  not exist yet are not repaired by a later run with nothing new; degree for attach is taken from
  stored crosswalk rows, so a row dropped as unmatched cannot raise a degree.
- pending.txt still has P0-S13 (T02 not passing).
