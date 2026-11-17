# P3-S01 progress

## Test writer

- Graphs: not used (the surface is read from `src/standard/refdata/{sources,fetch}.py`, `cli.py`, `events.py` and the `tests/contract/p0_s06`, `p2_s09` helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs a model, so none is marked blocked-owner.
- Tests in `tests/contract/p3_s01/`: `test_p3_s01_due.py` (T01 M, X01 schema and action types, X02 never checked is due), `test_p3_s01_run.py` (T02, T03, X03 unchanged source records only a row). Helpers and every surface choice: `p3_s01_world.py`.
- Network: only a local `http.server` thread through the seam `STD_TEST_SOURCE_URL_<CODE>` (guard `check_no_mocks.py` already allows the prefix) and a closed loopback port; no real download.

### Surface choices for the owner (the plan names none of them)

1. `std release daily --dry-run [--now ISO]`: prints `DUE: <source>` per due source, checks nothing, writes nothing, exit 0. `--now` is the "now" of the due rule (T01 needs exact boundaries). The plan has no option for either.
2. Cadence lengths: the plan gives no days for monthly and quarterly. T01 uses exact boundaries for daily (24 h) and weekly (7 d), and for monthly (not due at <= 27 d, due at >= 32 d) and quarterly (not due <= 88 d, due >= 93 d) only ages outside the ambiguous band, so 30 d, 31 d, 4 weeks, 90 d, 91 d, 13 weeks or calendar months all pass.
3. `last_check` is the newest `checked_at` of the source, whatever `changed` says and however many older rows exist. Sources that are not in the plan's table (`soc_isco`, `iscedf2013`, `isced2011`) get a row checked just now in T01 so that their cadence is not tested.
4. A source with no `release_check` row is due (X02). The plan says "now() - last_check >= cadence" and does not cover this.
5. `STD_TEST_SOURCE_URL_<CODE>` (code upper-case) replaces the URL the probe asks: the download page of a manual source, else the first file of the source.
6. ESCO page version: the page text holds `v<digits and dots>` (the test serves `ESCO v1.2.2`); the local version is the newest registered release (`1.2.1`, registered by `std refdata register-manual`). The plan says "a page with a different version string" and nothing about the format. Handoff-02 item (setup §9) per the existing code.
7. `release.manual_needed` event: `payload` holds the source `esco` and the version `1.2.2` (any keys; the test searches the JSON text). Its `event_id` is stored in the `release_check` row (`remote_version` `1.2.2`, `changed` true). `subject_kind`/`subject_id` are not tested.
8. Stdout line exactly: `MANUAL DOWNLOAD NEEDED: esco 1.2.2 — see 90-owner-actions.md §2` (em dash). Exit code 0 for a manual-needed source (only a failed source gives non-zero).
9. Not changed: one `release_check` row (`remote_version` = the remote version, `changed` false, `event_id` NULL), no event, no stdout alert (X03, T03).
10. A failing source is named on a line with `FAIL` (any case) on stdout or stderr; the exit code is non-zero (T03: `isco08` with an override URL on a closed port, `esco` completes).
11. `release_check` column types (X01): `source`, `remote_version` text; `checked_at` timestamptz; `changed` boolean; `event_id` bigint, nullable. The five action types of the plan exist in `work.action_type` (`applies_to_ref` not tested).
12. `MUTATE.txt` lists `src/standard/refdata/sources.py` and `src/standard/release/daily.py` (module name chosen by the test writer; `release/diff.py` is P3-S02's). If the implementer names the daily module differently, the lead must change the locked line.

### Weak spots (told, not fixed)

- T03 (strengthened): `esco` (first in registry order) and `isco08` fail (connection refused), `nace21` (later in registry and alphabetical order, manual source with a registered release 2.1 and a page `NACE v2.2`) must still be checked: stdout line `MANUAL DOWNLOAD NEEDED: nace21 2.2 ...`, one `release.manual_needed` event and a `release_check` row. The NACE page uses the same `<label> v<version>` format as ESCO (choice 6); the local NACE version is the registered `nace21` release `2.1`.
- The plan's migration name `stdwork/0009_release_check.sql` is taken: `0009_write_history.sql` exists and `0013_review.sql` is the newest. The tests do not depend on the file name; the implementer needs the next free number.

## Implementer

- Graphs: not used (the files were small and named by the plan and tests; read directly).
- Done: `stdwork/0014_release_check.sql` (0009 taken, 0013 newest; adds the five action types and `work.release_check`), `release/daily.py` (due rule, check, manual alert, automatic fetch + load, per-source failure), `CADENCE_DAYS` in `refdata/sources.py`, the `STD_TEST_SOURCE_URL_<CODE>` seam and `page_version` in `refdata/fetch.py`, `std release daily [--dry-run] [--now]` in `cli.py`.
- Server run (`--runxfail`): X01, X02, X03, T02, T03 pass; T01 fails at its `--dry-run recorded N decision event(s)` assertion: a fresh work DB holds 12 `policy.change` events from `stdwork/0004` (one per entity type), so `events == 0` can never hold. Rounds 1 to 4 of T01 are unverified until that assertion is fixed by the test writer.
- Guard `check_no_mocks` rejects the f-string `f"STD_TEST_SOURCE_URL_{code}"` (it reads the literal prefix as a seam name that does not match `^STD_TEST_(CRASH|SOURCE_URL)_[A-Z0-9_]+$`). Not worked around (B7); the guard regex needs `([A-Z0-9_]+)?` at the end, or the lead picks another form.
- Owner items: automatic changed source runs fetch + load only (diff, impact, apply, review push are P3-S02 to P3-S04); a probe with no remote version counts as not changed; monthly = 30 d, quarterly = 91 d; a failing source writes no row (due again next run); the page version regex is `v<digits.dots>` for every manual source (ESCO, NACE, BLS page formats are handoff-02 items).

## Test writer, fix round 1

- T01: the `--dry-run wrote no decision event` check compared the count with 0; a fresh work DB holds 12 `policy.change` events (stdwork/0004). It now compares the count before and after the dry run (delta). Other tests: T02, T03 and X03 filter on `action = 'release.manual_needed'` (no baseline), X02 and X01 count nothing; no other baseline mistake.
- Seam `STD_TEST_SOURCE_URL_<CODE>`: kept. The plan (40-phase-3.md P3-S01 T02) names it as "the allowed test seam", `check_no_mocks.py` allows the literal prefix `STD_TEST_SOURCE_URL_*` (ALLOWED_SEAMS and its message), and no per-source URL setting exists in the registry, `.env` or `Settings` that a test could use instead (the registry URLs are constants of `refdata/sources.py`; P0-S06 and P0-S09 tests reach the real URLs or register local files). Redesigning would add a setting to src, an architecture choice (A1) and a change of the plan's contract. The guard flags only the implementer's f-string form `f"STD_TEST_SOURCE_URL_{code}"`; the fix is on the src or guard side (a form with the whole name as a literal), not in the tests.

## Red team, round 1

- Graphs: not used (six small files read directly).
- Done: all attacks of the lead's list; probes in `evidence/P3-S01/redteam/test_rt_p3s01.py`, raw logs in `evidence/P3-S01/redteam/raw/`, result in `REDTEAM.md`. Contract tests re-run on the server: 6 passed.
- Result: 13 pass, 6 fail, 4 limit, 1 owner, 2 deferred. Fix cycle needed for F1 (changed automatic source always raises RuntimeError), F2 (HEAD 4xx/5xx recorded as unchanged check), F3 (failed load masked). OWNER: F5 (first-load activation in the daily job).
