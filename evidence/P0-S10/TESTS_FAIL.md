# P0-S10 tests: failure reasons before the implementation (L3)

Run: `uv run --frozen pytest tests/contract/p0_s10 --runxfail -n 5` on the release
`geonames/2026-10-28` (fetched in the cloud with `std refdata fetch --source geonames`; GeoNames is
reachable, no deferral). Every test first checks its own oracle on the real files (readme column
lists, field counts, the Paris rows, the colloquial counts and excluded-name sample, countryInfo),
which passed; each then fails on the missing loader. Under `verify.sh --cloud --step P0-S10` the five
tests are strict xfail (`P0-S10` in `tests/pending.txt`).

| Test | Failure (exception and message excerpt) | Reason class |
|---|---|---|
| T01 `test_P0_S10_T01_readme_column_lists_match_the_parser` | `AssertionError: no loader for geonames (02 §2: refdata/loaders/geonames.py): stage.LOADER_MODULES is {...}` (after the readme lists matched the plan and every row of both files had 19 and 10 fields) | missing loader module |
| T02 `test_P0_S10_T02_paris_fr_and_paris_us_without_population` | `AssertionError: std refdata load --source geonames --version 2026-10-28 exited 1: error: no loader for geonames in this version` (after the file rows of 2988507 and 4717560 matched) | missing loader |
| T03 `test_P0_S10_T03_excluded_names_absent_and_colloquial_count_equals_file` | `AssertionError: std refdata load --source geonames ... exited 1: error: no loader for geonames in this version` (after the file passes: 1,983,234 excluded rows, 2,000 sampled, 5,171 expected colloquial names) | missing loader |
| T04 `test_P0_S10_T04_every_country_info_row_has_a_country_concept` | `AssertionError: std refdata load --source geonames ... exited 1: error: no loader for geonames in this version` | missing loader; after the implementation it still fails on XK, CS, AN in pycountry (progress.md question 1) |
| T05 `test_P0_S10_T05_geonames_load_peak_rss_below_2_gb` | `AssertionError: std refdata load --source geonames exited 1: error: no loader for geonames in this version` (the RSS wrapper worked: 55,396 KiB recorded for the failing run) | missing loader |
