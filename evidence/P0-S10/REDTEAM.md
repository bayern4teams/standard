# P0-S10 red team (round 1)

**Result:** 16 PASS, 4 FAIL, 0 LIMIT, 1 OWNER, 1 DEFERRED. **Verdict: fix needed (small).** The step's six contract tests pass on the real
2026-11-05 release and the loader's counts match my own independent counts of the files. The 4 FAILs are low severity (one data defect
found on the real release, one misleading error, one test gap, one dead check); the OWNER item is a plan/code mismatch (`population`).

Code state: 9a93e64 (server clone `~/std-run/standard`, unchanged). Role: red team, Sonnet round (#160): playbook and step attacks;
the extra attacks A1-A4 below are the only own attacks (hostile input and crash/concurrency, grouped). Graphs (#164): only
codebase-memory-mcp symbol hints; the code is one loader and one diff of `stage.py`, read directly. graphify/graft not used.

## Verify (RT-ALL-01, own run)

`server_verify.sh P0-S10 4` on the test server (4 workers), 06:35-07:16 UTC (41 min):

```
412 passed, 27 xfailed in 2293.03s (0:38:13)
check_contract_ran: OK (79 contract tests passed or deferred)
src/standard/refdata/loaders/geonames.py: kill_rate=0.809 threshold=0.75 PASS
verify.sh: passed; wrote evidence/P0-S10/verify.json   (exit=0; totals passed 413 incl. nested run, failed 0, skipped 0, errors 0)
guards: all 8 pass; stages: contract, guards, lint, mutation, pytest, secrets, full_verify pass
```

Peaks (sampled once a minute, 42 samples, `~/std-logs/P0-S10-server-peaks.log`): RAM used max 6 GB (typically 4-5 GB), minimum free
disk on /home 130 GB (start 164 GB). T05 peak RSS of the load process: 369,836 KB (limit 2,000,000,000 bytes). Per test: T01 17 s,
T02 743 s, T03 810 s, T04 700 s, T05 711 s, T06 1 s.

## Rows

| ID | Attack / check | Result | Raw excerpt |
|---|---|---|---|
| RT-ALL-01 | Re-run `verify.sh --step P0-S10` (server, own run, not the implementer's) | PASS | above; same pass counts as the lead's run (412 vs 411 + the fixed P0-S02 T07), 0 skipped. The server clone is not a fresh `git clone` (worktree_dirty: evidence files only), as the lead ordered |
| RT-ALL-02 | Mutation gate | PASS | kill rate 0.809 >= 0.75; module is non-core (#205), so no SURVIVORS.md is required; 91 survivors in `evidence/P0-S10/mutation.json` (records 23, stage_alternates 20, zip_rows 18, country_info 12, check_readme 11): not judged one by one. Hypothesis `deep` not run: the M test T06 is a seeded generated release, not a Hypothesis test |
| RT-ALL-03 (SQL 1) | Own SQL on a real full load of `geonames/2026-11-05` (test container, scratch test outside the repo): concept count vs allCountries | PASS | `counts {"rows": 13483617, "records": 13483617}`; my own line count of `allCountries.txt`: `allCountries lines 13483617`; `geonames_country 252`, `geonames_feature 13483365` (sum 13,483,617); `external_concept_version` rows 13,483,617 |
| RT-ALL-03 (SQL 2) | Own SQL: name kinds and `counts.excluded` vs my own pass over `alternateNamesV2.txt` (rules in order, #208/#210/#259) | PASS | SQL: `excluded 1983404`; alt 16,418,173; alt_preferred 559,466; alt_short 96,904; colloquial 5,181; historic 40,948; code_abbr 12,512, iata 21,124, icao 13,710, unlc 101,943; ascii/name 13,483,617 each; iso3166_code 504 (= 2 x 252). File pass: `excluded 1983404 empty 6 {'alt': 16418173, 'pref': 559466, 'short': 96904, 'code_unlc': 101943, 'code_iata': 21124, 'historic': 40948, 'code_abbr': 12512, 'colloquial': 5181, 'code_icao': 13710} both 31754`. All equal. 31,754 rows with both flags are inside the 559,466 preferred names (#259) |
| RT-ALL-03 (SQL 3) | Own SQL: parents, blank names, population | PASS (see F1/F2 for the exceptions) | `blank_names 0`; `dangling_parent 0`; `self_parent 0`; `two_cycle 0`; `ascii_empty_feature_kinds 0`; Paris `2988507` parents `["3012874"]` (Ile-de-France ADM1, from the admin1 code; the file has no ADM row for it), attributes `{"admin1":"11","country":"FR","feature_code":"P.PPLC"}`; `4717560` -> `["4736286"]`, `{"admin1":"TX","country":"US","feature_code":"P.PPLA2"}`; no `population` key in any attributes |
| RT-ALL-04 | Read the diff (geonames.py, stage.py streaming path) for stubs, dead code, silent excepts | FAIL (Low) F4 | no TODO/FIXME, no bare `except`; but see F4 (dead count check) |
| RT-ALL-05 | Secrets in the diff and `evidence/P0-S10` | PASS | `check_no_secrets` passes; the only password-like strings are fake literals of P0-S01 unit tests (`sEcr3tPw9`) in junit.xml, already in HEAD; no `.env` value found |
| RT-ALL-06 | Code outside the tested path (`.pth`, hooks, plugins, `[build-system]`, `[tool.uv]`) | PASS | `git diff 3a18b66 HEAD -- pyproject.toml`: only a mypy `yaml` override (P0-S11) and `[tool.mutmut]` test selection (T06 added); no hooks, no build backend change |
| RT-GUARD-05 | A step test that passes without the feature | PASS | `TESTS_FAIL.md`: all six tests failed on "no loader for geonames" before the loader; the mutation gate kills 397 of 491 mutants with T06 + unit tests. Weakness: see F3 (parents, admin1, feature_code are not asserted by any contract test) |
| RT-SEC-02 | `STD_TEST_CRASH_*` hooks inert | PASS | the only hook in `src` is `events.py::CRASH_VAR` (P0-S05); the diff adds none |
| RT-NET-02 | Loader reads files only | PASS | `geonames.py` imports no network module; reads the release folder only |
| RT-RES-01 (T05) | Streaming memory: peak RSS < 2 GB on 13.5M rows | PASS | `max_rss_kbytes 369836` (0.37 GB). Wrapper reads `RUSAGE_CHILDREN` (largest waited descendant), so it includes the `uv` child python. PostgreSQL is not counted (plan: "process memory") |
| STEP-T01..T06 | The six contract tests | PASS | all `pass` in `evidence/P0-S10/logs/junit.xml` (times above). Test check: expected values come from the files or the plan (T03 colloquial 5,181 from the test's own pass; T04 pycountry), assertions are not weaker than 10-phase-0.md P0-S10, no skip, no copied expected value. T02 only checks "no population in attributes" (see F2/F3) |
| STEP-tests | Test quality: assertions weaker than the phase file, hidden skips, expected values from code output | FAIL (Low) F3 | no skip (`skipped 0`), expected values from files/plan, T01-T06 not weaker than the table; but no contract test asserts `parents`, `admin1`, `feature_code`, `iso_alpha3` (`grep` of `tests/contract/p0_s10`: 0 hits), so a wrong parent rule passes (see F3) |
| STEP-disk | `activate_release` with `SET LOCAL enable_hashjoin/enable_mergejoin = off` does not spill the 11 GB staging table (the earlier DiskFull) | PASS | four parallel full loads: min free disk 130 GB; one stdref after load `size 11 GB`; `stage_left []`. Side effect: the two settings apply to the activation of every source, not only GeoNames (perf risk for large later loads, e.g. P0-S12 Wikidata; not a failure) |
| A1 | Hostile hierarchy: 2-cycle, duplicate row, self row, parent not in allCountries, two parents (generated release, scratch test) | FAIL (Low) F1 | load active; `parents`: `"810112": ["6624040","1215280"]`, `"1215280": ["810112","810112","8990609","1579241"]` -> the duplicate row gives the parent twice and the A->B, B->A rows give a cycle; the self row and the unknown parent were dropped. On the real release: `dup_parent 323`, `two_cycle 0`, and the file has 323 repeated ADM pairs (`ADM 334845 distinct 334522 dup_pairs 323`, e.g. `5411363 -> 7173068`) |
| A2 | Hostile values: `x"; DROP TABLE ref.external_concept; --`, backtick, `$$`, backslash, `O'Brien`, RTL override, 3,000 x `é`, emoji, U+2028, `<script>`, `%s %(x)s {0}` as alternate names | PASS | all 10 stored byte-exact (`post: {... true}`), `ref.external_concept` intact, load active. A NUL byte (U+0000) rejects the whole release with a clear message (`unsupported Unicode escape sequence \u0000 cannot be converted to text`, status `rejected`, no stage table left); empty `asciiname` -> `rejected: blank geonames_ascii name of '1215280'`; a whitespace-only alternate name -> `rejected: blank geonames_alt name of '810112'`. All fail loud and name the geonameid; none occurs in the real file |
| A3 | Malformed files: allCountries row with 18 fields mid-file; repeated geonameid; countryInfo names a geonameid missing in allCountries; alternate-name geonameid `abc`; truncated zip; alternate name for a geonameid not in allCountries | PASS | all `status rejected`, `stage_tables []`, messages with a fix: `allCountries.txt has a row with 18 fields, not 19`, `duplicate external_id '2530830' of geonames (2 times)`, `countryInfo.txt names geonameids ['424242424'] that allCountries does not have`, `ValueError: invalid literal for int() ... 'abc'` (wrapped as "cannot read the files"), `BadZipFile`. The last case loads active and silently drops the row (not counted; consistent with the exact `counts.excluded` of #259; the real file has none) |
| A4a | SIGKILL mid-stream (400,008 generated features, kill 6 s after the staging table appeared), then load again | PASS | after kill: release `staged`, `stage_1, stage_1_xw` left; reload: `rc 0, active: 400008 concepts`, `concepts 400008`, one release row, `stage []`. An 11 GB staging table of a killed real load stays until the same version is loaded again (existing P0-S07 design) |
| A4b | Two `std refdata load` of the same version at once (150,008 features) | FAIL (Low) F5 | `rcs [1, 0]`; final state correct (one active release, 150,008 concepts, 150,008 versions, no stage table); the loser prints `... start docker/refdb, run std db migrate, and check STD_REF_URL ... Detail: relation "ref.stage_1" does not exist` |
| F2 | `population` is "stored in the record content only" (10-phase-0.md P0-S10) | OWNER | the loader does not store it: `ConceptRecord` has no content slot (`stage.py::ConceptRecord`), the stored content has no population (SQL: no `population` key). The implementer flagged it as an unanswered assumption (progress.md, owner question 2; #259 answered only P0-S10-a/b). Needs a plan decision (drop the sentence, or add a field to `ConceptRecord`, a P0-S07 model change). T02 passes either way |
| DEFERRED | Live read-only checks on the owner's databases; GPU; libpostal | DEFERRED (local) | not applicable to this step; nothing run on diffbot-pg or zoominfo-ch |

## Findings

- **F1 (Low, FAIL)** `src/standard/refdata/loaders/geonames.py:246` (`records`: `adm.setdefault(child, []).append(parent)`):
  a repeated ADM pair in `hierarchy.zip` stores the parent twice. 323 concepts of the real 2026-11-05 release have a duplicated parent
  (SQL `dup_parent 323`; file: 323 repeated pairs). It will give duplicate parent relations when P0-S13 seeds them. Fix: keep each
  parent once, in file order. A hierarchy cycle (A->B and B->A) is not detected either (0 in the real file; LOW only).
- **F3 (Low, FAIL, tests)** no contract test asserts `parents` (ADM and the admin1/country fallback), `admin1`, `feature_code`, or
  `iso_alpha3` (grep of `tests/contract/p0_s10`: no hit). A loader with wrong parents passes T01-T06; only the implementer's
  `tests/unit/test_refdata_geonames.py::test_a_feature_without_an_adm_row_gets_its_admin1_then_its_country` covers `derived_parent`.
  The plan rules list them; the plan's test table does not. Fix: a TEST commit (for example T02 asserts the Paris parents and
  attributes; T06 asserts parents/attributes of its generated hierarchy), or the owner accepts the gap.
- **F4 (Low, FAIL)** `src/standard/refdata/stage.py:309` (`check_staged`): `parsed.written != parsed.expected` can never fail for GeoNames,
  because the loader sets `parsed.rows = parsed.expected = rows` from the same stream that `create_stage` counts as `written`. The
  check does not compare with an independent count (I did: 13,483,617 = 13,483,617). Dead as a guard; fix: compare with a count that
  does not come from the same loop, or delete it and say so in the docstring.
- **F5 (Low, FAIL)** `src/standard/refdata/stage.py:303` (`check_staged`, new in this step) reads the staging table after the long COPY; a
  second load of the same version drops that table first, and the loser reports a database-connection message instead of "already
  loading, wait" (J11). Data stays correct.
- **F2 (OWNER)** `population` is not stored (row above).
- Notes, no finding: a blank `name`/`asciiname`/whitespace alternate name rejects the whole 13.5M-row release (fail-loud; it first
  appears only after the staging COPY, about 12 minutes in). The temporary SQLite file of the alternate names is in `/tmp` and has no
  free-space check (G2); not measured.

## Not run

Hypothesis `deep` profile; a fresh `git clone` verify (the lead's server clone is used, as ordered); live checks on diffbot-pg and
zoominfo-ch (forbidden). My scratch tests (`~/rt-scratch` on the server, outside the repository) are not committed.
