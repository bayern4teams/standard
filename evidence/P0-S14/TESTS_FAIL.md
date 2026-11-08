# P0-S14 tests: failure reasons before the implementation (L3)

Run on the test server in `~/std-run/standard` at fd1117d (tests only, no `src/` change), with
`uv run pytest -q -p no:randomly --runxfail` (the strict xfail of `tests/pending.txt` removed so that
each real failure is visible): `test_p0_s14_planted.py` (7 errors in 3.6 s) and `test_p0_s14_full.py`
(6 errors in 75 s, on the cached `refdb_loaded` volume). Every test uses a module fixture, so each
fails at setup, once per test, with the same error.

| Test | Fails on | Exception and message excerpt |
|---|---|---|
| P0-S14-T01 | the missing table of the step (migration), before the first run | `ERROR at setup of the full fixture`: `psycopg.errors.UndefinedTable: relation "work.merge_suggestion" does not exist` (`suggestion_counts`, before `std refdata suggest`; the full data had loaded and seeded without error) |
| P0-S14-T03 | the same | the same fixture error |
| P0-S14-T04 | the same | the same |
| P0-S14-T05 | the same | the same |
| P0-S14-T06 | the same | the same |
| whole-rule test (`test_identical_trusted_name_suggestions_equal_the_independent_pair_query`) | the same | the same |
| P0-S14-T02 | the missing command | `AssertionError: `std refdata suggest` exited 2: ... std refdata: error: argument COMMAND: invalid choice: 'suggest' (choose from 'check', 'fetch', 'register-manual', 'load', 'seed', 'status')` (after the planted world was built: entities, names and a Wikidata release inserted without error) |
| the six other planted tests (authorities and trust, open/ordered/event, event counts, Wikidata, D7, no CIP) | the missing command | the same fixture error |

The planted fixture reaches `std refdata suggest` (the planting SQL works); the full fixture stops
earlier, at the count of a table that the step's migration creates. Both are the missing behaviour:
neither is a typo, an import or a fixture bug.
