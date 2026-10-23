# Cloud run handoff: the only memory that survives a session

The lead overwrites this file in every `LEAD` and `ACCEPT` commit. A fresh session reads it first, then [60-cloud-run.md](../60-cloud-run.md). Git is the memory; a session's context is not.

**Lock:** none · **Autonomy:** unattended-through-phase-3 · **Last heartbeat:** 2026-10-23T15:38:46Z

Lock protocol: a session sets `Lock: <ISO time>`, pushes it, and refreshes it in every commit; a lock older than 75 minutes is stale. `Autonomy` is `off`, `dryrun` (a tick only records what works, [SUPERVISOR.md](SUPERVISOR.md) step 1b) or `unattended-through-phase-3`. Only the owner changes it.

**Branch:** `impl/phases-0-3` · **Current phase:** 0 (P0-S01 blocked-owner on RT-OWN-20) · **Argilla in cloud:** not checked yet (P0-S02, #133)

## Steps

States (60-cloud-run.md §6): `todo` · `in-progress` · `cloud-accepted` · `cloud-accepted, deferred` · `blocked-owner`.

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
| P0-S01 | Repository bootstrap, test harness, guards, CI | blocked-owner | 3a823e7 | fix round 1 done except RT-OWN-20 (owner question 8). TEST 2c4d94d, 8866eb4; IMPL 094fd47, 3a823e7. Lead re-ran: contract 12 passed; `verify.sh --cloud --step P0-S01` passed on 3a823e7 (mutation config.py kill_rate 1.0, 0 deferred). Red-team round 2 waits for the answer |
| P0-S02 | Docker services | todo | | |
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

waiting for the owner: question 8 (RT-OWN-20). After the answer: apply it (TEST or IMPL commits as the answer requires), `verify.sh --cloud --step P0-S01`, then red-team round 2 (round 1 was the first failed round; a second failed round means lead takeover, 60 §4 step 5). Every other step depends on P0-S01.

Implementer choices the plan does not make, accepted by the lead for owner review at the end: `uv_build` backend; pycountry in main deps (02 §1.1 lists it there); `[tool.pytest.ini_options] strict = true`; ruff `extend-exclude = ["*.md"]` (ruff 0.17 rewrote a locked plan file); the three DSNs as `SecretStr`; `std db status` exits 2 after a successful connect until P0-S04; version 0.1.0. Harness fix 5d7c603 (mutmut stats pass) by the test writer, accepted by the lead. Leftover untracked `evidence/full/` from T11 is kept (deleting needs the owner's yes).

Lead calls in fix round 1, for owner review: the new guard self-tests sit inside existing test IDs (secrets in T12; Ryuk loopback and Hypothesis profiles in T09; run-time skip check in T08), because new IDs would change the plan. Profile `deep` keeps Hypothesis's default 200 ms deadline, because 03 §7 names only `max_examples=5000` for it. Ryuk now starts from `tests/support/containers.py::_ryuk` on 127.0.0.1 with testcontainers' own reaper off (RT-OWN-21). Still not caught by `check_sql_building.py` (outside 03 §4's stated forms): a helper returning SQL, `getattr(cur, "execute")`, `*args`.

## Owner questions

8. **RT-OWN-20 (2026-10-23): CLI contract tests are outside mutation testing.** mutmut 3.8.0 maps tests to functions only inside the pytest process, so T01 and T10, which run `std` in a subprocess (03 §1), are never run against a mutant; T01 is an M test in MUTATE.txt. Today the gate passes only because the implementer's unit tests kill the mutants.
   - a. Feed the child's hits back into mutmut's state via `tests/support/cli.py` and a `sitecustomize` (uses mutmut private internals; feasibility not checked), plus a `mutation_gate.py` check that every M test maps to at least one function, so a mutmut change fails loudly. Test writer's recommendation; the lead agrees.
   - b. Accept the limit: take CLI tests out of MUTATE.txt (a plan change to 03 §6 / 10-phase-0).
   - c. Another mutation tool or a wrapper (03 §6 says not to switch tools without the owner).

Earlier: none open. Questions 1-7 of 2026-10-20 were answered "a" on 2026-10-21 (decision-log #136-#142). The branch was reset to abfe321 and `main` merged in (#140), which removed commit 91b7506.

## Notifications

Append `[PHASE n DONE]`, `[BLOCKED]` and `[PHASES 0-3 COMPLETE]` entries here; the same tags go in the commit subjects.

- 2026-10-23 [BLOCKED] P0-S01: every red-team round-1 finding fixed except RT-OWN-20, which needs owner question 8 (mutation testing of CLI contract tests, options a/b/c). verify.sh --cloud --step P0-S01 passes on 3a823e7. All other steps depend on P0-S01.

- 2026-10-21 owner answers #136-#142 merged; branch reset to abfe321 (#140); run continues.
- 2026-10-20 [BLOCKED] P0-S01 tests committed (abfe321); acceptance needs owner answers 1-5 under Owner questions (5: the lead committed .pyc files in 91b7506, so the cloud guard fails); every other step depends on P0-S01.

## Final report

(written after phase 3)
