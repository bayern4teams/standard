# P0-S13 tests: failure reasons before the implementation (L3)

Run on the test server in clone B (`~/std-run/standard-b`) at b8bba93 (tests only, no `src/` change),
with `uv run pytest -q -p no:randomly --runxfail` (the strict xfail of `tests/pending.txt` removed so
that each real failure is visible): `tests/contract/p0_s13/test_p0_s13_crosswalk.py` and
`test_p0_s13_seed.py` (10 failed in 16.7 s), then `test_p0_s13_full.py` on `refdb_loaded` (2 errors
in 27 min; the module fixture runs the seed after the full load of every release, so the
failure is at fixture setup, after the load passed). The world of T04-T10 (real ISCO-08, ISIC
Rev.4/5, NAICS 2022, CIP 2020, ISO 639-3 and generated ESCO, GeoNames, GLEIF, ROR, CPE, linguist,
Wikidata, vocabulary releases) loads and approves without error; each test then fails on the missing
seed.

| Test | Fails on | Exception and message excerpt |
|---|---|---|
| P0-S13-T01 (both functions) | missing `refdata/crosswalk.py` | `ModuleNotFoundError: No module named 'standard.refdata.crosswalk'` on the first explicit example (`raw=set()`, `raw=[set(), set(), set()]`) |
| P0-S13-T02 | missing `std refdata seed` | `ERROR at setup` of the `occupations` fixture: `AssertionError: `std refdata seed --type occupation` exited 2: std refdata seed: not implemented in this version` (after the full load of `refdb_loaded` passed) |
| P0-S13-T03 | missing `std refdata seed` | the same fixture error as T02 |
| P0-S13-T04 | missing `std refdata seed` | `AssertionError: `std refdata seed` exited 2: std refdata seed: not implemented in this version` (`assert_seeded`) |
| P0-S13-T05 | missing `std refdata seed` | the same |
| P0-S13-T06 | missing `std refdata seed` | the same |
| P0-S13-T07 | missing `std refdata seed` | the same |
| P0-S13-T08 | missing `std refdata seed` | the same |
| P0-S13-T09 (chains, from the rows) | missing `std refdata seed` | the same |
| P0-S13-T09 (n:m hop) | missing `std refdata seed` | the same, on the unbroken world, before the broken release is loaded |
| P0-S13-T10 | missing `std refdata seed` | the same |

Not run here: `std events apply` of an `entity.seed` event, because the handler does not exist.

Readings of the plan that the tests fix (open for the lead): `refdata/crosswalk.py` offers
`one_to_one(pairs)` and `chain_attach(hops)`; the payload of `entity.seed` has `id_ranges` (inclusive
`[first, last]` pairs) and `counts` (a dict of integers), with `subject_kind = 'release'` and
`subject_id` = the release ID (#196); `via` is `crosswalk:<code>` for one hop and `chain:<a>+<b>` for
more; T02 and T03 seed with `--type occupation`.
