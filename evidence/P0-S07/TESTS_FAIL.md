# P0-S07 test failures before implementation

Step P0-S07 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2). Tests: `tests/contract/p0_s07/test_p0_s07_loaders.py` (T01-T05, real releases), `tests/contract/p0_s07/test_p0_s07_staging.py` (T06-T08, generated cip2020 releases) and `tests/contract/p0_s07/test_p0_s07_crosswalk_events.py` (T09, T10, real releases plus one generated row); shared helpers (a fresh migrated stdref per test, the load call, the test's own SQL, generated CIP releases with `SHA256SUMS` and `MANIFEST.json`) in `tests/contract/p0_s07/p0_s07_refdata.py`.

Releases: the seven of this step that the P0-S06 registry downloads (`isco08`, `isic5`, `isic4`, `naics2022`, `cip2020`, `iscedf2013`, `isced2011`), fetched with `std refdata fetch` on 2026-10-25 into a scratch `STD_DATA_DIR` outside the repository, named by the repository's git-ignored `.env`. The tests request them through the locked `release_dir` (03 §9); a missing one fails with `release <source>/<version> missing`. No test of this step names a NACE file (G-NACE).

Commands, with output in logs outside the repository (#159):

- `bash scripts/verify.sh --cloud --step P0-S07` at `1654374`: exit 1. All guards, lint, the deferral check (0 deferred) and the contract-ran check (40 contract tests) pass. pytest: 257 tests, `240 passed, 17 xfailed`, 0 failed, 0 errors, 0 skipped (seed 293712226). The 17 xfails are the 7 pending P0-S03 tests and the 10 P0-S07 tests below. The mutation gate fails, as expected without the implementation: `mutation_gate: FAIL: pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not select the M tests P0-S07-T06, P0-S07-T07 (03 §6)`. The implementer adds them to `pyproject.toml`, which a `TEST` commit may not change.
- The reasons below come from `uv run --frozen pytest tests/contract/p0_s07 --runxfail`, which gives `10 failed`. Every failure is in the call phase, after the locked fixtures and the test's own fresh stdref (`std db migrate --target stdref`) started without error, and after each test's file oracle passed on the real file (T01-T05, T09).

| Test | Outcome in verify.sh | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S07-T01 | XFAIL | missing command | `AssertionError: std refdata load --source isco08 --version 08-2021 exited 2: std refdata load: not implemented in this version` |
| P0-S07-T02 | XFAIL | missing command | `AssertionError: std refdata load --source isic5 --version 5 exited 2: std refdata load: not implemented in this version` |
| P0-S07-T03 | XFAIL | missing command | `AssertionError: std refdata load --source cip2020 --version 2020 exited 2: std refdata load: not implemented in this version` (after the distinct `Action` values were listed and checked) |
| P0-S07-T04 | XFAIL | missing command | `AssertionError: std refdata load --source iscedf2013 --version 2013-v2.3 exited 2: std refdata load: not implemented in this version` |
| P0-S07-T05 | XFAIL | missing command | `AssertionError: std refdata load --source naics2022 --version 2022 exited 2: std refdata load: not implemented in this version` |
| P0-S07-T06 | XFAIL | missing command | `AssertionError: no ref.authority_release row for the broken release (exit 2): std refdata load: not implemented in this version` |
| P0-S07-T07 | XFAIL | missing command | `AssertionError: load with a wrong SHA256SUMS line did not say 'checksum mismatch': std refdata load: not implemented in this version` (the exit-code assertion before it passes trivially: exit 2 is non-zero) |
| P0-S07-T08 | XFAIL | missing command | `AssertionError: std refdata load --source cip2020 --version 2020-t6bc3b91a exited 2: std refdata load: not implemented in this version` (the first load) |
| P0-S07-T09 | XFAIL | missing command | `AssertionError: std refdata load --source isic4 --version 4 exited 2: std refdata load: not implemented in this version` (the first of the two loads) |
| P0-S07-T10 | XFAIL | missing command | `AssertionError: std refdata load --source isco08 --version 08-2021 exited 2: std refdata load: not implemented in this version` (the first of the seven loads) |

## Positive check in a scratch clone (not committed)

A scratch clone got a plan-literal implementation: `refdata/stage.py` (verify with the P0-S06 `mismatches`, stop on "checksum mismatch"; a `staged` release row; parse; `ref.stage_<release_id>` UNLOGGED with COPY; validate duplicates, parents, blank names and crosswalk resolution into `counts`; `release.validate`; `rejected` with `release.reject` on errors; `validated` with the Phase-3 message when an active release exists; else `release.activate` through the outbox with a handler that inserts concepts, versions and crosswalk rows and sets `active`; drop the staging table), loaders for ISCO-08, ISIC Rev.4/5 (with the isic4_isic5 workbook), CIP 2020, ISCED-F 2013, ISCED 2011 and NAICS 2022 (codes and index only), and the `std refdata load` wiring in `cli.py`. With P0-S07 not pending, `pytest tests/contract/p0_s07` gave `8 passed, 2 failed`:

- T04 fails only at its last assertion, the plan's "stop and ask" on the code pattern: `ISCED-F codes outside the pattern F + 2-4 digits: ['NRP', 'NSP', 'OTH', 'UNK']` (open question 3 in `progress.md`).
- T05 fails by exactly the 25 index rows with code `******`, which the scratch loader cannot attach to a concept: `20373 names of kind naics_index != 20398` (open question 4).

With `MUTANT_UNDER_TEST` set (the in-process CLI of #143), the M tests T06 and T07 gave `2 passed`.

Negative checks there (scratch-only edits), one run of the matching test each:

| Wrong implementation | Failing test and message excerpt |
|---|---|
| ISCO codes without the level width (`1` for `01`) | T01: `613 isco_group concepts != 619 distinct ISCO-08 codes at the four levels` |
| ISIC 2-digit division without its section parent | T02: `62 parents [] != ['K'] (the section letter above it)` |
| CIP title keeps its trailing period | T03: `11.0701 cip_title names ['Computer Science.'] != ['Computer Science']` |
| CIP values keep the `="…"` wrapper | T03: ``std refdata load --source cip2020 --version 2020` exited 1`` |
| ISCED-F combined codes (`_`) loaded | T04: `aggregate codes loaded as concepts: ['F0113_0114', 'F022_023', ...]` |
| no duplicate check | T06: `a release with the duplicate code 24.8504 ended 'active', not 'rejected'` |
| no checksum verification | T07: `load with a wrong SHA256SUMS line exited 0` |
| the second version records `release.activate` (left pending) | T08: `the second load recorded release.activate event(s) [(4, 'release', '2')]` |
| the second version ignores the active release | T08: `the second load did not say 'diff/apply arrives in Phase 3; only first loads are supported now'` |
| unresolved crosswalk codes ignored | T09: `isic5 with the unresolved Rev.4 code 6992 ended 'active', not 'rejected'` |
| no `release.validate` event | T10: `no release.validate event for isco08 (release 1)` |

Open questions on the test design and on where the real files contradict the plan (ISCO layout, CIP `Action` values, the ISCED-F pattern, NAICS cross-reference rows, naics2022 reachability, crosswalks whose other authority is not loaded, NAICS code `0`, ISCED 2011 rules, the kind check before P0-S13, the event subject, NAICS details, G-NACE) are in `progress.md`, "Test writer".
