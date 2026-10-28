# P0-S10 progress

## Test writer

Graphs (#164): graphify queried ("geonames loader"): it holds the plan documents only (P0-S10 and
reference-data-setup §4.8 nodes), no loader symbols; graft and codebase-memory-mcp not needed (no
GeoNames code exists yet). Raw files read: the P0-S07 and P0-S09 contract tests and helpers (P0-S07
helpers reused), `tests/support/*`, the `geonames` entry of `src/standard/refdata/sources.py`,
`stage.py` (`LOADER_MODULES`, `KNOWN_KINDS`).

Release (2026-10-28, `std refdata fetch --source geonames` into a scratch `STD_DATA_DIR` outside the
repository, named by the git-ignored `.env`): `geonames/2026-10-28`, 7 files, 632,308,988 bytes.
GeoNames is reachable from the cloud (HTTP 200, no proxy block).

File facts (the test writer's scratch counts, no values; B6): allCountries 13,483,421 rows, all with
19 fields; alternateNamesV2 19,252,613 rows, all with 10 fields; 1,983,234 rows with isolanguage
`link`/`wkdt`/`post`; 149,283 rows with `iata`/`icao`/`unlc`/`abbr`; no alternate name refers to a
geonameid missing from allCountries; 6 alternate names are empty (none colloquial); countryInfo 252
rows, every geonameid present in allCountries. Flags are `1` or empty (never `0`).

Done:

- release fetched and inspected (counts above)
- `tests/contract/p0_s10/p0_s10_refdata.py` (readme, allCountries, alternateNamesV2 and countryInfo
  readers, SQL), reusing the P0-S07 helpers (`fresh_stdref`, `load_first`, `release_row`)
- `test_p0_s10_geonames.py` T01-T05; `MUTATE.txt` (no module, no M test); `P0-S10` in pending.txt

Next: run `pytest tests/contract/p0_s10 --runxfail`, then `verify.sh --cloud --step P0-S10`,
TESTS_FAIL.md, TEST commit.

Open questions (owner or lead; A1, nothing chosen silently): see below, filled in as found.
