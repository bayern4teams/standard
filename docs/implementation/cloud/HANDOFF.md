# Cloud run handoff: the only memory that survives a session

The lead overwrites this file in every `LEAD` and `ACCEPT` commit. A fresh session reads it first, then [60-cloud-run.md](../60-cloud-run.md). Git is the memory; a session's context is not.

**Lock:** (none) · **Autonomy:** unattended-through-phase-3 · **Last heartbeat:** 2026-10-25T08:52:11Z

Lock protocol: a session sets `Lock: <ISO time>`, pushes it, and refreshes it in every commit; a lock older than 75 minutes is stale. `Autonomy` is `off`, `dryrun` (a tick only records what works, [SUPERVISOR.md](SUPERVISOR.md) step 1b) or `unattended-through-phase-3`. Only the owner changes it.

**Branch:** `impl/phases-0-3` · **Current phase:** 0 (P0-S01 accepted; P0-S02 tests written, blocked-owner on questions 18-19) · **Argilla in cloud:** not checked yet (P0-S02, #133)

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
| P0-S02 | Docker services | blocked-owner | 562b1a4 | TEST 562b1a4: T01-T07 written; the test writer's `verify.sh --cloud --step P0-S02` (9f4d416): 93 tests, 81 passed, 12 xfailed, 0 errors, 0 skipped; every P0-S02 test fails on the missing compose file (T06 deselected, `libpostal`); exit 1 only from the mutation gate (question 19). Lead check of the tests (stage 3): accepted; assertions match the phase file. In a scratch clone the test writer showed refdb as planned passes T02-T05 [refdb] and fails T01 [refdb] (question 18); without `REVOKE ... FROM PUBLIC`, T05 fails. Not implemented yet: ACCEPT cannot pass until 18 and 19 are answered |
| P0-S03 | Normalization and identifier quoting | todo | | |
| P0-S04 | Migration runner and core schemas | todo | | |
| P0-S05 | Decision events, append-only rules, outbox | todo | | |
| P0-S06 | Source registry, fetch, manifest, manual registration | todo | | |
| P0-S07 | Staging framework and classification loaders | todo | | |
| P0-S08 | ESCO and O*NET loaders | todo | | |
| P0-S09 | Organizations: GLEIF, ELF, ROR | todo | | |
| P0-S10 | GeoNames | todo | | |
| P0-S11 | CPE, linguist, ISO 639-3, PSL | todo | | |
| P0-S12 | Wikidata extract and vocabulary loader | todo | | |
| P0-S13 | Seeding: entities, attach, links, trust (#112–#115, #124, #125) | todo | | |
| P0-S14 | Merge suggestions | todo | | |
| P0-S15 | `public_api` views and `stdref_reader` (D20b) | todo | | |
| P0-S16 | Discovery and profiling (D2, D12, X0.2) | todo | | |
| P0-S17 | Phase-0 exit (X0.1–X0.3) and read-only acceptance | todo | | |

## Next action

waiting for the owner: usage checkpoint after P0-S02 (#157). Lead call, for owner review: `ACCEPT P0-S02` cannot happen until questions 18 and 19 are answered, so the lead stopped at this point instead of starting P0-S03 (which depends only on P0-S01), because #157 asks for a usage measurement before the run goes further. After the owner's answers: P0-S02 implementer (Sonnet), red team (Sonnet, #160), ACCEPT; or P0-S03 first if the owner says so.

Lead call for owner review: `docker/libpostal/.env.example` (`LIBPOSTAL_PORT=8090`) is not in the P0-S02 file list, but T01 copies each service's `.env.example`; the implementer adds it (question 2 of the test writer, no owner answer needed unless the owner objects).

P0-S01 lead calls, implementer choices and its "Known guard limits" are in [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md) for the owner's review at the end. The P0-S02 test writer's own choices (temporary copies of `docker/<x>/` with project `std-test-*`, fresh secrets and a free port in T04/T05, waits of 180 s in T05 and 300 s in T06 taken from the existing fixtures, the `X-Argilla-Api-Key` header) are in `evidence/P0-S02/progress.md`.

## Owner questions

Question 18 (P0-S02, blocks ACCEPT). T01 copies `docker/refdb/.env.example` to `.env` and runs `docker compose config`; the plan's `.env.example` has `REFDB_DATA_DIR=` empty, and the volume `${REFDB_DATA_DIR}:/var/lib/postgresql/data` then fails (`invalid spec: :/var/lib/postgresql/data: empty section between colons`). Options: (a) `.env.example` holds a placeholder path, as reference-data-setup.md §2.1 does; (b) `${REFDB_DATA_DIR:?set REFDB_DATA_DIR}` in the compose (T01 still fails on the empty value); (c) T01 sets a temporary folder for `REFDB_DATA_DIR` (changes the T01 text). Recommendation: (a). Each option changes plan text (10-phase-0.md P0-S02).

Question 19 (P0-S02, blocks ACCEPT; every later step without modules too). `MUTATE.txt` of P0-S02 lists no module and no M test (the step creates only `docker/` files). The locked `mutation_gate.py` then never runs mutmut and fails with `cannot read mutmut's stats .../mutants/mutmut-stats.json`, so `verify.sh --cloud --step P0-S02` exits 1 even after a correct implementation. 03 §6 does not say what the gate does for such a step. Options: (a) a `TEST P0-S01` change: no modules and no M tests means the gate passes and `mutation.json` records "no modules"; (b) such steps are verified without `--step` (no gate; `verify.json` then has no step); (c) such steps get no `MUTATE.txt` and the gate is skipped when the file is missing. Recommendation: (a).

Question 20 (P0-S02, does not block: T06 is deselected in the cloud). The plan does not give the shape of the libpostal `POST /parse` response. T06 accepts the labels either as `label` fields or as keys with string values (marked `ponytail:` in the test). Options: (a) the owner gives the exact shape (from the normalization project) and the test writer narrows T06 to it; (b) keep both shapes. Recommendation: (a).

Question 17 (P0-S01, from the test writer while applying #158; does not block P0-S02.) `check_contract_untouched.sh --cloud` lets a `REDTEAM`/`WIP REDTEAM` commit change any path under `evidence/<step>/`, including `verify.json`, `TESTS_FAIL.md` and `logs/`, which 60-cloud-run.md §4 does not allow ("everything else"). §4 allows "its raw outputs" without saying where they live; every report so far keeps them under `evidence/<step>/redteam/`. Options: (a) narrow the REDTEAM row to `evidence/<step>/REDTEAM.md`, `evidence/<step>/redteam/**` and `evidence/<step>/progress.md`, with a T12 case, as a `TEST P0-S01` commit, and state in §4 that raw outputs live in `redteam/`; (b) keep it as it is. Recommendation: (a).

Question 16 was answered "16 a" on 2026-10-25 (#152). Question 15 was answered "15 a" on 2026-10-24 (#151). The red-team verdict question was answered "a" on 2026-10-24 (#150). Questions 13-14 were answered "13 a′ 14 a" on 2026-10-24 (#148-#149); questions 10-12 "a" on 2026-10-24 (#145-#147); questions 1-9 earlier (#136-#144).

## Notifications

Append `[PHASE n DONE]`, `[BLOCKED]` and `[PHASES 0-3 COMPLETE]` entries here; the same tags go in the commit subjects. Entries up to `ACCEPT P0-S01` are in [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md).

- 2026-10-25 waiting for the owner: usage checkpoint after P0-S02 (#157); P0-S02 tests committed (562b1a4), ACCEPT blocked on owner questions 18-19; question 20 open (does not block).
- 2026-10-25 P0-S01 accepted (`cloud-accepted, deferred`: T11 runs locally); owner question 17 opened (does not block).

## Final report

(written after phase 3)
