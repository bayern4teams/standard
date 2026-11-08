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
  (WIP cbfacf2)
- `pytest tests/contract/p0_s10 --runxfail -n 5`: 5 failed, every one on the missing loader after
  its file oracle passed (TESTS_FAIL.md). Fetched the P0-S07 releases and `psl` into the scratch
  data dir so the accepted steps' tests run in `verify.sh`.
- first `verify.sh --cloud --step P0-S10`: `check_no_mocks` failed on T01's
  `importlib.import_module(<non-literal>)`; T01 now imports `standard.refdata.loaders.geonames`
  (the module name of 02 §2) after asserting `stage.LOADER_MODULES["geonames"] == "geonames"`.
- TESTS_FAIL.md written (WIP 6076eb0).
- `bash scripts/verify.sh --cloud --step P0-S10` at 6076eb0 (after `git fetch origin main`): exit 0;
  8 guards pass; 343 passed, 17 xfailed (7 P0-S08, 5 P0-S09, 5 P0-S10), 0 deferred; mutation gate
  "no modules". TEST commit. Left uncommitted for the lead (a TEST commit may not change them,
  60-cloud-run.md §4): `evidence/P0-S10/{verify.json,mutation.json,logs/,t01_columns.json,
  t03_file_counts.json,t05_geonames_load_rss.json}` and the P0-S03/P0-S05 SQL evidence the run
  rewrote.

Owner answers #204, #205, #207-#210 (merged into 10-phase-0.md P0-S10), applied 2026-10-28 by a
fresh test writer (new container: `cloud_setup.sh` exit 0, git-ignored `.env` with a scratchpad
`STD_DATA_DIR`, the 7 P0-S07 releases, `psl` and `geonames/2026-10-28` fetched again; the GeoNames
files changed since the first fetch: 632,311,747 bytes). Graphs: not needed (no GeoNames code; the
changes are in the tests).

Done (answers):

- T01: `COLUMNS` interface confirmed by #209 (no change but the comments).
- T03: the rules in their listed order, first match wins (#208): an empty `alternate name` is
  excluded first (#210), then link/wkdt/post, codes, colloquial. The seeded 2,000-row sample is
  drawn from both kinds of excluded rows; an empty text is always checked. Today's file: 6 empty,
  1,983,254 link/wkdt/post rows; **5,170** rows reach the colloquial rule (the plan's 5,171 was the
  morning file; the test computes its own count, as the plan says).
- T04: withdrawn codes validate in `pycountry.historic_countries` when alpha-3 matches (CS, AN; CS
  has two historic entries, CSK and SCG, so the test looks for any entry with both codes); `XK` is
  the one named exception (#207). The concept checks still apply to every row.
- T05: wrapper with `getrusage(RUSAGE_CHILDREN)` is #204 (comments only).
- T06 (M, new): a generated small release in the real dump format (`write_geonames_release`), every
  rule boundary of the alternate names as a case, a repeated row; exact multiset of (text, kind) per
  concept, concept types, kind totals, and `counts.excluded >= <empty names>` (#210).
  `MUTATE.txt` lists `src/standard/refdata/loaders/geonames.py` and `P0-S10-T06` (#205).
- `pytest tests/contract/p0_s10 --runxfail -n 6`: 6 failed, every one on the missing loader.

- `verify.sh --cloud --step P0-S10` at 3a18b66 (after fetching `onet/31.0` too, which accepted
  P0-S08 T05 needs): guards pass, 359 passed, 36 xfailed (6 P0-S10), 5 deferred (ESCO); the
  mutation gate fails only because `[tool.mutmut]` does not yet select P0-S10-T06 (implementer).
  TESTS_FAIL.md rewritten; TEST commit. Left uncommitted for the lead (a TEST commit may not change
  them): `evidence/P0-S10/{verify.json,logs/,t01_columns.json,t03_file_counts.json,
  t05_geonames_load_rss.json}` and the P0-S03/P0-S05/P0-S16 evidence the run rewrote.

Next: nothing; waiting for the lead's check and questions 10-11.

### Test writer, 2026-11-05: owner decision #259 (answers questions 10 and 11)

Graphs: codebase-memory-mcp hints only (symbol matches for `alternate_kind`); the files were read
directly (two test files, the loader's `alternate_kind` read only).

- Done: `p0_s10_refdata.alternate_kind` gives `geonames_alt_preferred` for both flags (#259); the
  generator keeps both flags and has a new `_CASES` row `("1", "1", "", "")` on the first place; it
  returns `both_flags`. T06 now asserts each both-flags row is one `geonames_alt_preferred` name and
  `counts.excluded == excluded_empty + excluded_isolanguage` exactly (was `>= excluded_empty`).
  Offline oracle check (no containers): seed 698985949, version 2026-03-04, 2 both-flags rows,
  4 empty + 9 link/wkdt/post = 13 expected.
- The test server was down; the lead switched the run to local-only mode (LEAD-RUN §6, #273).
  On this laptop's Docker T06 passes on the current loader (seed 622563926) and fails on two
  temporary, reverted loader breaks (both flags -> short; excluded counting only empty names).
  TESTS_FAIL.md has the dated section; `TEST P0-S10:` commit made.
- Next: nothing for the test writer.

Open questions after the answers (new; A1, nothing chosen silently):

10. **counts.excluded scope.** #210 counts the empty names in `counts.excluded`; the plan does not
    say whether the link/wkdt/post rows are counted there too. T06 asserts only the lower bound
    (`>= empty names`). Options: (a) empty names only; (b) empty plus link/wkdt/post. Then T06
    asserts the exact value. Recommended: (b), since both are "excluded" rows of the same list.
11. **Preferred and short together.** Rows with both `isPreferredName=1` and `isShortName=1` that
    reach the last rule exist in the real file (26 in its first 200,000 rows). The plan gives
    "`geonames_alt_preferred` / `geonames_alt_short` from the flags" with no rule for both. T06
    never generates such a row. Options: (a) preferred wins; (b) short wins; (c) two names. Then T06
    adds the case. Recommended: (a), the first listed.

Earlier open questions (1-9; 1-7 and 9 answered by #204, #205, #207-#210 or need no change):

1. **T04 cannot pass as written.** countryInfo.txt has 252 rows; three ISO codes are not ISO 3166-1
   codes in pycountry 26.2.16: `XK` (Kosovo, user-assigned), `CS` (Serbia and Montenegro) and `AN`
   (Netherlands Antilles), both withdrawn and in `pycountry.historic_countries` (alpha-3 `SCG`,
   `ANT`, equal to the file's ISO3). The other 249 match pycountry in alpha-2 and alpha-3. Written
   literally, T04 lists them and fails after any correct implementation. Options: (a) the plan
   accepts withdrawn codes through `pycountry.historic_countries` (alpha-3 must match) and names
   `XK` as the one user-assigned code; (b) the loader makes no country concept for non-ISO rows
   and T04 checks ISO rows only (contradicts "every row"); (c) keep it failing. Recommended: (a).
2. **T03 colloquial count.** alternateNamesV2 has 5,224 rows with `isColloquial=1`: 32 have
   isolanguage `link`/`wkdt`/`post` (excluded, #125) and 21 `iata`/`icao`/`unlc`/`abbr` (codes);
   1,112 are also `isHistoric=1`. The plan's literal oracle (5,224) contradicts #125. The test
   applies the plan's rules in their listed order (excluded, then codes, then colloquial, then
   historic) and expects 5,171. Options: (a) confirm this reading; (b) codes with the flag become
   `geonames_colloquial` (5,192); (c) the literal 5,224. Recommended: (a). Also: 100 colloquial rows
   repeat the (geonameid, text) of another colloquial row; the test counts rows, so a loader that
   drops duplicate names per concept fails T03. Confirm "one name per row" (recommended) or the
   oracle counts distinct pairs.
3. **T03 "kind derived from link, wkdt or post"** is read as any kind containing `link`, `wkdt`
   or `post` (none of the plan's kinds does). Added: 2,000 of the 1,983,234 excluded rows, drawn
   with the run seed (in `t03_file_counts.json`), must not appear by text among their concept's
   names unless a non-excluded row (name, asciiname, other alternate names, a country's ISO codes)
   gives the same text; a loader that loads them as `geonames_alt` passes the kind count alone.
   Stronger than the table; confirm.
4. **T01 interface.** The plan says "the parser's column lists" without naming them. The test reads
   `standard.refdata.loaders.geonames.COLUMNS`: a dict `{"allCountries": [...],
   "alternateNamesV2": [...]}` of the column names as readme.txt spells them, in file order. Lead:
   confirm or name another attribute (the implementer follows the test).
5. **T05 and GNU time (owner question 6 of P0-S09).** `/usr/bin/time` is missing here. T05 measures
   with a Python wrapper process that runs the load and prints
   `getrusage(RUSAGE_CHILDREN).ru_maxrss` (KiB; the number GNU time reports), i.e. option (b) of
   question 6. It works in the cloud (55,396 KiB recorded for the failing run). If the owner
   chooses (a), T05 changes to `/usr/bin/time -v` like P0-S09 T04. "2 GB" = 2,000,000,000 bytes as
   in P0-S09 (question 8 there).
6. **Load cost and disk (not measured: no loader yet).** T02-T05 each run a full GeoNames load
   (13,483,421 concepts, about 17.3M alternate names besides name and asciiname) into their own fresh stdref, as P0-S09 does, and
   under `-n auto` they may run at the same time. The cloud has about 28 GB free; four concurrent
   loads plus their staging tables may not fit. Options: (a) keep per-test loads and measure once
   the loader exists; (b) one shared load for T02-T04 (needs a fixture design and xdist grouping,
   which the locked `verify.sh` does not select). Recommended: (a), then decide on the number.
7. **Empty alternate names.** 6 rows of alternateNamesV2 have an empty `alternate name` (none
   colloquial). P0-S07 validation rejects a blank name, and the plan gives no rule. Not tested;
   the implementer needs a rule (for example a documented exclusion in `counts.excluded`).
8. **No M test** (as P0-S09 question 7): `MUTATE.txt` lists no module, so the GeoNames loader is not
   mutation-tested.
9. **T02 population** is read as: no attribute key containing `population` and no attribute value
   equal to the file's population. Where the content stores the population is not tested (the
   plan does not say).


## Implementer

Graphs (#164): not used. graphify holds the plan documents only; the code to change (`stage.py`, the
loaders) was read directly after `get_file_outline`/`search_graph` were not needed for a 3-file change.
(No graft/codebase-memory query was made; stated, not hidden.)

Setup: new cloud container; git-ignored `.env` (mode 600) with `STD_DATA_DIR` in the scratchpad;
`std refdata fetch --source geonames` gave `geonames/2026-10-29` (7 files, 632,311,747 bytes; the
test writer's earlier fetch was `2026-10-28` with the same size). Another agent (P0-S11) works in
the same checkout: I stage only my own hunks of `stage.py` and `tests/unit/test_refdata_stage.py`.

Design:

- `stage.Parsed.stream`: a loader whose records do not fit in memory (13.5M features) leaves
  `records` empty and returns a generator; `create_stage` COPYs as it consumes it and
  `check_staged` does the count and duplicate-id checks on the staging table. The other loaders
  and their messages are unchanged (`check_records`, list path).
- `loaders/geonames.py`: `COLUMNS` (checked against the release's `readme.txt` at load time),
  alternate names staged in a temporary SQLite file (not sorted by feature), one record per
  `allCountries` row, `existing()` pre-pass so a hierarchy row naming a missing feature is dropped.

Assumptions (A1; the plan is silent, tests allow both; flagged in the report):

- P0-S10-a: `counts.excluded` counts the empty names and the link/wkdt/post rows (recommended).
- P0-S10-b: preferred and short together: `geonames_alt_preferred` (recommended).
- `population` is not stored (a `ConceptRecord` has no content slot; T02 forbids an attribute).
- Parent without an ADM row: the admin1 feature of `<country>.<admin1 code>`, else the country.

### Implementer, second session (2026-10-29, after the container restart)

Graphs (#164): not used again (the code is in two files, read directly). Setup: `cloud_setup.sh`
exit 0, git-ignored `.env` with `STD_DATA_DIR` in the scratchpad (shared with the P0-S11 agent), the
7 P0-S07 releases, `psl` and `geonames/2026-10-29` fetched.

Done: unit tests and the contract T01 and T06 pass (`--runxfail`; without it T01 XPASSes strict
because P0-S10 is still in pending.txt, as intended until the last commit).

Found: the loader state of 8dd26e1 was never run through T02-T05 to the end (no result in this
file). First attempts failed with `No space left on device` during `COPY stage` (see below).

Full-release attempts (2026-10-29, `geonames/2026-10-29`, 13.5M features), each alone or next to
another agent's `verify.sh` run on the same 28 GB disk:

- T02 alone, 20 GB free at the start: `COPY stage` finished (the stage table grew to about 11 GB, 13
  min); `release.activate` then failed with `DiskFull: could not write to file
  "base/pgsql_tmp/...": No space left on device` (the volume reached about 19 GB). Earlier attempts
  with other loads running failed in `COPY stage` itself.
- Cause 1: `INSERT_VERSIONS_SQL` joins the 11 GB stage table with `ref.external_concept`; a hash or
  merge join spills the stage side to `pgsql_tmp`. Cause 2: the final tables hold the records a
  second time (`external_concept_version.content`, about 10 GB) while the stage still exists.
  One load therefore needs about 25 GB; T02-T05 run it four times at once under `-n auto`, so
  `verify.sh --cloud` cannot pass on this disk (see the open questions).
- Correctness, on a subset of the same release (172,594 features, 521,285 alternate names: the
  countries, the admin1 features, Paris, a 1.2% random sample; sha256 sums and manifest rewritten;
  outside the repository, `STD_DATA_DIR` set for that run only): `pytest tests/contract/p0_s10
  --runxfail -n 4`: 6 passed in 48 s (T01-T06). Not evidence for the step (the plan's tests run on
  the full release); it shows the loader satisfies T02-T05's checks.

### Implementer, third session (2026-10-29)

Same findings from a second run: `tests/unit` 322 passed; one full GeoNames load takes about 25 min
(22 CPU-min) and leaves a 14 GB stdref database (`external_concept_version` 8.5 GB heap,
`external_concept` 1.9 GB), so a single load fits this disk and two at once do not. Seen with 2-3
loads at once: `database or disk is full`, Postgres crash recovery, `No space left on device` in
`COPY stage`. A fetch race between two agents corrupted `isced2011/2011/ISCED11.xml` in the shared
`stddata` (SHA256SUMS mismatch); refetch it if P0-S07 T10 or P0-S08 fail. `P0-S10` stays in
`tests/pending.txt` (removed only in the last commit, after a green verify; I restored the line).
Not done: the full `verify.sh --cloud --step P0-S10`; it cannot pass on this disk (see the second session).

Fourth session (2026-10-29, after the lead's BLOCKED tick; open questions for the owner below):

- Pushed 33f1bd9: `stage.activate_release` sets `enable_hashjoin` and `enable_mergejoin` off for its
  transaction (`SET LOCAL`), so the join of the staging table with `ref.external_concept` is an index
  nested loop. Reason: the T02 run died with `DiskFull ... pgsql_tmp` (a hash/merge join writes the
  11 GB staging table to temp files). Not shown on the full release afterwards (no disk for a full
  load; see question 1). The unit tests (322) and the P0-S07 contract tests pass with it.
- `scripts/verify.sh --cloud --step P0-S10` in a scratch worktree (detached at 33f1bd9 plus a local
  commit that removes the pending line; not pushed) with `STD_DATA_DIR` set to the 172,594-feature
  subset plus copies of the other releases: exit 0; 8 guards pass; 401 passed, 27 xfailed, 5 deferred
  (P0-S08 "release esco/1.2.1 missing"); lint passes; mutation gate: kill_rate 0.809, threshold
  0.75, PASS. 14 min. NOT evidence for the step: P0-S10 T02-T05 ran on the subset. Nothing from this
  run is committed (its evidence stays in the worktree).
- Not done: the last commit (delete the P0-S10 line from tests/pending.txt) and the verify run on
  the real release, because of question 1.

Open questions (owner; A1, none guessed):

1. **Disk.** One full GeoNames load needs about 11 GB (staging table) + 14 GB (final tables) = 25 GB
   at its peak and takes about 25 min; the machine has about 39 GB usable. `verify.sh` runs T02-T05
   at once (`-n auto`, 4 workers), each with its own load. Options: (a) a bigger disk (at least
   4 x 25 GB = 100 GB, or fewer workers); (b) `PYTEST_XDIST_AUTO_NUM_WORKERS=1` for this step (a full
   load per test, about 2 h, 25 GB at a time; `verify.sh` is locked, the variable is the caller's
   choice); (c) a shared load for T02-T04 (test change; the test writer's question 6); (d) a leaner
   design cannot fix it alone: the final tables alone are 14 GB per load, 56 GB for four. Recommended:
   (b) in the cloud, or (a); (c) if the owner accepts a test change.
2. **Assumptions in the loader** (plan silent, tests allow both): `counts.excluded` counts empty and
   link/wkdt/post names (P0-S10-a); a row with preferred and short flags becomes
   `geonames_alt_preferred` (P0-S10-b); a feature without an ADM hierarchy row gets the admin1 feature
   of `<country>.<admin1 code>`, else the country, as parent; `population` is not stored (a
   `ConceptRecord` has no slot for it and T02 forbids an attribute). Confirm or give the rule.

## Red team round 1 fixes (F1, F4, F5; Low)

- F1: `geonames.records` keeps each ADM parent once, in file order. The plan (10-phase-0.md P0-S10)
  says nothing about a hierarchy cycle (A->B, B->A), so none is detected or handled; the real file
  has 0 two-cycles. Not invented (A1).
- F4: `stage.check_staged` no longer compares `written` with `expected` (both from one stream).
  It compares `written` with `SELECT count(*)` of the staging table, which is independent.
- F5: `check_staged` turns `UndefinedTable` (a second load of the same version dropped the stage
  table) into a `LoadError`: "another load of the same version is running. Fix: wait ...".
- Not run on the laptop (server mode). Server run: see the lead's report.
