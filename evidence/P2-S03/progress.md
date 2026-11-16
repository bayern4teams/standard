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

## Implementer

- Graphs: not used (the code is small: `match/tier0.py`, `norm.py`, `refdata/seed.py`, two migration folders, read directly).
- Built: `src/standard/match/tier1.py` (`org_key`, `legal_forms`, `retrieve`, `save_retrieved`), `stdref/0009_translit.sql` (the plan's `0006` name is taken; column `ref.entity_name.translit_name`, partial GIN trigram index `WHERE valid_to IS NULL`), `stdwork/0012_match_policy_view.sql`, `translit_name` filled in `refdata/seed.py::write_names` (the one place names are written; `NAMES_COPY` has the column) and `std refdata seed --backfill-translit` (`seed.py::backfill_translit_batch`, `backfill_translit`; `cli.py::seed_command`), T05 in `[tool.mutmut]`, the `P2-S03` line removed from `tests/pending.txt`, unit tests `tests/unit/test_tier1.py` and `tests/unit/test_match_policy_view.py`.
- Decision 3 (policy view): confirmed on the server before the fix. `tests/unit/test_match_policy_view.py` failed with `UndefinedColumn: column "trgm_threshold" does not exist` (2 failed); 0012 recreates the view with `CREATE OR REPLACE VIEW` (old columns keep their place, the new ones are appended, the grant to std_app stays).
- Choices the plan does not make (decision 5): forms are compared as whole tokens with punctuation removed ("Corp." matches "Corp", "S.A." matches "SA"); at most one form is removed, the longest first, at the end before the start; a name that is only a form keeps all its tokens; a trailing comma or semicolon left by the removal is dropped; the key is never empty. `legal_forms` reads the active `gleif_elf` release and does not look at the form's `status`. A survivor must be an active entity (as in tier 0). `lexical` is the best similarity over all keys searched. `rejected` uses tier 0's `_rejected` (same type, value, binding, context hash, entity version).
- Per search the SQL keeps the best name of each entity and returns 50 entities (so an entity with two matching names does not take two places); the union of up to four searches is resolved, filtered and cut to 50.
- Measured on the server (empty refdb): `test_p2_s03_orgkey.py`, `test_p2_s03_planted.py` and the two new unit files, `--runxfail`, commit d72bfee: `18 passed`. Final check (commit with `pending.txt` emptied), `-n 4 -p no:randomly`: `7 failed, 568 passed in 99.92s`. The 7: P2-S02 T01, T02, T04, T06 (model endpoints not running, as expected) and three tests in `tests/unit/test_refdata_live.py` (`httpx.ConnectError`: the server had no network at that time; they fetch live GLEIF pages; not touched by this step).
- Guards `run_all.sh --cloud`: 8 of 8. ruff check and format, mypy on the changed modules: clean.
- Not run: T01-T04 (`tests/contract/p2_s03/test_p2_s03_real.py`, `refdb_loaded`; a reload was running). The mutation gate (`scripts/verify.sh --cloud --step P2-S03`) was not run: the brief says no local test runs and names no server command for it. On a loaded volume that was seeded before 0009 the new column is NULL until `std refdata seed --backfill-translit` runs; a volume seeded after 0009 has it filled.
- Not done: wiring `retrieve` into `std run` (the plan's step names only the module); no cache of `legal_forms` (one query per organization value; upgrade: cache per run).

## Red team (round 1)

- Graphs: not used (four small files read directly).
- Done: probe script `evidence/P2-S03/redteam/test_rt_p2s03.py` (13 probes), run on server clone B through `srv-test.sh` (tags `rt-p2s03-probe1` to `-probe5`, `rt-p2s03-step`); step tests 22 passed; guards 8 of 8; one read-only probe on the real volume (RT-13); `REDTEAM.md` and `redteam/raw/probes_round1.log` written.
- Result: 23 pass, 3 fail (F1 `&` forms in `org_key`, F2 wrong `Fix:` text for a failing `STD_ADMIN_URL`, F3 contract tests that a wrong implementation passes), 1 limit, 1 owner (`trgm_threshold` range), 2 deferred (mutation gate; seed on the real volume with FIX1).
- Next: round 2 re-checks F1 to F3 only. Open questions for the owner are listed at the end of `REDTEAM.md`.

## Test writer (fix round 1)

- Graphs: not used (the code is small; `tier1.py`, `seed.py`, `cli.py::seed_command`, `0009_translit.sql` read directly).
- Done: `tests/contract/p2_s03/test_p2_s03_round1_planted.py` (X09 F1, X11-X13, X16, X17 F3) and `test_p2_s03_round1_cli.py` (X10 F2, X14, X15 F3). Server run on clone B at `3979c72`: 6 fail (X09 x5, X10), 11 pass; each passing test was failed by a hand-applied mutation in clone B and reverted (see `TESTS_FAIL.md`, "Fix round 1"). Guards `run_all.sh --cloud` 8 of 8.
- `tests/pending.txt` is empty and stays so: adding the step turns the passing tests into strict XPASS.
- Next: the implementer fixes F1 (`org_key` with a lone punctuation sign in a form) and F2 (the `Fix:` text of `seed_command` names `STD_ADMIN_URL`).
- Open question for the lead: X09 `[slash]` asserts that a lone "/" in a form behaves like a lone "&" (the plan says whole tokens; it names no punctuation rule). Drop that case if the owner wants only "&".
