# Cloud run handoff: the only memory that survives a session

The lead overwrites this file in every `LEAD` and `ACCEPT` commit. A fresh session reads it first, then [60-cloud-run.md](../60-cloud-run.md). Git is the memory; a session's context is not.

**Lock:** none · **Autonomy:** unattended-through-phase-3 · **Last heartbeat:** 2026-10-28T08:59:27Z

Lock protocol: a session sets `Lock: <ISO time>`, pushes it, and refreshes it in every commit; a lock older than 75 minutes is stale. `Autonomy` is `off`, `dryrun` (a tick only records what works, [SUPERVISOR.md](SUPERVISOR.md) step 1b) or `unattended-through-phase-3`. Only the owner changes it.

**Branch:** `impl/phases-0-3` · **Current phase:** 0 (P0-S01, P0-S02 accepted, P0-S02 follow-ups done; P0-S04, P0-S05, P0-S06 accepted, owner-review cleared (#179-#186); P0-S03 and P0-S07 in progress after the owner answers #175-#178 and #187-#198) · **Argilla in cloud:** yes (P0-S02: T07 passed in the lead's and the red team's `verify.sh --cloud` runs; #133)

## Steps

States (60-cloud-run.md §6): `todo` · `in-progress` · `cloud-accepted` · `cloud-accepted, deferred` · `cloud-accepted, owner-review` (#154) · `blocked-owner`.

| step | title | state | last commit | lead verdict |
|---|---|---|---|---|
| P2-S01 | Schema | todo | | |
| P2-S02 | Model client, System-One adapter, retries, queue (D28, models.md §7, #66, #107) | todo | | |
| P2-S03 | Tier 1 lexical retrieval (S1, D32, #88) | todo | | |
| P2-S04 | Embedding index and vector retrieval (D32, #89) | todo | | |
| P2-S05 | Reranking and the k cut (D25, #61) | todo | | |
| P2-S06 | Tier 2 and tier 3 (D25, D26, D27, #59, #60, #62, #63) | todo | | |
| P2-S07 | Review queue, bulk confirm, alias growth, new entities, relation suggestions (D29, #8, #15, #70, #114, #120, #129) | todo | | |
| P2-S08 | Phase commands and orchestration (#130) | todo | | |
| P2-S09 | Benchmark harness (D30, #75–#87; ground-truth-guide.md §8) | todo | | |
| P2-S10 | Owner approval → policy (D30a, #86) | todo | | |
| P2-S11 | Phase-2 exit (X2.1, X2.2) | todo | | |
| P1-S01 | Schema (migration `stdwork/0003_bindings_values.sql`) | todo | | |
| P1-S02 | Distinct-value streaming and multi-value splitting (D9, D12, D15) | todo | | |
| P1-S03 | Column-type detection and confirmation (D8, #27) | todo | | |
| P1-S04 | Write modes and column actions (D16, D19, #47, #128) | todo | | |
| P1-S05 | Tier-0 matcher (D25, D26, D11, #8, #9, #11, #12, #13, #115, #120, #121) | todo | | |
| P1-S06 | `std run` with tier 0 and mapping history (X1.1) | todo | | |
| P1-S07 | Invalid values and recovery suggestions (D10, #28, #121) | todo | | |
| P1-S08 | DDL scripts and own DDL (D14, D15, D19, #37, #117, #119, #126) | todo | | |
| P1-S09 | PostgreSQL chunked write-back (D14, D15, D18 basis, #31, #119) | todo | | |
| P1-S10 | Undo (X1.2) | todo | | |
| P1-S11 | In-place correction (D16, D17, #33, #35, #42–#45, #128) | todo | | |
| P1-S12 | ClickHouse map refresh (D14, #40, #117, #126) | todo | | |
| P1-S13 | Argilla adapter, hardening, XSS attack (#70, #80, #105) | todo | | |
| P1-S14 | 5% audit, Clopper-Pearson, pause and resume (D5, D29, #68, #69, #118, #127) | todo | | |
| P1-S15 | Phase-1 exit and read-only acceptance | todo | | |
| P3-S01 | Daily check job (D23, #52, #53) | todo | | |
| P3-S02 | Release diff (D23, #17) | todo | | |
| P3-S03 | Impact analysis (D23, #17) | todo | | |
| P3-S04 | Apply (X3.1) | todo | | |
| P3-S05 | Merges (D33, #18) | todo | | |
| P3-S06 | Splits (D33, #18) | todo | | |
| P3-S07 | Propagation (D18, #41) and point in time (D33, #19) | todo | | |
| P3-S08 | Nightly orphan check (D20a) | todo | | |
| P3-S09 | Backups and restore test (D20a, #122) | todo | | |
| P3-S10 | Phase-3 exit | todo | | |
| P0-S01 | Repository bootstrap, test harness, guards, CI | cloud-accepted, deferred | fec40ba | TEST fec40ba applied #152 (check_evidence reads FAIL verdicts of the latest round) and #158 (WIP REDTEAM prefix, progress.md). Lead re-ran `verify.sh --cloud --step P0-S01` on fec40ba: exit 0, 8 guards pass, 81 passed 0 skipped, kill_rate 1.0; lead checked `fail_verdicts`: none on round 12 or on a report naming FAIL in legend, prose and an older round; found on a FAIL cell and on a missing Result line. Red-team round 12: 29 PASS, 0 FAIL, 1 LIMIT, 1 DEFERRED (local). Deferred: T11 (`full_verify`, LOCAL_VERIFY.md). Rounds 1-11 in `evidence/P0-S01/redteam/rounds.md`; lead notes and guard limits in `cloud/HANDOFF_ARCHIVE.md` (#155) |
| P0-S02 | Docker services | cloud-accepted, deferred | 4bab5d7 | Follow-ups #172/#173: TEST ce852ed adds T08 (static compose check; lead read it: one assertion per setting, refdb `environment:` read with `--no-interpolate` because `env_file` merges into the interpolated output; TESTS_FAIL.md T08 shows each of 11 single-setting removals failing, naming it); IMPL 4bab5d7 adds the #173 comment. Lead re-ran `verify.sh --cloud --step P0-S02` on 4bab5d7: exit 0, 95 passed, 0 deferred, mutation gate "no modules". Owner-review cleared (questions 22-26 answered, #170-#174). Earlier: red team round 2 6 PASS, 0 FAIL. Deferred: T06 and the libpostal checks (`LOCAL_VERIFY.md`). Lead notes in `cloud/HANDOFF_ARCHIVE.md` |
| P0-S03 | Normalization and identifier quoting | cloud-accepted, owner-review (Own-2) | 569bda6 | TEST fd3bda7; IMPL 83ed7c0..569bda6. Lead re-ran `verify.sh --cloud --step P0-S03` in a detached worktree (2aa60d5 + 6bf16b9 + 569bda6; the head fails only on P0-S07 pending and owner commit 8fe8633): exit 0, kill rate norm.py 1.0, ident.py 1.0. Lead SQL e2c43ab. Red team (Sonnet) round 1 1 FAIL (NUL), fixed; round 2 1 FAIL (test gap), lead fix 569bda6; round 3 2 PASS, 0 FAIL, 1 OWNER (Own-2) |
| P0-S04 | Migration runner and core schemas | cloud-accepted (follow-ups #179, #181, #182) | aa17dd4 | TEST 577da52; IMPL f935260..1d61e86. Lead re-ran `verify.sh --cloud --step P0-S04` on aa17dd4: exit 0, 126 passed, 7 xfailed (P0-S03 pending), 0 deferred, kill rate 0.94 (9 equivalent survivors, `SURVIVORS.md`). Lead SQL on a throwaway refdb after `std db migrate`: as superuser, UPDATE and DELETE on `work.decision_event` fail with "append-only … (design.md D35)", the row stays; a second `active` release of one authority fails on `authority_release_one_active`, a `superseded` one beside it is accepted. Lead read `db/migrate.py`. Red team (Sonnet): round 1 2 FAIL (RT-S04-12, RT-S04-13), fixed; round 2 2 PASS, 0 FAIL, 3 LIMIT, 6 OWNER, 1 DEFERRED (RT-DATA-03b: the other history tables come in later steps). Round 1 in `evidence/P0-S04/redteam/rounds.md`. Red-team scripts are kept as `.py.txt` (ruff lints `.py` files) |
| P0-S05 | Decision events, append-only rules, outbox | cloud-accepted (follow-up #185) | 2c6094f | TEST 69af48d, b5b53a5; IMPL ..4b7a9c1. Lead re-ran `verify.sh --cloud --step P0-S05` on f9fe3df: exit 0, 148 passed, 7 xfailed (P0-S03 pending), 0 deferred, kill rate 0.968 (3 survivors, `SURVIVORS.md`). Lead SQL on a throwaway refdb after `std db migrate`, as `std_app`: `record()` of `alias.add` (applies_to_ref) and `binding.suggest` (not) gives outbox counts 1 and 0; UPDATE and DELETE on `work.decision_event` are denied; `std events apply` with no handler for `alias.add` exits 1, `applied_at` stays NULL, `attempts` 1 then 2, `ref.applied_event` stays empty. Lead read `events.py` and the `std events apply` CLI branch. Red team (Opus): round 1 16 PASS, 2 FAIL (fixed), 1 OWNER; round 2 2 PASS, 0 FAIL, 1 OWNER (RT-S05-ORDER). Lead notes in `cloud/HANDOFF_ARCHIVE.md` |
| P0-S06 | Source registry, fetch, manifest, manual registration | cloud-accepted (question 38 answered, #186: no code change) | acc06e7 | TEST ea765fc; IMPL 869f47d..4228ff2. Lead re-ran `verify.sh --cloud --step P0-S06` on acc06e7: exit 0, 240 passed, 7 xfailed (P0-S03 pending), 0 deferred, kill rate fetch.py 0.846, sources.py 1.0 (non-core, 0.75). Lead SQL on the refdb fixture after migrate: `ref.authority` holds exactly the 24 plan codes, ids 1-24, readable as `std_app`. Lead ran a real `std refdata fetch --source psl`: `sha256sum -c --strict` OK, MANIFEST `bytes` = file size; a second fetch "already present" exit 0; one corrupted byte → "different content" exit 1. Lead read `refdata/fetch.py`. Red team (Sonnet): round 1 3 FAIL (S06-01 version path traversal, S06-03 reserved names, S06-04 empty SHA256SUMS counted as present; lead reproduced S06-01 and S06-04), fixed; round 2 9 PASS, 0 FAIL, 3 LIMIT, 1 OWNER (question 38), 1 DEFERRED (ror, `LOCAL_VERIFY.md`). Round 1 in `evidence/P0-S06/redteam/rounds.md`; lead notes in `cloud/HANDOFF_ARCHIVE.md` |
| P0-S07 | Staging framework and classification loaders | cloud-accepted, owner-review (C5 mypy overrides, PLAN missing loaders; round 1 5 FAIL fixed, round 2 1 cosmetic FAIL fixed a55e814, round 3 1 PASS) | a55e814 | Lead re-ran `verify.sh --cloud --step P0-S07` on a55e814 with the 7 real releases fetched: exit 0, 57 contract tests passed, 0 deferred, kill rate stage.py 0.945, loaders 1.0. Lead SQL not run this tick (contract T01/T05 compute counts from the files; red team SQL: ISCO 619, NAICS index 20,373). | TEST 337a946..8b61426: T01-T10, all 10 xfail on `std refdata load: not implemented in this version` (exit 2), after each test's own file oracle passed on the real file. `verify.sh --cloud --step P0-S07` (test writer, at 1654374): 240 passed, 17 xfailed, 0 failed, 0 deferred; exit 1 only from the mutation gate (`[tool.mutmut]` does not yet select T06/T07, the implementer's change). Lead read TESTS_FAIL.md and progress.md and accepts the failure reasons. Test writer's scratch plan-literal implementation: 8 of 10 pass; T04 fails on the plan's own "stop and ask" (ISCED-F codes `UNK`, `OTH`, `NSP`, `NRP`; lead re-checked with `xml.etree`: 230 codes, exactly these 4 outside the pattern) and T05 by the 25 `******` index rows. Lead re-checked the CIP `Action` counts (`Moved from` 149, `Moved to` 149, `Deleted` 12). Implementation waits for the answers |
| P0-S08 | ESCO and O*NET loaders | blocked-owner (questions 4-5) | 735338c | TEST 735338c (WIP c537736): T01-T07, all 7 xfail. Lead read TESTS_FAIL.md: T01-T04, T06 fail on `release esco/1.2.1 missing` (release gated, deferred class), T05 and T07 on `no loader`; reasons accepted. `verify.sh --cloud --step P0-S08` (test writer): 343 passed, 7 xfailed, exit 1 only from the mutation gate (implementer adds T07 to `[tool.mutmut]`). Implementation waits for the answers. |
| P0-S09 | Organizations: GLEIF, ELF, ROR | blocked-owner (questions 6-8) | 790e7f0 | TEST 790e7f0 (WIP 808e65c): T01-T05. `verify.sh --cloud --step P0-S09` (test writer, 808e65c): exit 0, 343 passed, 12 xfailed, 0 deferred. Lead read TESTS_FAIL.md: T01 `release ror/2.14 missing` (deferred class; ROR download gets HTTP 403 in the cloud), T02, T03, T05 `no loader` (accepted). **T04 rejected as it stands**: it fails on missing `/usr/bin/time`, not on the missing behaviour (L3); the fix touches locked `scripts/cloud_setup.sh` or the plan, so it is owner question 6. Implementation waits for the answers. |
| P0-S10 | GeoNames | blocked-owner (questions 9-12) | edf60db | TEST edf60db (WIPs cbfacf2, 6076eb0): T01-T05, all 5 xfail on `no loader for geonames`. Lead read TESTS_FAIL.md: each test checks its own file oracle first, then fails on the missing loader; reasons accepted. `verify.sh --cloud --step P0-S10` (test writer, 6076eb0): exit 0, 343 passed, 17 xfailed, 0 deferred. GeoNames is reachable in the cloud (release 2026-10-28, 632 MB). T05 uses `getrusage(RUSAGE_CHILDREN)` (option b of question 6). Implementation waits for the answers. |
| P0-S11 | CPE, linguist, ISO 639-3, PSL | blocked-owner (questions 51-53) | abd48d6 | TEST abd48d6 (WIP f8e5b49): T01-T04, all 4 xfail. Lead read TESTS_FAIL.md: T01-T03 fail on `no loader for <source>`, T04 on missing `norm.registered_domain`, each after its own file oracle passed on the real release (all four releases fetched in the cloud); reasons accepted. `verify.sh --cloud --step P0-S11` (test writer): 343 passed, 21 xfailed, 0 deferred, exit 1 only from the mutation gate (implementer adds T04 to `[tool.mutmut]`). Implementation waits for the answers. |
| P0-S12 | Wikidata extract and vocabulary loader | blocked-owner (questions 54-65 = progress.md questions 1-12) | 89f17df | TEST 89f17df (WIP c0e1f20): T01-T07, all 7 xfail. Lead read TESTS_FAIL.md: T01 no QLever gate (`no files to download here`), T02 no `queries/wikidata`, T03/T04 `no loader for wikidata`, T05 `vocab load` not implemented, T06/T07 `vocab approve` missing; reasons accepted. `verify.sh --cloud --step P0-S12` (test writer): 343 passed, 28 xfailed, 0 deferred, exit 1 only from the mutation gate (implementer adds T03/T07 to `[tool.mutmut]`). Implementation waits for the answers. |
| P0-S13 | Seeding: entities, attach, links, trust (#112–#115, #124, #125) | todo | | |
| P0-S14 | Merge suggestions | todo | | |
| P0-S15 | `public_api` views and `stdref_reader` (D20b) | todo | | |
| P0-S16 | Discovery and profiling (D2, D12, X0.2) | blocked-owner (questions 66-77 = progress.md questions 1-12) | 09f78a4 | TEST 09f78a4 (WIPs 3ac10f0, 4de9882): T01-T07 as 13 functions (T06 PostgreSQL only), all 13 xfail. Lead read TESTS_FAIL.md: each test builds its Given, passes it, then fails at the first `std profile run` (`not implemented in this version`, exit 2); reasons accepted. `verify.sh --cloud --step P0-S16` (test writer, 4de9882): 343 passed, 41 xfailed, 0 deferred, exit 1 only from the mutation gate (implementer adds T06 to `[tool.mutmut]`). Implementation waits for the answers. |
| P0-S17 | Phase-0 exit (X0.1–X0.3) and read-only acceptance | todo | | |

## Next action

Owner decisions #200-#201 (2026-10-28, merged from main): the test passwords committed in `evidence/P0-S04/logs/` and `evidence/full/logs/` (14b2627, ea0b507) are redacted (d4c3544, history kept). Do next, in this order:

1. **P0-S01 follow-up #201** (small): a `TEST P0-S01` commit makes `verify.sh` replace every value in `secrets.txt` with `***` while it copies logs into `evidence/<step>/logs/` (03 §11 step 7) and adds P0-S01 T14 (10-phase-0.md). P0-S01 stays `cloud-accepted, deferred`; the lead re-runs `verify.sh --cloud --step P0-S01` and records it in the P0-S01 row.
2. **New lead rule** (SUPERVISOR.md step 5, #201): never commit `evidence/` files from a verify run whose secret check failed; leave them uncommitted, note it here, treat it as a defect.
3. Retry `verify.sh --cloud` for the P0-S04 and P0-S05 follow-ups when Docker Hub pulls work (tick below).

Earlier tick (no longer the current state): Tick 2026-10-28T08:59:27Z: `cloud_setup.sh` exit 0. Fetched the 7 P0-S07 releases (isco08, isic5, isic4, naics2022, cip2020, iscedf2013, isced2011) into a scratchpad STD_DATA_DIR (outside the repo, `.env` git-ignored; sources fetch with Settings URLs from `.env.example`). `verify.sh --cloud --step P0-S04` failed: Docker cannot pull `pgvector/pgvector@sha256:7a7e9f...` (500 'failed to resolve reference', Docker Hub), so every container test errors NOT DEFERRABLE; also 'a test secret appears in a log or in evidence/' (not investigated). No clean verify.json. Nothing else is open: P0-S08..S16 are blocked-owner. Graph use: none.

Tick 2026-10-28T08:30:42Z: follow-ups #179/#181/#182/#185 done: TEST 71e61c8, d74afce; IMPL c0897ee, 6779ed3, 7259858. Lead re-ran `pytest tests/contract/p0_s04 tests/contract/p0_s05`: 14 passed (own run, not full verify). Implementer's `verify.sh --cloud` for S04/S05: 338 passed, 41 xfailed, 7 failed (all P0-S07 release-missing, STD_DATA_DIR not set; no clean verify.json), mutation gates 0.94 / 0.968. Items 3 of the order is done; P0-S01 #199 done earlier. Next: fetch the 7 releases into STD_DATA_DIR outside the repo, re-run `verify.sh --cloud` for S04/S05, then P0-S08..S15 are blocked-owner (see rows); check owner answers. Graph use: none (lead and implementer used grep).

Tick 2026-10-28T07:25:00Z: `cloud_setup.sh` exit 0, Docker Hub pull works again. `verify.sh --cloud --step P0-S01`: 336 passed, 41 xfailed, 7 failed; all 7 are P0-S07 T01-T05, T09, T10 ("release ... missing (STD_DATA_DIR is not set)": no releases in this fresh container, not a P0-S01 defect; fetch them into STD_DATA_DIR outside the repo before the next verify). check_contract_ran/check_cloud_deferred therefore exit non-zero; not a clean verify.json for P0-S01, not checked again. Item 2 below is already done: the test writer found `TEST P0-S03` 87301b8 (#175-#178) and P0-S03 accepted (31b87c3); only item 3 (P0-S04/P0-S05 follow-ups #179, #181, #182, #185) is open. Next: `TEST P0-S04` follow-up, then `TEST P0-S05`. Graph use: none. Evidence files rewritten by verify runs committed in this LEAD commit.

Tick 2026-10-28T06:00:00Z: P0-S01 guard follow-up #199 done (TEST e52948d, 42669cc). Lead checked: `--cloud` and `--base` with no ref exit 2 with "needs a base commit"; T12 passes. Full `verify.sh --cloud --step P0-S01` NOT re-run: Docker Hub answers 429 Too Many Requests (lead's `docker pull hello-world` and the test writer's T09/T11 runs), so container tests cannot start; not checked, retry next tick. Next: P0-S03 `TEST` (item 2), then P0-S04/P0-S05 follow-ups (item 3). Graph use: none (lead); test writer found no node for the guard. Uncommitted, not discarded (B2): untracked `evidence/full/`.

Tick 2026-10-28T05:30: P0-S16 tests done, step `blocked-owner` on questions 66-77. Next: P0-S01 guard follow-up (item 4 below, `TEST P0-S01` for #199), then P0-S03/P0-S04/P0-S05 follow-up checks (item 2, 3); P0-S13..S15 wait for S08-S12 (all blocked-owner). Graph use this tick: none (lead); the test writer found graphify holds only plan documents. Uncommitted, not discarded (B2): rewritten P0-S03/P0-S05 SQL evidence files; test writer's git-ignored `.env` and the 7 releases in the scratchpad `stddata`.

Tick 2026-10-28T03:52: P0-S12 tests done, step `blocked-owner` on questions 54-65. Next: P0-S13 (check its dependencies), else P0-S14..S15, follow-ups 3 and 4. Graph use this tick: none (lead); the test writer found graphify holds only plan documents. Uncommitted, not discarded (B2): rewritten P0-S03/P0-S05 SQL files, `evidence/P0-S12/logs/`; test writer's `.env` (STD_DATA_DIR) and releases in its container scratch.

Tick 2026-10-28T02:51: P0-S11 tests done, step `blocked-owner` on questions 51-53. Next: P0-S12 (Wikidata gated on handoff 02 terms; vocabulary part), else P0-S13 per dependencies. Uncommitted in the working tree (not committed, not discarded, B2): rewritten P0-S03/P0-S05/P0-S10 evidence files. A never-started test container `e529c41fb11f` (label std.test=1) remains; removing it needs a yes. Graph use this tick: none (lead); the test writer found graphify holds only plan documents.

Tick 2026-10-28T01:51: P0-S10 tests done, step `blocked-owner` on questions 9-12. Next: P0-S11 (CPE, linguist, ISO 639-3, PSL; depends on P0-S07): `TEST P0-S11` by the test writer (Opus); then P0-S12. Uncommitted in the working tree of the test writer's container: rewritten P0-S03/P0-S05 SQL evidence files (not committed, not discarded, B2). Graph use this tick: none (lead); the test writer found graphs empty for GeoNames.

Tick 2026-10-28T01:13: P0-S09 tests done, step `blocked-owner` on questions 6-8. Next: P0-S10 (GeoNames, depends on P0-S07): `TEST P0-S10` by the test writer (Opus); then P0-S11..S12, follow-ups 2-4 below. Graph use this tick: none (lead).

Tick 2026-10-28: P0-S08 tests done, step `blocked-owner` on questions 4-5. Next: P0-S09 (depends on P0-S07 only): `TEST P0-S09` by the test writer (Opus). The test writer left `evidence/P0-S08/verify.json`, `evidence/P0-S08/logs/` and rewritten P0-S03/P0-S05 SQL files uncommitted in the working tree; the next tick may commit the P0-S08 ones in a `LEAD` commit and must not discard the others without a yes (B2). Fresh clones need `git fetch origin main` before the guards (stale `origin/main` fails `check_contract_untouched`). Graph use this tick: none (lead).

The owner answered questions 27-50 on 2026-10-27 (#175-#198, merged from main). The run continues in this order:

1. **P0-S07** is accepted (`ACCEPT P0-S07`). Next: P0-S08 (needs P0-S07), then P0-S09..S15, follow-ups 3 and 4 below, and the P0-S03/P0-S07 owner items. Older note, tick 2026-10-27 20:53: TEST update and IMPL are done (see the row); red team round 1 and P0-S03 round 2 were started; then the lead re-runs `verify.sh --cloud` and accepts. Older text: a `TEST P0-S07` commit applies #189 (T04 names `UNK`, `OTH`, `NSP`, `NRP` as aggregate codes) and #190 (T05 subtracts the 25 `******` rows); the lead checks it. Then the P0-S07 implementer (Sonnet) builds `stage.py` and the loaders from the updated 10-phase-0.md P0-S07 (#187-#197, including #192: deferred crosswalk rows load when the other authority activates). Fetch `naics2022` into `STD_DATA_DIR` before verify (#191). The test writer's earlier releases and `.env` (`STD_DATA_DIR`) were in its container's scratch dir only; a new session fetches them again.
2. **P0-S03** (unblocks S16). A `TEST P0-S03` commit applies #175 (T01 `@example`), #176 and #177 (T04) and #178 (T06); then the implementer.
3. **Follow-ups of accepted steps** (states stay `cloud-accepted`): P0-S04 `TEST`/`IMPL` for #179 (REVOKE on the lookup tables, T05; applied migrations are checksummed, so the REVOKE goes in a new migration file), #181 (T04) and #182 (T06); P0-S05 `TEST`/`IMPL` for #185 (one applier, advisory lock, T06). P0-S06 needs no change (#186: the registry already uses authority codes).
4. **P0-S01 guard follow-up** (#199, small): a `TEST P0-S01` commit makes `check_contract_untouched.sh --cloud` without `<base>` exit 2 with its own "needs a base commit" message (today `shift 2` with one argument fails without shifting and the argument loop never ends) and adds the T12 case (10-phase-0.md P0-S01 T12; 03 §4). P0-S01 stays `cloud-accepted, deferred`; the lead re-runs `verify.sh --cloud --step P0-S01` and records it in the P0-S01 row.

Known guard limits (P0-S04 red team, LIMIT, #150): RT-PRIV-03 a superuser can bypass the append-only trigger with `session_replication_role=replica` or `DISABLE TRIGGER`; RT-S04-14 a migration file containing its own `COMMIT;` is left half applied; RT-S04-15 a NUL byte in a migration file cuts off the SQL the server sees while the whole-file hash is recorded. P0-S06 red team, LIMIT: `register-manual --move` moves a symlink in `--path` itself into the release; a newline in a file name (or a hostile GLEIF API answer) breaks `SHA256SUMS`; a hand-edited release folder (extra file, `SHA256SUMS` deleted or a directory) is not detected or ends in a traceback.

Usage (for #157): tick 18:10 UTC: lead plus 1 test writer (Opus: P0-S06, about 196k tokens) and 1 implementer (Sonnet: P0-S06). Tick 20:10 UTC: lead plus 1 red team (Sonnet: P0-S06 rounds 1-2, about 216k tokens), 1 implementer (Sonnet: P0-S06 fixes, about 86k tokens), 1 test writer (Opus: P0-S07, lost with the session after T01-T10 WIP). Tick 23:10 UTC: lead plus 1 test writer (Opus: P0-S07 continued from progress.md, about 187k tokens, 18 min). Left for the owner: the test writer pulled an unpinned `postgres:16.15-trixie` image by tag while prototyping (no test uses it); removing it needs a yes (B2). Empty folders `/abs/path`, `/abs` in an earlier cloud container (reclaimed). Graph use (#164): the lead used none this tick (read evidence files and the release files only); the agents record theirs in `evidence/<step>/progress.md`.

## Owner questions

201. **P0-S05, #185 scope.** `refdata/stage.py::apply_until_done` (used by `std refdata load`) calls `apply_pending` without the new advisory lock, so order across a load and a concurrent `std events apply` still holds per process only. Options: (a) take the lock there too (recommended); (b) leave as the plan words it. Not blocking.
200. **P0-S04, T04 (#181).** The plan says a plain `TRUNCATE work.decision_event` as `std_admin` fails with "append-only". It cannot: foreign keys from `outbox_state` and `source_db` stop it first. The test checks the plain form fails with any error and `TRUNCATE ... CASCADE` fails with "append-only" (details: `evidence/P0-S04/progress.md` question 6). Options: (a) keep the test and name CASCADE in the plan (recommended); (b) change the schema so the plain form reaches the trigger. Not blocking.
66-77. **P0-S16.** Twelve questions with options and recommendations, each in `evidence/P0-S16/progress.md` (numbers 1-12 there). The plan does not settle 1 (`--db` name case), 2 (what distinct/null/blank count), 4 (where a denied table is reported; extra grants) and 7 (peak RSS via getrusage, as question 6); the others are smaller readings (3, 5, 6, 8-12).

54-65. **P0-S12.** Twelve questions with options and recommendations, each in `evidence/P0-S12/progress.md` (numbers 1-12 there): QLever gate record (1), T02 reads the owner's release (2), file names (3), counts shape (4), label vs alias kind (5), T04 reading (6), malformed QID handling (7), how a test records `vocab.approve` and the missing `std vocab approve` in 02 §4 (8), YAML shape (9), missing `docs/vocab/seniority-function.yaml` / draft path (10), duplicate-id rejection (11), untested rules (12).

51. **P0-S11, T04.** (a) `registered_domain(url)` finds the PSL file via `.env` `STD_DATA_DIR` and the newest `psl` folder with a `MANIFEST.json` (recommended) vs the `active` stdref release (needs the DB). (b) "runs std in a container": no pinned image has Python; the test runs the host interpreter read-only inside the pinned `src_pg` image with `--network none` (recommended: accept). (c) T04 does not prove the release PSL is used (tldextract's bundled list gives the same answer); add a generated-PSL test? Recommended: yes.
52. **P0-S11, untested plan rules.** CPE derived names, attributes and "deprecated only if all" status; linguist `type`; ISO 639-3 retirements and name index (no source in the registry); the PSL load counts. Options: (a) add tests; (b) leave to the red team. Recommended: (a). No M test for the loaders (as questions 7 and 8): recommended (a) as there.
53. **P0-S11, smaller points** (recommended: accept the tests' reading): CPE pairs counted after unescaping `\:` (5,097 names); `-` as vendor/product counts as a pair; ISO codes compared as sets; concepts found by name, not `external_id`.

9. **P0-S10, T04.** Three countryInfo codes are not current ISO 3166-1 in pycountry: XK (user-assigned), CS and AN (withdrawn; in `historic_countries`). Options: (a) plan accepts withdrawn codes via `historic_countries` and names XK as the one exception; (b) other. Recommended: (a).
10. **P0-S10, T03 colloquial count.** The file has 5,224 colloquial rows; 32 are link/wkdt/post (excluded, #125) and 21 are codes, so the plan's literal count contradicts #125. The test applies the plan's rules in listed order and expects 5,171. 100 colloquial rows repeat a (geonameid, text) pair, so a loader that dedupes names fails. Options: (a) accept; (b) change the plan. Recommended: (a). Also: T03 checks 2,000 sampled excluded names are absent by text (recommended: accept).
11. **P0-S10, T01/T05/disk.** The plan does not name the parser's column lists; the test reads a `COLUMNS` dict in `standard.refdata.loaders.geonames` (recommended: accept). T05 uses `getrusage` (question 6 option b). T02-T05 each load 13.5M concepts, possibly in parallel under `-n auto` with ~28 GB free (not measured).
12. **P0-S10, empty names.** Six alternate names are empty; the plan has no rule, and P0-S07 validation rejects blank names. Options: (a) drop and count them as excluded; (b) other. Recommended: (a). No M test (as P0-S09); "2 GB" = 2,000,000,000 bytes.

6. **P0-S09, T04 (and P0-S17-style RSS tests, e.g. P1 T05).** The plan measures peak RSS with `/usr/bin/time -v`; the cloud has no GNU time, so T04 fails for an environment reason. Options: (a) add the `time` package to `scripts/cloud_setup.sh` (owner-locked file); (b) the plan allows `resource.getrusage(RUSAGE_CHILDREN).ru_maxrss`; (c) a deferral row in 60 §5. Recommended: (a).
7. **P0-S09, no M test.** The plan marks none, so `MUTATE.txt` lists no module and the three loaders are not mutation-tested. Options: (a) the plan adds a generated-release M test; (b) accept. Recommended: (a).
8. **P0-S09, T01 and smaller points.** T01 reads only files, so it passes once ROR is present and strict xfail then fails it (as question 5): (a) T01 also loads; (b) exempt. Recommended: (a). Smaller (recommended: accept the tests' reading): "2 GB" = 2,000,000,000 bytes; newest GLEIF folder with a MANIFEST; rr column names asserted as found; ROR zip reader takes the single `.json` member without `schema_v1`; T05 asserts no release status. Also: a failed ROR fetch left an empty `ror/2.14` folder that the release fixture accepts (P0-S06 fetch issue, owner to decide).

4. **P0-S08, T06 (progress.md questions 1, 3-8).** `ESCO_to_ONET-SOC.xlsx` has 8,627 rows with a code (plan: 8,626) and 1 closing note; 913 rows hold 4-digit ISCO codes that cannot resolve through `esco_code`. Options: (a) ISCO-code rows become an `isco08_onet` crosswalk, plan numbers become 7,714 ESCO + 913 ISCO; (b) they are a documented exclusion in `counts.excluded`; (c) other. Recommended: (a). Smaller points to confirm (recommended: accept the tests' reading): relation file name may carry `_<lang>`, no `ISCOGroups` header in the plan, names are stripped and blanks dropped, `unresolved_empty_code` as count or list, direction `esco` to `onet`, `onet_software` attributes with several element IDs, ISCO URI form.
5. **P0-S08, T01.** It reads only files, so it passes without a loader and strict xfail fails it. Options: (a) T01 also loads and checks the rule-derived outcome; (b) the owner exempts it. Recommended: (a).

0. (withdrawn) A tick at 22:51 reported `check_contract_untouched` failing on owner commit 8fe8633 with base ec93b7c. The lead's run on the branch head (verify.json, git_sha 8e187ec, `guard_base` a6d9cdd) passed all 8 guards, P0-S07 verify exit 0, so P0-S07 was accepted on the head. If a later tick sees the guard fail again, record the base (`git merge-base origin/main HEAD`) and the exact output, then ask the owner.

1. **P0-S07, S07-C5.** `pyproject.toml` has `[[tool.mypy.overrides]]` for openpyxl and lxml marked `approved=NOT YET` (C5). Options: (a) approve the overrides with a review date; (b) replace them with stub packages (`types-openpyxl`, `lxml-stubs`, new dev dependencies, pinned). Recommended: (a).
2. **P0-S07, S07-PLAN.** Loaders for NACE (format unconfirmed, G-NACE), `cip2010_cip2020` and `statcan_cip_iscedf` are not built: the registry downloads no file for the last two. Options: (a) defer them to the steps that get the files (owner action 90 §1-2); (b) the owner adds the download URLs to the registry now. Recommended: (a).

3. **P0-S03, Own-2.** `%` in an identifier: PostgreSQL names containing `%` fail when used with bound parameters; ClickHouse accepts them. Options: (a) `pg_ident` rejects `%` with a message to rename; (b) keep and document. Recommended: (a).

(None blocks; the step can become `cloud-accepted, owner-review`.)

Questions 27-50 were answered on 2026-10-27 (#175-#198): "27a 28a 29a 30a", 31b 32a 33yes 34yes 35a 36a 37b 38a, and 39a-50a with two additions (40: `replaced_by` from "Moved from X to Y"; 44: deferred crosswalk rows load when the other authority activates).

Questions 22-26 were answered "22a 23a 24a 25a 26a" on 2026-10-25 (#170-#174). Questions 17-20 were answered "17a 18a 19a 20a" on 2026-10-25 (#165-#168); point 21 (missing local libpostal image) "21b", left to local verification (#169). Question 16 was answered "16 a" on 2026-10-25 (#152). Question 15 was answered "15 a" on 2026-10-24 (#151). The red-team verdict question was answered "a" on 2026-10-24 (#150). Questions 13-14 were answered "13 a′ 14 a" on 2026-10-24 (#148-#149); questions 10-12 "a" on 2026-10-24 (#145-#147); questions 1-9 earlier (#136-#144).

## Notifications

- 2026-10-28 owner decisions #200-#201 merged: committed test passwords redacted (d4c3544); `verify.sh` redaction (P0-S01 T14) and the lead's evidence rule added to the Next action.
- 2026-10-28 [BLOCKED] Docker Hub image pull fails (pgvector/pgvector digest, 500); S04/S05 verify cannot run; all other steps blocked-owner.
- 2026-10-28 #199 guard fix committed (e52948d); Docker Hub 429 blocks container tests in the cloud, verify re-run pending.
- 2026-10-28 P0-S16 tests committed (09f78a4); `blocked-owner` on questions 66-77 (none blocks other steps); next P0-S01 follow-up #199.
- 2026-10-28 P0-S12 tests committed (89f17df); `blocked-owner` on questions 54-65 (none blocks other steps); next P0-S13.
- 2026-10-28 P0-S11 tests committed (abd48d6); `blocked-owner` on questions 51-53 (none blocks other steps); next P0-S12.
- 2026-10-28 P0-S10 tests committed (edf60db); `blocked-owner` on questions 9-12 (none blocks other steps); next P0-S11.
- 2026-10-28 P0-S09 tests committed (790e7f0); `blocked-owner` on questions 6-8 (T04 needs GNU time; none blocks other steps); next P0-S10.
- 2026-10-28 P0-S08 tests committed (735338c); `blocked-owner` on questions 4-5 (none blocks other steps); next P0-S09.

- 2026-10-27 P0-S03 and P0-S07 accepted (`cloud-accepted, owner-review`): owner questions 1-3 opened under Owner questions (none blocks).
Append `[PHASE n DONE]`, `[BLOCKED]` and `[PHASES 0-3 COMPLETE]` entries here; the same tags go in the commit subjects. Entries up to `ACCEPT P0-S01` are in [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md).

- 2026-10-27 [BLOCKED] waiting for the owner: guard fails on owner commit 8fe8633 (Owner question 0); P0-S07 red team round 3 PASS, ACCEPT waits.

- 2026-10-27 owner decision #199 merged (guard: `--cloud` without a base exits 2); added as step 4 of the Next action.
- 2026-10-27 owner answers #175-#198 merged; run continues with P0-S07, then P0-S03, then the P0-S04 and P0-S05 follow-ups.
- 2026-10-25 [BLOCKED] waiting for the owner: P0-S07 tests committed (8b61426); P0-S07 `blocked-owner` on questions 39-50 (T04, T05 cannot pass as the plan reads); every other open phase-0 step depends on P0-S07 or P0-S03 (27-30).
- 2026-10-25 P0-S06 accepted (`cloud-accepted, owner-review`: question 38); next P0-S07.
- 2026-10-25 owner question 38 opened (P0-S06 release folder names; does not block the fixes).
- 2026-10-25 P0-S05 accepted (`cloud-accepted, owner-review`): owner question 37 opened (does not block yet); P0-S06 tests started.
- 2026-10-25 P0-S04 accepted (`cloud-accepted, owner-review`): owner questions 31-36 opened (none blocks); next P0-S05.
- 2026-10-25 owner questions 27-30 opened (P0-S03 blocked-owner); run continues with P0-S04.
- 2026-10-25 P0-S02 follow-ups done: T08 (#172) and the #173 compose comment; P0-S02 is `cloud-accepted, deferred` (owner-review cleared).
- 2026-10-25 owner answers #170-#174 merged; owner: "continue"; run continues with the P0-S02 follow-ups, then P0-S03 and P0-S04.
- 2026-10-25 waiting for the owner: usage checkpoint after `ACCEPT P0-S02` (#157).
- 2026-10-25 P0-S02 accepted (`cloud-accepted, deferred, owner-review`): Argilla starts in the cloud; owner questions 22-26 opened (none blocks).
- 2026-10-25 owner: "continue" after the usage checkpoint; run continues with P0-S02.
- 2026-10-25 owner answers #165-#169 merged into the branch; the usage checkpoint wait stays until the owner says to continue.
- 2026-10-25 waiting for the owner: usage checkpoint after P0-S02 (#157); P0-S02 tests committed (562b1a4), ACCEPT blocked on owner questions 18-19; question 20 open (does not block).
- 2026-10-25 P0-S01 accepted (`cloud-accepted, deferred`: T11 runs locally); owner question 17 opened (does not block).

## Final report

(written after phase 3)
