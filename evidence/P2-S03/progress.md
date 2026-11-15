# P2-S03 progress

## Test writer

- Graphs: not used (the existing code is small: `match/tier0.py`, `norm.py`, two migrations, read directly).
- Done: `tests/contract/p2_s03/` (T01-T04 in `test_p2_s03_real.py`, T05 and X01 in `test_p2_s03_orgkey.py`, T06 and X02-X04 in `test_p2_s03_planted.py`, `p2_s03_world.py`, `MUTATE.txt`), `P2-S03` in `tests/pending.txt`, `TESTS_FAIL.md`.
- Names the plan does not fix (documented at the top of `p2_s03_world.py`): `org_key(value, forms)` pure in `standard.match.tier1`; `legal_forms(ref, country)`; `retrieve(ref, work, *, binding, norm_value, context, policy) -> list[{entity_id, name_id, lexical}]` (writes nothing); `save_retrieved(work, value_id, ref_fingerprint, candidates)`.
- Server (empty `refdb`, `--runxfail`): T05, T06, X01-X04 fail for the missing module `standard.match.tier1` (X04: for the missing column `translit_name`); `--collect-only` shows 10 tests, no collection error. T01-T04 (`refdb_loaded`) were only collected: the Phase 1 reload was running on the server. Details in `TESTS_FAIL.md`.
- T05 is M: `MUTATE.txt` lists `src/standard/match/tier1.py` and `P2-S03-T05`; the implementer adds the test to `pyproject.toml` `[tool.mutmut]` as in earlier steps.
- Questions for the lead (recommended answer first):
  1. API (see the top of `p2_s03_world.py`): `org_key(value, forms)` pure, `legal_forms(ref, country)`, `retrieve(...) -> list[dict]` read-only, `save_retrieved(...)`. Recommended: keep.
  2. `work.match_policy` is a view created with `SELECT *` in `0004`; Postgres expands the star at creation, so the view has no `trgm_threshold` column although `0011` adds it to the table. The tests pass `policy={"trgm_threshold": ...}` themselves; the implementer must redefine the view (or read the table) for the pipeline. Not run: read from `0004` and `0011`.
  3. T01 sample: 250 names of vector types and 250 of the other types, trusted, global, current, active entity, `name_type <> 'code'`, at least 5 characters, one substitution, deletion or insertion; seed 20261115 printed. The step says "500 trusted names"; the exclusions of codes and very short names are mine. Recommended: keep (a one-character edit of a 3-character code is another code).
  4. T05: `org_key` strips at most one form, never leaves an empty name, and the tests do not cover punctuation ("Corp." against an ELF abbreviation "Corp"), a name that is only a form, or both a prefix and a suffix. The plan says only "whole tokens at the end or start".
  5. `legal_forms` is assumed to read the active release of `gleif_elf` and to return abbreviations, local name and transliterated name; inactive forms are not tested.
  6. T03 control: "paris" without context must have a candidate outside FR; T03 also asserts that Paris, France (GeoNames 2988507) is among the FR candidates. T04 expects GeoNames 524901 (Moskva) in the loaded GeoNames release.
- Guards: `run_all.sh --cloud` 8 of 8 pass; ruff check and format clean.
