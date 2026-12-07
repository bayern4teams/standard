# P0-S09 progress

## Test writer

Graphs (#164): graphify queried ("gleif ror legal_form loader"): it holds the plan documents only,
no P0-S09 symbols; graft's index has one card, no loader symbols; codebase-memory-mcp not needed.
Raw files read: the P0-S07 and P0-S08 contract tests and helpers (reused), `tests/support/*`, the
`gleif`, `gleif_elf` and `ror` entries of `src/standard/refdata/sources.py`, `gleif_latest` in
`fetch.py`, `stdref/0001_core.sql`, `scripts/mutation_gate.py` (MUTATE.txt rules).

Releases (2026-10-28, `std refdata fetch` into a scratch `STD_DATA_DIR` outside the repository,
named by the git-ignored `.env`): `gleif/2026-10-27 16:00:00`, `gleif_elf/1.6`, `psl/2026-10-28`
and the P0-S07/P0-S08 releases. `ror/2.14` is missing: GitHub answered HTTP 403 through the cloud
proxy (not worked around, B7); the ROR parts fail with `release ror/2.14 missing` (deferred class).
The failed ROR fetch left an empty `releases/ror/2.14/` folder, which `release_dir` accepts as a
release; the two empty scratch folders were removed (`rmdir`), so the missing release is reported
by the locked fixture. A note for the lead: P0-S06 `fetch` leaves an empty version folder behind
when a download fails (not checked whether a test covers it).

Done:

- releases fetched; GLEIF headers, rr relationship types and the ELF header inspected with a
  scratch script (counts only)
- `tests/contract/p0_s09/p0_s09_refdata.py` (GLEIF zip, ELF and ROR readers, SQL), reusing the
  P0-S07 helpers (`fresh_stdref`, `load`, `load_first`, `release_row`)
- `test_p0_s09_organizations.py` T01-T05; `MUTATE.txt` (no module, no M test, question 1);
  `P0-S09` in pending.txt (WIP 808e65c)
- first run, `pytest tests/contract/p0_s09 --runxfail -n 4`: 5 failed; T01 on the empty ROR
  folder (fixed as above), T02, T03 on `no loader for gleif`, T05 on `no loader for gleif_elf`,
  T04 on `/usr/bin/time (GNU time) is not installed` (question 3)

- `bash scripts/verify.sh --cloud --step P0-S09` at 808e65c (after `git fetch origin main`; the
  file is not executable in git, so it runs through `bash`): exit 0; 343 passed, 12 xfailed
  (7 P0-S08, 5 P0-S09), 0 deferred, guards pass, mutation gate "no modules"
- T02 strengthened afterwards (the subsidiary's legal name, from the file, as a `gleif_legal`
  name); re-run with `--runxfail`: 5 failed for the reasons in TESTS_FAIL.md
- TESTS_FAIL.md written; TEST commit. Left uncommitted for the lead (a TEST commit may not
  change them, 60-cloud-run.md §4): `evidence/P0-S09/{verify.json,mutation.json,logs/,
  t01_formats.json}` and the P0-S03/P0-S05 SQL evidence the run rewrote.

Round 1 open questions 1 to 8 were answered by the owner (#203 to #206); 9 stays open (below).
The round-1 list is kept at the end of this section for the record.

### Round 2: owner answers #203 to #206 (2026-10-28)

Graphs (#164): not used this round; the change is confined to the three P0-S09 test files, read in
full, plus the P0-S10 T05 wrapper (`tests/contract/p0_s10/test_p0_s10_geonames.py::RSS_WRAPPER`)
as the model for #204. New machine: no `.env` and no releases; `scripts/cloud_setup.sh` started
Docker, a git-ignored `.env` (from `.env.example`, only `STD_DATA_DIR` set) names a scratch data
dir outside the repository, and `std refdata fetch` got `gleif/2026-10-28 16:00:00`,
`gleif_elf/1.6`, `psl/2026-10-28`; `ror` answered 403 again (not worked around; the empty
`ror/2.14` folder the failed fetch left was removed with `rmdir`).

Done:

- T01 (#203, #206): after the file checks (stop on any difference) it loads GLEIF into a fresh
  stdref and compares the stored status counts with the status rule over the file's
  `Registration.RegistrationStatus`, and the distinct stored name kinds with the name rules over
  the file; then the ROR key checks, ROR status values and name types outside the rule are
  "stop and ask", then ROR is loaded and checked the same way. The evidence now lists the rr
  columns found and the RegistrationStatus counts.
- T04 (#204): GNU time replaced by the wrapper process reporting
  `getrusage(RUSAGE_CHILDREN).ru_maxrss` (as P0-S10 T05); 2,000,000,000 bytes.
- T05 (#206): unchanged (asserts no release status already).
- T06 (M, #205): generated GLEIF (16 LEIs, valid ISO 17442 check digits, every RegistrationStatus,
  every other/translit name type), ROR (9 v2 records, every status and name type) and PSL
  releases; asserts per record concept type, status and the exact (text, kind) name set.
  `MUTATE.txt` lists `loaders/gleif.py`, `loaders/elf.py`, `loaders/ror.py` (02 §2) and
  `P0-S09-T06`.
- `--runxfail`: 6 failed, all on `no loader for gleif` / `no loader for gleif_elf`; pending:
  6 xfailed. TESTS_FAIL.md rewritten. Commits dd7ee6c, 293006f (WIP) and the TEST commit.
- `verify.sh --cloud --step P0-S09` at 293006f: stops at the guards, `check_evidence` fails on
  `evidence/P0-S08/REDTEAM.md` (latest round has no `**Result:**` line). Not a P0-S09 file; a TEST
  commit may not change it. The mutation gate alone fails as expected (`[tool.mutmut]` does not
  select P0-S09-T06; the implementer adds it). Left uncommitted for the lead: the rewritten
  `evidence/P0-S09/{verify.json,logs/guards.log,t01_formats.json,t04_gleif_load_rss.json}`.

Next: nothing; waiting for the lead.

Open questions (owner or lead; A1, nothing chosen silently):

1. **`elf.py` has no M test.** #205 lists the three loaders in `MUTATE.txt`, but T06 generates
   only GLEIF and ROR releases (the plan's text). Unless the implementer's unit tests cover
   `loaders/elf.py`, its mutants are all `no_tests` and the gate fails the 0.75 threshold. Options:
   (a) T06 also generates a small ELF release and checks `ref.legal_form` rows; (b) `MUTATE.txt`
   drops `elf.py`; (c) keep it, the implementer adds unit tests. Recommendation: (a).
2. **ROR names with several `types`.** Real v2 names carry e.g. `["ror_display", "label"]`; the
   plan maps each type to a kind but does not say whether such a name becomes one name per type.
   T06 generates single-type names only; T01 compares distinct kinds, which holds under both
   readings. Recommendation: one name per type, then T06 can generate real multi-type names.
3. **ROR `external_id` form.** "ROR ID" can be `https://ror.org/0abc12345` or `0abc12345`; T06
   accepts both (it strips the prefix). Recommendation: the full URL, as the file has it.
4. **Generated GLEIF columns.** T06's `lei2` CSV has only the plan's columns (in the real order),
   not all 338 of the real file; the `rr` CSV only the three T01 asserts. A loader that demands the
   full header would fail T06. The real `rr` also has `Relationship.RelationshipStatus` (ACTIVE /
   INACTIVE) and period columns; the plan's parent rule does not say whether INACTIVE
   relationships become parents. Recommendation: plan text as is; the parent rule question goes
   to the owner.
5. **Migration number.** The plan names `stdref/0003_legal_form.sql`, but
   `src/standard/migrations/stdref/0003_lookup_read_only.sql` exists (not checked whether the
   runner rejects a second `0003`). For the implementer or the lead.
6. **Load cost** (round-1 question 9): T01 now also loads GLEIF, so T01 to T04 each run a full
   GLEIF load (3,476,696 records) into their own fresh stdref, possibly at the same time under
   `-n auto` in refdb's container (not measured).

Round-1 questions (answered by #203 to #206 except 9):

1. **No M test.** The table marks no test M, and 03 §6 fails a `MUTATE.txt` that lists modules
   but no M test. `MUTATE.txt` lists neither, so the gate passes with "no modules", and the three
   loaders are not mutation-tested. Options: (a) keep it so; (b) the plan adds a generated-release
   M test (e.g. a small GLEIF zip with the status and `gleif_<type>` rules) and the loaders are
   listed; (c) list the loaders now (the gate then fails until (b)). Recommendation: (b).
2. **T01 reads only files** (as P0-S08 question 5). With ROR present it passes before any loader
   exists, which strict xfail turns into a failure (03 §2). In the cloud it fails on
   `release ror/2.14 missing` either way. Options and recommendation as P0-S08 question 5:
   (a) T01 also loads and checks a rule-derived outcome; (b) the owner exempts it. Written as (b),
   the table's literal text; the P0-S08 answer should apply here too.
3. **T04 needs `/usr/bin/time`, which the cloud machine lacks.** T04 then fails for the
   environment, not the missing behaviour (L3), and not in a deferral class of 60-cloud-run.md
   §5, so the step cannot be cloud-accepted. Options: (a) the owner adds GNU `time` to
   `scripts/cloud_setup.sh` (B10; no role on the branch may change it); (b) the plan lets the test
   measure with `resource.getrusage(RUSAGE_CHILDREN).ru_maxrss` around the subprocess (the same
   kernel number GNU time prints); (c) a deferral row for P0-S09-T04. Recommendation: (a).
4. **"2 GB"** is read as 2,000,000,000 bytes (stricter than 2 GiB); GNU time prints KiB, so the
   test compares `kbytes * 1024`. Confirm.
5. **ROR zip layout not checked** (the download is blocked here). The reader takes the one `.json`
   member whose name lacks `schema_v1`; anything else fails naming the members.
6. **GLEIF version folder.** The version is `publish_date` (with a space and colons), so the
   tests use the newest folder under `releases/gleif/` with a `MANIFEST.json`.
7. **rr columns.** The plan names none. T01 asserts the file's `Relationship.RelationshipType`,
   `Relationship.StartNode.NodeID`, `Relationship.EndNode.NodeID` and that
   `IS_DIRECTLY_CONSOLIDATED_BY` occurs (6 types in the 2026-10-27 file, in the evidence). For the
   implementer, no test asserts it: "other types are stored in attributes only" does not say
   which attribute key holds them.
8. **T05** asserts the load exits 0 and the row count; the plan does not say which status the
   `gleif_elf` release ends in, so none is asserted.
9. **Load cost.** T02, T03 and T04 each run a full GLEIF load (3,474,941 records) into their own
   fresh stdref; under `-n auto` they may run at the same time in refdb's 4 GB container (not
   measured). The ROR loader also needs the `psl` release in `STD_DATA_DIR` (offline tldextract,
   02 §1.1); the scratch data dir has it.

## Implementer

Graphs (#164): graphify/graft hold only the plan documents and no loader symbols; raw files read
(`stage.py`, `loaders/__init__.py`, `psl.py`, `isic.py`, `geonames.py` for the streaming pattern).
Reused: `columns`, `csv_dicts`, `LoaderError` helpers, `Parsed.stream`, `norm.registered_domain`.

Done (commits 898c408 and later, WIP IMPL P0-S09):

- `loaders/gleif.py` (streamed lei2 + rr kept in memory by child LEI), `loaders/elf.py`,
  `loaders/ror.py`; registered in `stage.LOADER_MODULES`; `Parsed.legal_forms`; `stdref/0004_legal_form.sql`;
  `stage.insert_legal_forms` re-reads the ELF files at activation (rows are not concepts, so no
  staging table; adding one would change the stage-table lists the unit tests assert).
- Lead defaults applied: legal_form country/lang from ISO code columns, abbreviations merged, ACTV/INAC
  mapped, empty NULL; non-parent rr rows (INACTIVE included) under the plain key `rr_<type>`, a list of
  the other LEIs; parents as `Rel(parent, target_authority=<source>)`.
- `ref.legal_form` has two columns beyond the plan's list: `release_id`, `row_no` (primary key, provenance).
- T06 added to `[tool.mutmut]`.
- Real data fetched on the server into `~/std-run/scratch-data` (outside data/public): gleif 2026-11-08,
  gleif_elf 1.6, ror 2.14 (HTTP 200 from the server), psl copied.

Open (small local choices, A1):

1. Status of a kept rr row (INACTIVE) is not stored, as the locked test requires plain lists. Option:
   a status key per row. Recommendation: leave until a consumer needs it.
2. ROR: first website link only for `domain`; `lei`/`wikidata` = preferred else first of `all`.
3. ELF abbreviation cells are not split on separators (real separator not checked).
4. A relation parent LEI absent from lei2 is kept (dangling parents are not checked for streamed
   releases).

Unit tests (lead request): `tests/unit/test_refdata_stage.py::test_parse_release_runs_the_loader_of_the_source`
and `::test_load_says_how_to_fix_a_bad_request` failed only because the loader list grew by the plan's
new sources `gleif`, `gleif_elf`, `ror` (10-phase-0.md P0-S09). Expected set and the sorted "Fix: use one
of ..." list updated from the plan's source names, not from the code's output (L2); nothing else changed.

Server run (clone ~/std-run/standard, real gleif 2026-11-08, gleif_elf 1.6, ror 2.14 in a scratch data
dir outside data/public): `pytest --runxfail tests/contract/p0_s09`: 6 passed in 914 s (T01-T06,
including the T04 RSS check). `P0-S09` removed from tests/pending.txt. `verify.sh` not run (the lead does).

## Implementer: GLEIF-VERSION fix (lead default, 2026-11-08)

Graphs: not used (a one-function change in `refdata/fetch.py::gleif_latest`; grep and raw read).
GLEIF's `publish_date` is `2026-11-08 00:00:00`; `gleif_latest` now returns only its date part, so the
release folder is `gleif/2026-11-08`. Only GLEIF forms a version from an API value; every other
source uses `today()`, a fixed registry version, or a release tag, so none had the same defect.
Unit test `test_refdata_fetch.py::test_gleif_version_is_the_publish_date_without_the_time` (offline,
httpx MockTransport) failed first on the server (`'2026-11-08 00:00:00' != '2026-11-08'`); the three live
tests in `test_refdata_live.py` now expect the date-only pattern.
Open: GLEIF publishes 3 golden copies per day (setup doc §4.6 table); two fetches on one day with
different content now hit the "release exists with different content" refusal instead of getting a
separate folder. Lead default accepted it; flagging for the owner.
Server (clone ~/std-run/standard-c, scratch data dir outside data/public): `std refdata fetch --source gleif`
gave `gleif/2026-11-08` (2 files, 532,938,792 bytes), `sha256sum -c --strict SHA256SUMS` OK for both,
MANIFEST version `2026-11-08`. `pytest --runxfail tests/contract/p0_s09`: 6 passed in 915 s against a
second data dir (`scratch-data-c`, symlinks, only the new gleif folder), because the test helper
`gleif_version()` takes `sorted(...)[-1]` and `2026-11-08 00:00:00` sorts after `2026-11-08`, so the
first run (6 passed, 921 s) read the OLD folder. The old folder `gleif/2026-11-08 00:00:00` is still in
`scratch-data`, not deleted (the lead asks the owner). Unit tests of refdata fetch and stage: 92 passed.


## Mutation gate rerun 2026-12-05 (RT-ALL-02-style refresh): BLOCKED, environment

Gate runs for this step (`scripts/mutation_gate.py --step P0-S09`, sequential, gate lock respected):

- Deep profile (the RT-ALL-02 mechanism is `pytest_add_cli_args = ["--hypothesis-profile=deep"]` in
  `[tool.mutmut]`, applied temporarily and reverted; there is no env-based selection — the gate
  deliberately strips `PYTEST_*`, P0-S01 harness): three attempts, each killed by the gate's own
  300 s no-progress rule inside `mutmut run`'s `Running stats`. Cause: the `std-test-*` volumes were
  purged after earlier steps and today's migrations (stdref 0011, stdwork 0020) changed
  `refdb_cache_key`, so the `refdb_loaded` fixture reloaded every active release — 38 min of silent
  `std refdata load` (warm probe afterwards: `1 passed in 2296 s`, `~/std-logs/q5-refdb-warm.log`).
  After that the volume is loaded and reusable.
- `ci` profile (pyproject as committed): stats reached `107 passed, 1 error in 67.37s` — error at
  setup of `tests/contract/p1_s07/test_p1_s07_recovery.py::test_P1_S07_T03_1201_values_make_exactly_3_http_calls`:
  `normalization-libpostal:latest: config digest missing is not 673d476e6c91: image changed, ask
  owner (#104)`. The owner-local, never-pull libpostal image (#104) is absent from this machine's
  docker store (last complete stats: `~/std-logs/impl-p3s07-gate.log`, 2026-12-03). `mutmut run`
  exits 1, stats never completes, so no verdict for `gleif.py`/`elf.py`/`ror.py` can be produced here.
  `evidence/P0-S09/mutation.json` was NOT rewritten (a failed run writes nothing); the previous
  evidence stands.

Owner items: restore the #104 libpostal image; after that, keep the loaded
`std-test-refdb-<key>` volume in place (or pre-warm it) before any gate run — purging it makes the
stats phase exceed the 300 s stall rule again. Logs: `~/std-logs/q5-gate-P0-S09*.log`,
`~/std-logs/q5-sel-diag.log`.


## Mutation gate rerun 2026-12-07 (deep profile; remote libpostal #296): BLOCKED, harness — shared stats selection fails under deep

libpostal REMOTE (#296) and the warm `std-test-refdb-357229ba` volume cleared both Dec blockers
(reuse probe `1 passed in 1.53 s`, `~/std-logs/q7-refdb-warm.log`). One gate run with the deep profile
(RT-ALL-02 `pytest_add_cli_args`, applied temporarily, reverted, never committed),
`~/std-logs/q7-gate-P0-S09.log`: killed by the 300 s no-progress rule inside `Running stats` before
any verdict for `refdata/loaders/gleif.py` (run aborts at the first module).

Root cause is the shared `[tool.mutmut] pytest_add_cli_args_test_selection`, not this step: under deep,
stats sits in `tests/contract/p0_s16/test_p0_s16_profile.py::test_P0_S16_T06_json_array_and_delimiter_shares`
(inner Hypothesis function running DB-backed `std profile run` per example, 5000 examples) and fails
the 300 s rule; outside the gate the same selection hard-fails the same test with DeadlineExceeded
(`1 failed, 713 passed in 495 s`, `~/std-logs/q7-sel-deep-diag.log`). Full analysis and owner items:
`evidence/P0-S04/progress.md`, section "Mutation gate rerun 2026-12-07"; stacks in
`~/std-logs/q7-pyspy-T06-evidence.txt`.

`evidence/P0-S09/mutation.json` NOT rewritten (a failed run writes nothing); the previous evidence
stands (`{"modules": [], "reason": "no modules"}` — predates this MUTATE.txt; no verdict for
gleif/elf/ror is producible on the current harness until the owner items land).


## Mutation gate rerun 2026-12-07 (deep profile; T06 pin ca3eb7f): GATE RAN — BELOW THRESHOLD on 2 of 3 modules

The T06 root cause above is fixed (inner `@given` pinned to `@settings(max_examples=200,
deadline=None)`, ci-equivalent; lead decision 2026-12-07). Deep injected as the RT-ALL-02
`pytest_add_cli_args = ["--hypothesis-profile=deep"]` (temporary, reverted, never committed);
`std-test-refdb-357229ba` warm. Full log `~/std-logs/q8-gate-P0-S09.log` (~16 min). First completed
run of this step — `mutation.json` rewritten.

All three modules are non-core (threshold 0.75, #205): `elf.py` kill_rate **0.774 PASS**
(65 killed / 19 survived); `gleif.py` **0.728 FAIL** (241 killed, 79 survived, 11 no-test);
`ror.py` **0.570 FAIL** (110 killed, 83 survived). Survivors concentrate in the record builders:
`x_record` 66/83 of ror, `x_records` 53/79 of gleif (field-mapping rules), `csv_rows` 11 and
`relationships` 8 in gleif, `x_parse` 19 in elf. The M test T06 checks a representative subset of
the field rules; full coverage of the per-record rules lives in the real-release tests T01-T05,
which `MUTATE.txt` deliberately keeps out of the gate selection. Closing the gap is a
test-writer/owner call (widen T06's generated releases, or admit more tests to `MUTATE.txt` — both
LOCKED territory; test-writer open question 1 anticipated exactly this for `elf.py`). No core
survivors, so no SURVIVORS.md is required. `TESTS_FAIL.md` untouched (pre-impl RED record; this run
completed stats and mutmut cleanly, the verdict is a kill-rate result). Stats' evidence sql side
effects reverted before commit; no orphan mutmut children (swept).


## 2026-12-07 test-writer follow-up: gleif/ror record-builder survivors (RT-ALL-02)

Graphs (#164): not used; raw files (`loaders/ror.py`, `loaders/gleif.py`,
`loaders/__init__.py::columns`, the T01-T06 tests, `p0_s09_refdata.py`) plus the rerun
note above and the survivor names in `mutation.json`.

Selection-first, as ordered — result: selection alone cannot close the gap.
- T01-T05 DO exercise parts of the record rules (statuses, name kinds, MSFT pair, ELF rows),
  but they load the REAL releases: every LoaderError arm (missing record keys, status/name
  type outside the plan, zip/csv layout errors, wrong field count, missing `.type` column,
  empty files) never executes there, and per-record attributes (country/domain/lei/wikidata,
  one-name-per-type order, parent-vs-kept rr rules, dedup, successor column) are not compared
  per record at all — exactly where the 79 gleif + 83 ror survivors sit.
- They also cannot enter `[tool.mutmut]` selection: the gate's stats phase dies at its 300 s
  no-progress rule on any node that long (the T06 case, resolved by the ca3eb7f pin), and the
  scratch run of the committed selection under the real releases took T02+T03+T05
  `3 passed in 751.39 s` (`~/std-logs/q9-p0s09-scratch-selection.log`) — 4-6 min per node, and
  mutmut reruns the covering nodes per mutant. (T01 duplicates T03's full GLEIF load; T04 is
  the RSS-limit test, no coverage value — both were left out of the scratch run.)
So the fix is new targeted tests, matching the note above that T01-T05 "deliberately" stay out
of the gate selection.

Done:
- `tests/contract/p0_s09/test_p0_s09_mutants.py` (T90-T95; house pattern of the p0_s03/p0_s16/
  p1_s04 `*_mutants.py`): drive `ror.record/read_json/parse` and `gleif.records/relationships/
  csv_rows/parse/name` IN-PROCESS on releases this file writes itself in the sources' real
  formats (no mocks, 03 §4; no containers, no refdata marker), asserting every per-record rule
  exactly: full `_view` equality per record (names as an ORDERED list, relations, attributes),
  the status arms (active/inactive/withdrawn; ISSUED/RETIRED/MERGED), name-group order (column
  .10 before .2 in the file, names by NUMBER), lang-empty->None, empty-valued/empty-cell skips,
  first-website PSL domain, preferred-vs-first-of-all external ids, parent/child/related,
  ACTIVE-parent vs INACTIVE/other-type rr (kept once per key), successor column present/absent,
  rows/expected counts, BOM, blank lines, directory entries, and every LoaderError text
  (missing key per key, unknown status/name type, one-zip/one-member/one-v2 layout, dict root,
  field count, 0-columns-headed, empty lei2/rr).
- `pytest tests/contract/p0_s09/test_p0_s09_mutants.py -q`: 6 passed in 0.22 s
  (`~/std-logs/q9-p0s09-mutants2.log`).
- Selection: the 6 node ids added to `[tool.mutmut]` in a separate
  `IMPL P0-S09: mutmut selection for the new M tests` commit (a TEST commit may not change
  pyproject; pattern 244944e).
- Scratch selection run of T02/T03/T05 under the real releases: 3 passed; its `save_sql`
  rewrote no tracked evidence (the P0-S09 sql folder files are the pre-existing untracked set).

Not covered by choice: the `norm.PslError` arm of `ror.record` (needs a STD_DATA_DIR without a
psl release — an env state the harness cannot set in-process without monkeypatching) and
`parse_delta` (P3-S02's consumer, has its own tests). Named here so a residual survivor in
those lines is not a surprise.

Next: the P0-S09 deep gate rerun (lead's schedule).

## 2026-12-07 — RT-ALL-02 deep rerun: PASS after the record-builder tests (test-writer + lead)

- Gate (`scripts/mutation_gate.py --step P0-S09`, deep profile, `~/std-logs/q9-gate-P0-S09.log`):
  all three listed loaders pass the step's 0.75 floor — `loaders/ror.py` 0.917 (was 0.570),
  `loaders/gleif.py` 0.864 (was 0.728), `loaders/elf.py` 0.774 (unchanged, already passing).
  `evidence/P0-S09/mutation.json`. The class the previous rerun named — the `x_record`/`x_records`
  per-field rules — is what P0-S09-T90..T95 (test commit e3e9356/6aa2545, selection 47fa76d)
  killed; the six in-process tests run in 0.22 s (`~/std-logs/q9-p0s09-mutants3.log`), inside the
  per-mutant budget, no stall risk (selection-first was tried and recorded above as insufficient).
- Residual survivors (peripheral files: no SURVIVORS.md duty, 03 §6; draft classes): ror keeps
  16 (`x_record` 9, `x_read_json` 7 — string-variant and order-permutation equivalents of the
  mapping rules the T90-T93 tables already pin), gleif keeps 34 + 11 no-tests (`x_records` 20,
  `x_csv_rows`/`x_parse`/`x_relationships` — format-literal variants; the no-tests sit in the
  zip-reading helpers whose real coverage runs through the subprocess release tests of the
  pre-#143 style), elf keeps its 19 `x_parse` equivalents from the first rerun. None reaches the
  floor.
  CORRECTION (2026-12-08, deep rerun below): the blanket "equivalents" label is FALSE for three
  classes — red-team round 2 (REDTEAM.md ## Round 2, rows R2B-01/03/04) hand-executed
  `x_records__mutmut_92`, `x_csv_rows__mutmut_28/_31` and `x_record__mutmut_49/_51` and proved
  real behaviour changes (one name group missing parses green; a quoted CRLF is rewritten to LF;
  `locations[0]` without `geonames_details` raises AttributeError). They survived only because no
  selected test held those input shapes; T96-T98 (test commit 28b9d86) pin them and the rerun
  killed all five plus three same-guard neighbours (`x_records__mutmut_96/_99/_100`) — ror 16 ->
  14 (kill_rate 0.927), gleif 34 -> 28 (kill_rate 0.882), elf 19 unchanged (0.774; no elf mutant
  sits on the pinned paths — the ELF csv CRLF path lives in `loaders/__init__`, not mutated here).
  The remaining
  survivors in `x_parse`/`x_read_json`/`x_relationships` and the ror message class stay true
  equivalents or the R2B-05/R2B-06 message class (row 8, low; `raw.get('id')` -> `raw.get(None)`
  message mutants and the `withdrawn`/`lei`-preferred arms T06 already covers).


## 2026-12-08 red team round 2 (confirmation): T90-T95 attacked, round-1 items closed (RT)

Graphs (#164): not used — the three loaders, `test_p0_s09_mutants.py` and the `mutants/*.spans`
+ mutated sources of the a90d732 gate run were read directly; the mutated file let me decode
every surviving mutant id to its exact semantics (difflib vs `__mutmut_orig`).

Done:
- `tests/contract/p0_s09` + `tests/unit/test_refdata_{stage,loaders}.py` re-run by me (`-n 2`):
  `95 passed in 1509.99s`, 0 skipped — T01/T03 (real ROR) pass now, the round-1 SIGKILL note is
  gone (`~/std-logs/rt2b-P0S09-suite.log`).
- RT-09-01 FIX confirmed live (reproducer + the deferred `test_rt2_p0s09.py`: 3 passed; NUL in
  every stored ELF column and the lone surrogate are `rejected`, outbox stays empty, later loads
  succeed). Its two probe-file artifacts found and fixed IN MY PROBES only: the 3 MB field needs
  `csv.field_size_limit`, and the file re-read must use `read_bytes` (Path.read_text translates
  CRLF) — not loader bugs (`loaders/__init__::read_text` is bytes+decode, faithful).
- `evidence/P0-S09/redteam/test_rt2b_p0s09.py` (6 in-process probes, 12 passed with T90-T95 in
  0.25 s): hand-executed mutant copies of the loader sources prove 3 survivor classes are NOT
  mutation-equivalent: gleif `x_records#92` (and/or guard, a format break parses green),
  `x_csv_rows#28/#31` (newline fidelity: embedded CRLF -> LF in stored values), ror
  `x_record#49/#51` (`locations[0]` without `geonames_details`: AttributeError where the original
  returns the record); ror `#4-#6` lose the record id in the missing-keys message. Each dies to a
  one-line assert in the locked T90-T95 file -> OWNER/lead decision, verdict stays PASS (non-core
  files above floor; kill numbers verified as claims, gate itself DEFERRED — the P0-S12 chain owns
  the box). New low RT2B-07: 128 KB stdlib csv field cap makes a legitimate bigger field unloadable
  (clean `rejected`; misleading "publisher's file is damaged" message).
- `guards`: `scripts/guards/run_all.sh --cloud $(git merge-base origin/main HEAD)` = 8/8 pass
  (`~/std-logs/rt2b-P0S09-guards.log`), disk never below 6.5 G.
- `## Round 2` appended to REDTEAM.md (round 1 kept above it; the `check_evidence` latest-round
  rule only binds at ACCEPT, where the lead must keep the `## Round 2` text the last section... it
  reads the text BEFORE the first `## Round` heading as the latest round — a house problem,
  P1-S03 has the same shape).

Round-1 status: RT-09-01 FIXED; parents-check open (low, unchanged); verify.json STILL stale
(808e65c); ror memory comment unchanged. Nothing further pending for the red team; the
T90-T95 pinning round (4 asserts) is the lead's/test-writer's call.

## 2026-12-08 survivor-class mini-cycle: T96-T98 pins + deep rerun (implementer, lead task)

Graphs (#164): not used — the three REDTEAM R2B rows name their mutants and the probe file
(`redteam/test_rt2b_p0s09.py`) already decodes their semantics; the loaders were read directly.

Done:
- `tests/contract/p0_s09/test_p0_s09_survivors.py` (TEST commit 28b9d86): T96 refuses a lei2
  header missing ONE name group (kills `x_records#92` and the #96/#99/#100 guard neighbours),
  T97 a quoted GLEIF legal name / ELF local name holding an embedded CRLF stays byte-faithful
  (kills `x_csv_rows#28/#31` on the gleif path; the ELF leg is a pin — its csv reader is the
  shared `loaders/__init__`, outside the mutated modules), T98 a ROR first location WITHOUT
  `geonames_details` returns the record with no `country` (kills `x_record#49/#51`; plan rule:
  FIRST location only, so a later location's code is not taken). RED evidence: each pin hand-
  executed against the patched loader copy fails exactly as R2B predicted (`DID NOT RAISE
  LoaderError`; name becomes `'Line1\nLine2'`; `AttributeError: 'NoneType' object has no
  attribute 'get'`) and passes on real src (`~/std-logs/p0s09-r2b-redgreen.log`); GREEN under
  pytest: 3 passed in 0.21 s (`~/std-logs/p0s09-survivors-pytest.log`). The R2B-01/03/04
  behaviors are CORRECT in src already — no loader fix needed; the survivors' wrongness was the
  mutant behavior, unkillable only because no selected test held those input shapes.
- Selection (IMPL commit 8a4c2f1): the three T96-T98 node ids added to `[tool.mutmut]
  pytest_add_cli_args_test_selection`.
- Deep gate rerun (`scripts/mutation_gate.py --step P0-S09`, temporary deep-profile injection
  reverted, volume `std-test-refdb-357229ba` warmed first and KEPT, under flock
  `/tmp/std-heavy-2.lock`, `~/std-logs/q5-gate-P0-S09.log`): PASS — gleif 0.864 -> 0.882 (28
  survivors, was 34), ror 0.917 -> 0.927 (14, was 16), elf 0.774 (19, unchanged — no elf mutant
  on the pinned paths). All five R2B mutants plus three same-guard neighbours killed; the
  CORRECTION note above replaces the blanket "equivalents" claim of the 2026-12-07 section.
  Gate side effects (`evidence/P0-S05/sql/*`, `evidence/full/*`) reverted, not committed.
  Disk stayed at ~8.9 G (floor 5 G).
- Guards: `scripts/guards/run_all.sh --cloud $(git merge-base origin/main HEAD)` = 8/8 pass,
  exit 0 (`~/std-logs/p0s09-survivors-guards.log`).

Open (not mine to close): RT2B-05 (#4-#6, message-only, one clause in the locked T92 kills all
three) and RT2B-07 (128 KB csv cap) stay owner/lead calls, per REDTEAM row 10.
