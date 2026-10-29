# Cloud run handoff: the only memory that survives a session

The lead overwrites this file in every `LEAD` and `ACCEPT` commit. A fresh session reads it first, then [60-cloud-run.md](../60-cloud-run.md). Git is the memory; a session's context is not.

**Lock:** none · **Autonomy:** unattended-through-phase-3 · **Last heartbeat:** 2026-10-29T01:47Z protocol: a session sets `Lock: <ISO time>`, pushes it, and refreshes it in every commit; a lock older than 75 minutes is stale. `Autonomy` is `off`, `dryrun` (a tick only records what works, [SUPERVISOR.md](SUPERVISOR.md) step 1b) or `unattended-through-phase-3`. Only the owner changes it.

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
| P0-S08 | ESCO and O*NET loaders | cloud-accepted, deferred, owner-review (3-digit ISCO codes in the O*NET crosswalk; dangling isco08 parent; round 1 3 FAIL fixed, round 2 3 PASS) | db7b1b9 | TEST 642b19d (#202-#203); IMPL fb80680..74cd68b; red team 52d1ffc, db7b1b9. Lead re-ran `verify.sh --cloud --step P0-S08` (own run): exit 0, 359 passed, 5 deferred (T01-T04, T06: release esco/1.2.1 missing), mutation esco 0.863, onet 0.849, secrets pass. Lead's own SQL claim checks NOT run (not checked); relied on the red team's SQL (A07/A14). Local proof in LOCAL_VERIFY.md. |
| P0-S09 | Organizations: GLEIF, ELF, ROR | blocked-owner (P0-S09-a..e; tests f2b8051) | 790e7f0 | TEST 790e7f0 (WIP 808e65c): T01-T05. `verify.sh --cloud --step P0-S09` (test writer, 808e65c): exit 0, 343 passed, 12 xfailed, 0 deferred. Lead read TESTS_FAIL.md: T01 `release ror/2.14 missing` (deferred class; ROR download gets HTTP 403 in the cloud), T02, T03, T05 `no loader` (accepted). **T04 rejected as it stands**: it fails on missing `/usr/bin/time`, not on the missing behaviour (L3); the fix touches locked `scripts/cloud_setup.sh` or the plan, so it is owner question 6. Implementation waits for the answers. |
| P0-S10 | GeoNames | in-progress (questions 9-12 answered, #204-#205, #207-#210) | edf60db | TEST edf60db (WIPs cbfacf2, 6076eb0): T01-T05, all 5 xfail on `no loader for geonames`. Lead read TESTS_FAIL.md: each test checks its own file oracle first, then fails on the missing loader; reasons accepted. `verify.sh --cloud --step P0-S10` (test writer, 6076eb0): exit 0, 343 passed, 17 xfailed, 0 deferred. GeoNames is reachable in the cloud (release 2026-10-28, 632 MB). T05 uses `getrusage(RUSAGE_CHILDREN)` (option b of question 6). Implementation waits for the answers. |
| P0-S11 | CPE, linguist, ISO 639-3, PSL | in-progress (questions 51-53 answered, #205, #211-#213) | abd48d6 | TEST abd48d6 (WIP f8e5b49): T01-T04, all 4 xfail. Lead read TESTS_FAIL.md: T01-T03 fail on `no loader for <source>`, T04 on missing `norm.registered_domain`, each after its own file oracle passed on the real release (all four releases fetched in the cloud); reasons accepted. `verify.sh --cloud --step P0-S11` (test writer): 343 passed, 21 xfailed, 0 deferred, exit 1 only from the mutation gate (implementer adds T04 to `[tool.mutmut]`). Implementation waits for the answers. |
| P0-S12 | Wikidata extract and vocabulary loader | in-progress (questions 54-65 answered, #214-#225) | 89f17df | TEST 89f17df (WIP c0e1f20): T01-T07, all 7 xfail. Lead read TESTS_FAIL.md: T01 no QLever gate (`no files to download here`), T02 no `queries/wikidata`, T03/T04 `no loader for wikidata`, T05 `vocab load` not implemented, T06/T07 `vocab approve` missing; reasons accepted. `verify.sh --cloud --step P0-S12` (test writer): 343 passed, 28 xfailed, 0 deferred, exit 1 only from the mutation gate (implementer adds T03/T07 to `[tool.mutmut]`). Implementation waits for the answers. |
| P0-S13 | Seeding: entities, attach, links, trust (#112–#115, #124, #125) | todo | | |
| P0-S14 | Merge suggestions | todo | | |
| P0-S15 | `public_api` views and `stdref_reader` (D20b) | todo | | |
| P0-S16 | Discovery and profiling (D2, D12, X0.2) | in-progress (questions 66-77 answered, #204, #226-#237) | 09f78a4 | TEST 09f78a4 (WIPs 3ac10f0, 4de9882): T01-T07 as 13 functions (T06 PostgreSQL only), all 13 xfail. Lead read TESTS_FAIL.md: each test builds its Given, passes it, then fails at the first `std profile run` (`not implemented in this version`, exit 2); reasons accepted. `verify.sh --cloud --step P0-S16` (test writer, 4de9882): 343 passed, 41 xfailed, 0 deferred, exit 1 only from the mutation gate (implementer adds T06 to `[tool.mutmut]`). Implementation waits for the answers. |
| P0-S17 | Phase-0 exit (X0.1–X0.3) and read-only acceptance | todo | | |

## Next action

Tick 2026-10-29T05:26Z: [BLOCKED] P0-S10: loader done (8dd26e1), but its full verify cannot pass on this disk (about 39 GB usable): one GeoNames load is about 25 GB and takes about 25 min; `verify.sh` runs T02-T05 together, which fills the disk ("No space left on device"). Subset run of T01-T06 passes (1d0c0dc); not evidence for the step. Owner decision needed: bigger disk, one worker (`PYTEST_XDIST_AUTO_NUM_WORKERS=1`, hours), or a leaner staging design in `stage.py`. P0-S11: implementer was still running when this tick ended; WIP state is in evidence/P0-S11/progress.md, next tick continues it (verify, remove pending line, red team). Uncommitted, not discarded (B2): evidence files rewritten by verify runs; evidence/P0-S11/logs/pytest.log contains a generated DB password, never commit it. `stash@{0}` (autostash, evidence/P0-S11/progress.md conflict) left for the owner to drop. Graph use: none.

Tick 2026-10-29T03:52Z: cloud_setup exit 0. P0-S11 implementer (Sonnet) finished code (fab1436, e64e2f6, 2b6a919): unit tests 328 passed, mutation gate passes, but no clean verify.json: P0-S10 (still running, same checkout) left its pending line and crashed the test Postgres (disk full during GeoNames COPY); the secret check failed (password in pytest.log). Uncommitted, NOT committed, NOT discarded (B2, #201): evidence/P0-S11/** from those runs, P0-S10/P0-S09/P0-S16 evidence JSON, P0-S03/P0-S05 sql files. Next: when P0-S10 IMPL is done, re-run verify for S11, then red team S10/S11. Owner question: P0-S11 test-writer Q9-Q13 have no decision-log row; implementer used the recommendations. Scratch worktree `wt` in the scratchpad and container e529c41fb11f await a yes to delete. Graph use: none.

Tick 2026-10-29T01:47Z: `cloud_setup.sh` exit 0. Started implementers (Sonnet) for P0-S10 and P0-S11; the container restarted mid-run and both agents were lost. Pushed WIP IMPL commits: P0-S11 ff746ae..25c8677 (pending line removed; full `verify.sh --cloud --step P0-S11` NOT finished, no clean verify.json), P0-S10 4e817ca..8dd26e1 (loader, T06 in [tool.mutmut]; verify not run). Next: continue both implementers from evidence/<step>/progress.md and the last WIP commit (#158), run each step's full verify once, then red team. P0-S03/S07/S08 are already cloud-accepted (the earlier 'S03, S07' next-action text is stale). Uncommitted, not discarded (B2): evidence files rewritten by the lost verify runs (P0-S10/P0-S11), secret check not confirmed. Graph use: none.

Tick 2026-10-29T00:12Z: `TEST P0-S12` done (eda52cb, WIPs 231227c, 5f45534): T01-T08 all xfail on missing gate/query/loader/`vocab` commands after their own Givens pass; lead read TESTS_FAIL.md, reasons accepted. verify (test writer): 359 passed, 39 xfailed, 5 deferred (P0-S08 esco), exit 1 only from the mutation gate (implementer adds T03/T07 to `[tool.mutmut]`). P0-S12 stays `blocked-owner` on its open questions plus test-writer questions 13-15 in evidence/P0-S12/progress.md (T08 ESCO mapping, untested WDQS/maps_to/definition rules, T07 approval) - owner to read. Next: S16 tests are done; remaining TEST work is finished, so implementers for unblocked steps (S03, S07 per answers), then item 5. Uncommitted, not discarded (B2): evidence rewritten by verify runs; test writer left a git-ignored .env and /tmp stddata. Graph use: codebase-memory-mcp by the test writer.

Tick 2026-10-28T23:25Z: `TEST P0-S11` done (92ae56e, WIP 0fb9ce9): T01-T06 all xfail on missing loader/`norm.registered_domain` after their own oracles pass; lead read TESTS_FAIL.md, reasons accepted. P0-S11 `blocked-owner` on P0-S11-a..e. Next: `TEST P0-S12` (#214-#225; T01/T02/T04/T07/T08), then S16, item 5. Implementer of S11 adds T04/T06 to `[tool.mutmut]`. Uncommitted, not discarded (B2): evidence files rewritten by verify runs. Graph use: none.

Tick 2026-10-28T22:35Z: `TEST P0-S10` done (3e656c0, WIP 3a18b66), lead read TESTS_FAIL.md: T01-T06 all xfail on the missing loader after their own file oracles pass; reasons accepted. P0-S10 `blocked-owner` on P0-S10-a/b (Owner questions). Next: `TEST P0-S11` (#205, #211-#213), then S12, S16, item 5. Uncommitted, not discarded (B2): evidence files rewritten by verify runs (P0-S03, P0-S05, P0-S10 logs). Graph use: none.

Tick 2026-10-28T21:17:52Z: `TEST P0-S09` done (f2b8051), P0-S09 `blocked-owner` on P0-S09-a..e (Owner questions). Lead fixed P0-S08 REDTEAM.md (Result line) so the evidence guard passes. Next: `TEST P0-S10` (answers #204-#210; T01/T03-T06), then S11, S12, S16, item 5. In this container `verify.sh` fails on missing isco08/onet releases and the P0-S01 live Last-Modified test (environment, not P0-S09). Graph use: none.

Tick 2026-10-28T20:17:32Z: P0-S08 done (`ACCEPT P0-S08`): TEST 642b19d, IMPL fb80680..74cd68b, red team rounds 1-2. Next: item 4 continues with `TEST P0-S09` (answers #203-#206; T01/T04/T06), then P0-S10, S11, S12, S16; then item 5 follow-ups and the P0-S01 live-test decision (below). Graph use: none (lead; implementer used codebase-memory-mcp once). Dirty and left uncommitted (B2): evidence files of P0-S03, P0-S05, P0-S16 rewritten by verify runs. `verify.sh` needs `STD_DATA_DIR` from the git-ignored `.env`, never exported (P0-S01 T02/T03 fail otherwise).

Tick 2026-10-28T18:06:37Z (P0-S01 re-run): `cloud_setup.sh` exit 0. Fetched the 7 P0-S07 releases into a scratchpad STD_DATA_DIR (isic5 needs `--version 5`; `.env` needs STD_ADMIN/REF/WORK_URL from `.env.example` plus STD_DATA_DIR). `verify.sh --cloud --step P0-S01` (3m24s): 345 passed, 41 xfailed, 1 failed, mutation gate config.py 1.0, no secret-check failure, check_contract_ran OK. The 1 failure is `tests/unit/test_refdata_live.py::test_last_modified_probe_reads_the_header_the_manifest_recorded` (P0-S06 live unit test, real iso639-3.sil.org): `('2026-07-22', True) == ('2026-07-22', False)`, i.e. a second HEAD returned a different Last-Modified than the first (server-side; not checked whether it is flaky or the probe is wrong). `check_cloud_deferred` fails on it (NOT DEFERRABLE), so no clean verify.json; evidence NOT committed, restored. Needs the owner (L1: the lead does not edit the test): decide whether this live test should be re-run once, made robust, or deferred. Items 2-5 not started. Graph use: none.

Tick 2026-10-28T17:10Z (#243 check): `cloud_setup.sh` exit 0 and printed "Docker Hub login ok"; the three pinned test images (pgvector, postgres 16.15-trixie, clickhouse 26.8.2.7) all pull by digest. `verify.sh --cloud --step P0-S01` (7m31s): 339 passed, 41 xfailed, 7 failed; mutation gate config.py 1.0; no secret-check failure. The 7 failures are all P0-S07 T01-T05, T09, T10 (releases missing, STD_DATA_DIR not set in this fresh container), so no clean verify.json; evidence not committed, restored. Next tick: fetch the 7 P0-S07 releases into a scratchpad STD_DATA_DIR outside the repo (see the 08:59 tick), re-run `verify.sh --cloud --step P0-S01`, record it in the P0-S01 row, then items 2-5 below. Graph use: none (graft not installed, noted).

Tick 2026-10-28 (afternoon): item 1 TEST done (e65de5e, T14 redaction in verify.sh, test writer; failed first, then passed). Lead re-run `verify.sh --cloud --step P0-S01` on e65de5e: exit 1, lint/guards/mutation pass (config.py kill rate 1.0), but Docker Hub pulls failed again (pgvector worked once by hand, then clickhouse 500/404), so container tests error and the secrets stage fails; evidence NOT committed (#201 rule), restored. Still to do: re-run P0-S01 verify when pulls work, record in its row, then items 2-5 below. Not checked: whether the T14 F5 choice (inline Python, not cli.py::redact) is acceptable; escaped `&<>` secrets not redacted (none produced by gen.secret()).

Owner decision #243 (2026-10-28, merged from main): `scripts/cloud_setup.sh` now starts dockerd with `--registry-mirror=https://mirror.gcr.io` and logs in to Docker Hub when the environment sets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (every Docker error today was Docker Hub's anonymous 429). Next tick: run `bash scripts/cloud_setup.sh` as usual and record here whether it printed "Docker Hub login ok" or the anonymous hint, and whether the three pinned test images pull by digest. Then continue with the re-run of `verify.sh --cloud --step P0-S01` and items 2-5 below. If pulls still fail with 429, write the exact message here; do not work around it (B7).

Owner decisions #200-#201 (2026-10-28, merged from main): the test passwords committed in `evidence/P0-S04/logs/` and `evidence/full/logs/` (14b2627, ea0b507) are redacted (d4c3544, history kept). Do next, in this order:

1. **P0-S01 follow-up #201** (small): a `TEST P0-S01` commit makes `verify.sh` replace every value in `secrets.txt` with `***` while it copies logs into `evidence/<step>/logs/` (03 §11 step 7) and adds P0-S01 T14 (10-phase-0.md). P0-S01 stays `cloud-accepted, deferred`; the lead re-runs `verify.sh --cloud --step P0-S01` and records it in the P0-S01 row.
2. **New lead rule** (SUPERVISOR.md step 5, #201): never commit `evidence/` files from a verify run whose secret check failed; leave them uncommitted, note it here, treat it as a defect.
3. Retry `verify.sh --cloud` for the P0-S04 and P0-S05 follow-ups when Docker Hub pulls work (tick below).
4. **Owner answers #202-#242** (2026-10-28, questions 1-12, 51-77, 200, 201; merged from main; 10-phase-0.md updated). For P0-S08, P0-S09, P0-S10, P0-S11, P0-S12 and P0-S16, in this order: a `TEST` commit applies the answers to the step's tests (new and changed rows in 10-phase-0.md: P0-S08 T01/T06 #202-#203; P0-S09 T01/T04/T06 #203-#206; P0-S10 T01/T03/T04/T05/T06 #204-#210; P0-S11 T01/T04/T05/T06 #205, #211-#213; P0-S12 T01/T02/T04/T07/T08 #214-#225; P0-S16 T01/T04-T08 #204, #226-#237), the lead checks it, then the implementer. Peak RSS is measured with the `getrusage(RUSAGE_CHILDREN)` wrapper, not GNU time (#204). P0-S12's Wikidata part stays gated on the QLever line (#214) and its YAML part on the owner's handoff 03 (#223). Then P0-S13 to P0-S15 by their dependencies.
5. **Follow-ups of accepted steps:** P0-S03 `pg_ident` rejects `%` (#240, `TEST` then `IMPL`); P0-S05 `stage.py::apply_until_done` takes the applier lock (#242); P0-S07 the mypy overrides are approved, review 2027-04-28 (#238: write the C5 approval next to them); P0-S04 T04 already checks the plain and CASCADE forms (#241: plan now matches, no change); P0-S07 missing loaders deferred (#239: no change).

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

Opened by P0-S10 test writer (TEST 3e656c0). P0-S10 implementation waits for these:

- **P0-S10-a.** Does `counts.excluded` count the link/wkdt/post rows as well as the empty names? T06 asserts only `excluded >= empty names`. Recommend: count both.
- **P0-S10-b.** A row with preferred and short both set reaches the last rule, but the plan gives no kind. Recommend: preferred wins.

Opened by P0-S11 test writer (TEST 92ae56e; progress.md Q9-Q13). P0-S11 implementation waits for these:

- **P0-S11-a (Q9).** PSL "records the counts" names no keys; T06 only checks a non-empty object. Options: (a) `icann_rules` and `private_rules` (recommended); (b) one `rules` count; (c) leave as is.
- **P0-S11-b (Q10).** CPE derived titles are compared as a set (equal titles merge); the version is the last whitespace-separated word of the title. Keep duplicates instead? Is that reading right?
- **P0-S11-c (Q11).** Backslash-quoted CPE vendor/product: attributes and derived key hold the unescaped value? Recommend: yes, then T06 gets a quoted case.
- **P0-S11-d (Q12).** Titles are derived from every title, deprecated and Japanese included. Confirm.
- **P0-S11-e (Q13).** A cached `registered_domain` must key on `STD_DATA_DIR` (note for the implementer; no test varies it today).

Opened by P0-S09 test writer (TEST f2b8051; lead read TESTS_FAIL.md: all six fail on the missing loader, accepted). P0-S09 implementation waits for these (P0-S09-a..e); the lead continues with P0-S10:

- **P0-S09-a.** T06 generates only GLEIF and ROR releases, so `loaders/elf.py` mutants have no test and the mutation gate fails. Recommend: T06 also generates a small ELF release (plan change to 10-phase-0.md T06).
- **P0-S09-b.** Real ROR v2 names can carry several types (`ror_display`, `label`). One name per type? Recommend yes.
- **P0-S09-c.** ROR `external_id`: full URL or bare ID? Recommend the full URL.
- **P0-S09-d.** Real `rr` file has `Relationship.RelationshipStatus` (ACTIVE/INACTIVE); do INACTIVE relationships become parents? Plan silent.
- **P0-S09-e.** Plan names `stdref/0003_legal_form.sql` but `stdref/0003_lookup_read_only.sql` exists: which number?
- Note: T01-T04 each do a full GLEIF load (3.5M records); parallel memory under `-n auto` not measured. ROR download gets HTTP 403 in the cloud (T01 ROR part deferred class).

Opened by P0-S08 red team (round 1, `evidence/P0-S08/REDTEAM.md`, redteam/a_three_digit_codes.txt):

- **28.** 8 of the 7,714 `esco_onet` rows in the real O*NET workbook carry 3-digit codes (213, 216, 311, 612, 622, 818, 821, 921), matching ISCO-08 minor groups. With an ESCO release lacking such codes the onet load is rejected with 8 unresolved codes, and T06's `no_esco` pre-check stops locally. Options: (a) route 1-4 digit ISCO codes to `isco08_onet` (921 rows, `esco_onet` 7,706; plan numbers change); (b) keep 7,714/913 and accept the rejection; (c) skip unresolved 3-digit rows with a count. Recommendation: (a). 
- **29.** `iscoGroup` 9999 loads active although no such ISCO code exists; cross-authority parents are not checked and the plan is silent. Options: (a) check against active isco08 and stop; (b) leave. Recommendation: (a).
- **30.** Skill-pillar file header and `ISCOGroups_<lang>.csv` header are not in the plan (loader finds `conceptUri`/`broaderUri` by header). Needs the real ESCO files (local) before judging.

Questions 1-12, 51-77, 200 and 201 were answered on 2026-10-28 (#202-#242): P0-S08 to P0-S11 with the assistant's picks (6b: getrusage instead of GNU time; 52: ISO 639-3 tests wait for the files), P0-S12 and P0-S16 as recommended (62: a `maps_to` target must exist), and "1a 2a 3a 200a 201a". Question 0 stays withdrawn.

Questions 27-50 were answered on 2026-10-27 (#175-#198): "27a 28a 29a 30a", 31b 32a 33yes 34yes 35a 36a 37b 38a, and 39a-50a with two additions (40: `replaced_by` from "Moved from X to Y"; 44: deferred crosswalk rows load when the other authority activates).

Questions 22-26 were answered "22a 23a 24a 25a 26a" on 2026-10-25 (#170-#174). Questions 17-20 were answered "17a 18a 19a 20a" on 2026-10-25 (#165-#168); point 21 (missing local libpostal image) "21b", left to local verification (#169). Question 16 was answered "16 a" on 2026-10-25 (#152). Question 15 was answered "15 a" on 2026-10-24 (#151). The red-team verdict question was answered "a" on 2026-10-24 (#150). Questions 13-14 were answered "13 a′ 14 a" on 2026-10-24 (#148-#149); questions 10-12 "a" on 2026-10-24 (#145-#147); questions 1-9 earlier (#136-#144).

## Notifications

- 2026-10-28 [BLOCKED] P0-S01 verify re-run: 1 live-network unit test fails (test_refdata_live iso639_3 Last-Modified probe); see Next action.

- 2026-10-28 owner decision #243 merged: Docker Hub images via mirror.gcr.io, plus an owner login when the environment sets it; next tick records whether pulls work.
- 2026-10-28 [BLOCKED] Docker Hub pulls fail intermittently (clickhouse 500); P0-S01 verify re-run after TEST e65de5e cannot finish; retry next tick.
- 2026-10-28 owner answers #202-#242 merged (41 questions); P0-S08 to P0-S12 and P0-S16 back to in-progress; order in the Next action.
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
