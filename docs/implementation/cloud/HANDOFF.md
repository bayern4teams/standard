# Cloud run handoff: the only memory that survives a session

The lead overwrites this file in every `LEAD` and `ACCEPT` commit. A fresh session reads it first, then [60-cloud-run.md](../60-cloud-run.md). Git is the memory; a session's context is not.

**Lock:** (none) · **Autonomy:** unattended-through-phase-3 · **Last heartbeat:** 2026-10-25T10:30:25Z

Lock protocol: a session sets `Lock: <ISO time>`, pushes it, and refreshes it in every commit; a lock older than 75 minutes is stale. `Autonomy` is `off`, `dryrun` (a tick only records what works, [SUPERVISOR.md](SUPERVISOR.md) step 1b) or `unattended-through-phase-3`. Only the owner changes it.

**Branch:** `impl/phases-0-3` · **Current phase:** 0 (P0-S01, P0-S02 accepted; next P0-S03 and P0-S04) · **Argilla in cloud:** yes (P0-S02: T07 passed in the lead's and the red team's `verify.sh --cloud` runs; #133)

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
| P0-S02 | Docker services | cloud-accepted, deferred, owner-review | 6c11eb6 | Lead re-ran `verify.sh --cloud --step P0-S02` on b34958e: exit 0, 94 passed, 0 deferred, mutation gate "no modules" (#167). Lead SQL on a throwaway refdb: extensions vector/unaccent only in stdref, pg_trgm/btree_gist in both; `stdref_reader` refused on stdwork (no CONNECT), `std_app` has TEMPORARY on stdwork. Red team round 1: 1 FAIL (RT-OWN-02, fixed in 6c11eb6); round 2: 6 PASS, 0 FAIL, 4 OWNER (questions 22-25), 2 DEFERRED (local). Deferred: T06 and the libpostal checks (`LOCAL_VERIFY.md`). Lead notes in `cloud/HANDOFF_ARCHIVE.md` |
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

waiting for the owner: usage checkpoint after P0-S02 (#157). `ACCEPT P0-S02` is b78305d. #157 says the lead stops after `ACCEPT P0-S02`; the owner's "continue" of 2026-10-25 came at the checkpoint stop made before ACCEPT, so the lead does not read it as covering this one (A5). The owner answers "continue" (or not) after comparing the usage meter. When the run continues: P0-S03 (depends on P0-S01) and P0-S04 (depends on P0-S02), test writers (Opus), one step at a time on the shared branch; neither depends on questions 22-26.

Usage of this tick (for #157): lead session plus 2 test-writer runs (P0-S01, P0-S02), 1 implementer (Sonnet, 2 turns), 1 red-team agent (Sonnet, 2 rounds). Graph use (#164): the lead used none (it read guard diffs and compose files raw, no code lookup); P0-S01 test writer used codebase-memory-mcp and graphify; P0-S02 test writer used graphify; implementer and red team none (Docker and shell files only).

## Owner questions

P0-S02, red-team round 2 (OWNER verdicts, #154) and one lead call; none blocks a later step. Answer e.g. "22a 23a 24a 25a 26a".

- **22** (RT-PLAN-01) Argilla's Elasticsearch exits on x86 with `Unrecognized VM option 'UseSVE=0'` (an ARM-only option of the official compose file). The implementer added `-XX:+IgnoreUnrecognizedVMOptions` to `ES_JAVA_OPTS` and `CLI_JAVA_OPTS`; 02 §1.2 says "the only changes are ..." and does not list it. (a) add it to 02 §1.2 as an allowed change (recommended: closest to the official file, works on both); (b) delete `-XX:UseSVE=0` instead.
- **23** (RT-PLAN-02) The libpostal image-ID start check (`99103e2b82da`) exists only as a comment in `docker/libpostal/compose.yml` plus `pull_policy: never`; 10-phase-0 allows tag plus check, 02 §1.2 says digest pin, and neither can be resolved in the cloud (#169). (a) accept comment plus T06 and `LOCAL_VERIFY.md` §1 step 3 (recommended); (b) a plan line naming an executable check and its file.
- **24** (RT-OWN-05) Mutants that delete `shm_size`, `restart`, or refdb's new `environment:` block survive; nothing tests `mem_limit`, the HF variables, the read-only init mount or the missing memlock block. The tests match the phase file, so this is a plan gap. (a) add a static T08 to P0-S02 that checks these compose settings (recommended; a `TEST P0-S02` commit); (b) accept as is.
- **25** (RT-OWN-06) Because the RT-OWN-02 fix reads the two role passwords through compose interpolation, an exported shell variable `STD_APP_PASSWORD` or `STDREF_READER_PASSWORD` overrides `.env` (as `REFDB_PORT` already does). (a) accept and name the rule in a compose comment (recommended); (b) another fail-closed design.
- **26** (lead call, test) T06 reads #168 strictly: `input` must equal the address sent, and no extra keys on the object or a component. It was not checked against `server.py`, which is not in this repo. (a) keep strict; local T06 shows whether the server matches (recommended); (b) relax to the listed keys only.

Questions 17-20 were answered "17a 18a 19a 20a" on 2026-10-25 (#165-#168); point 21 (missing local libpostal image) "21b", left to local verification (#169). Question 16 was answered "16 a" on 2026-10-25 (#152). Question 15 was answered "15 a" on 2026-10-24 (#151). The red-team verdict question was answered "a" on 2026-10-24 (#150). Questions 13-14 were answered "13 a′ 14 a" on 2026-10-24 (#148-#149); questions 10-12 "a" on 2026-10-24 (#145-#147); questions 1-9 earlier (#136-#144).

## Notifications

Append `[PHASE n DONE]`, `[BLOCKED]` and `[PHASES 0-3 COMPLETE]` entries here; the same tags go in the commit subjects. Entries up to `ACCEPT P0-S01` are in [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md).

- 2026-10-25 waiting for the owner: usage checkpoint after `ACCEPT P0-S02` (#157).
- 2026-10-25 P0-S02 accepted (`cloud-accepted, deferred, owner-review`): Argilla starts in the cloud; owner questions 22-26 opened (none blocks).
- 2026-10-25 owner: "continue" after the usage checkpoint; run continues with P0-S02.
- 2026-10-25 owner answers #165-#169 merged into the branch; the usage checkpoint wait stays until the owner says to continue.
- 2026-10-25 waiting for the owner: usage checkpoint after P0-S02 (#157); P0-S02 tests committed (562b1a4), ACCEPT blocked on owner questions 18-19; question 20 open (does not block).
- 2026-10-25 P0-S01 accepted (`cloud-accepted, deferred`: T11 runs locally); owner question 17 opened (does not block).

## Final report

(written after phase 3)
