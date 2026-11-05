# P0-S10 tests: failure reasons before the implementation (L3)

Run: `uv run --frozen pytest tests/contract/p0_s10 --runxfail -n 6` on the release
`geonames/2026-10-28` (fetched again in a fresh cloud container with `std refdata fetch --source
geonames`; GeoNames is reachable, no deferral), after the owner answers #204, #205 and #207-#210.
T01-T05 first check their own oracle on the real files (readme column lists, field counts, the Paris
rows, the rule-order colloquial count and the excluded-name sample, countryInfo), which passed; T06
first writes its generated release. Each then fails on the missing loader. Under
`verify.sh --cloud --step P0-S10` the six tests are strict xfail (`P0-S10` in `tests/pending.txt`).

`bash scripts/verify.sh --cloud --step P0-S10` at 3a18b66 (releases: the 7 P0-S07 ones, `onet/31.0`,
`psl/2026-10-28`, `geonames/2026-10-28`): 8 guards pass; 359 passed, 36 xfailed (the six P0-S10
tests among them, "pending step" in the JUnit XML), 5 failed and all deferred (P0-S08 T01-T04, T06:
`release esco/1.2.1 missing`, Release gated); `check_contract_ran` OK. The mutation gate fails as
expected before the implementation: `pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection
does not select the M tests P0-S10-T06` (the implementer adds it, as in P0-S08 and P0-S09).

| Test | Failure (exception and message excerpt) | Reason class |
|---|---|---|
| T01 `test_P0_S10_T01_readme_column_lists_match_the_parser` | `AssertionError: no loader for geonames (02 §2: refdata/loaders/geonames.py): stage.LOADER_MODULES is {...}` (after the readme lists matched the plan and every row of both files had 19 and 10 fields) | missing loader module (`COLUMNS`, #209) |
| T02 `test_P0_S10_T02_paris_fr_and_paris_us_without_population` | `AssertionError: std refdata load --source geonames --version 2026-10-28 exited 1: error: no loader for geonames in this version` (after the file rows of 2988507 and 4717560 matched) | missing loader |
| T03 `test_P0_S10_T03_excluded_names_absent_and_colloquial_count_equals_file` | `AssertionError: std refdata load --source geonames ... exited 1: error: no loader for geonames in this version` (after the file passes in the rule order of #208/#210: 6 empty and 1,983,254 link/wkdt/post rows excluded, 2,000 sampled, 5,170 rows reach the colloquial rule in today's file) | missing loader |
| T04 `test_P0_S10_T04_every_country_info_row_has_a_country_concept` | `AssertionError: std refdata load --source geonames ... exited 1: error: no loader for geonames in this version` | missing loader (the pycountry check now accepts CS, AN as historic and XK as the named exception, #207) |
| T05 `test_P0_S10_T05_geonames_load_peak_rss_below_2_gb` | `AssertionError: std refdata load --source geonames exited 1: error: no loader for geonames in this version` (the #204 wrapper worked: `MAXRSS_KB=55152` for the failing run) | missing loader |
| T06 `test_P0_S10_T06_generated_release_alternate_name_rules_in_order` | `AssertionError: std refdata load --source geonames --version 2026-07-05 exited 1: error: no loader for geonames in this version` (generated release; version from the run seed) | missing loader (M test, #205) |

## 2026-11-05: T06 after owner decision #259 (local-only mode, #273)

T06 now asserts that a row with both `isPreferredName` and `isShortName` that reaches the last rule
is one `geonames_alt_preferred` name, and that `counts.excluded` equals the empty names plus the
link/wkdt/post rows exactly (it was `>= empty names`). The generator always writes a both-flags row.
Run alone on this laptop's Docker (LEAD-RUN §6), `PYTEST_XDIST_AUTO_NUM_WORKERS=1`, `--runxfail`,
`STD_TEST_SEED=622563926` (4 both-flags rows, 4 empty and 12 link/wkdt/post rows, 16 expected).
The loader of 8dd26e1 already implements #259, so the failures below come from temporary local
edits of `src/standard/refdata/loaders/geonames.py`, each reverted at once and never committed
(`git diff` on the file is empty afterwards).

| Loader | Result (exception and message excerpt) | Reason class |
|---|---|---|
| current (8dd26e1) | `1 passed` | #259 already implemented |
| break A: `alternate_kind` checks `isShortName` before `isPreferredName` | `AssertionError: 4 generated GeoNames concepts differ from the rules ...: [('7412354', 'names', [((..., 'geonames_alt_short'), 1)], [((..., 'geonames_alt_preferred'), 1)]), ...]` | both flags not preferred (#259); caught by the per-concept name check before the explicit both-flags assertion |
| break B: `stage_alternates` counts only empty names in `excluded` | `AssertionError: authority_release.counts.excluded is 4; the release has 4 empty alternate names and 12 link/wkdt/post rows, 16 in all (#210, #259)` | link/wkdt/post rows not counted (#259) |
