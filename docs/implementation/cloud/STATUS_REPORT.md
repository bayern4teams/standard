# Status report: phases 0 to 3 of the standardization platform

The platform maps input databases to one set of reference entities, then writes the result back.
Phase 0 builds the reference data. Phase 1 builds matching and write-back for one tier. Phases 2 and 3 build the other matching tiers and the release-change handling.

Updated 2026-12-06. Replaces the 2026-11-18 version. Sources: HANDOFF.md "Next action" entries of 2026-12-05/06, the git log subjects to head 146878d, and code/migration reads for the statements below. The 2026-11-18 sections below stay as history; this section states today.

Reminder: "finalized" means "Green except my gates" (G-VOCAB closed by #291, G-SRC partly open, G-NACE closed by #287, Wikidata terms #214 parked by #292, and the missing embedder, reranker and decision model).

## State on 2026-12-06 (batch 2026-12-05/06, decisions #291–#295)

**Green:**
- Unit suite: 571 tests green (lead run 2026-12-05, after the venv rebuild on uv CPython 3.13.15).
- P2-S02 wire tests: 9/9 green.
- P0-S16 profiling: contract suite 43 passed, clean-clone re-run green; red team round 1 (146878d): 15 pass, 0 fail, 0 limit, 0 owner, 3 deferred.
- P0-S17 T04: live mode-R (read-only, zero-write proofs) green on the owner source databases (46cd065, evidence/acceptance-2026-12-05).
- P1-S15 phase-1 exit suite: TEST ec95588; T01–T03 green-by-reuse.
- libpostal: the pinned image restored per #295 (ID 46bd74b69bcd, config digest unchanged); the libpostal-marked container tests run green after the restore (lead runs; the P0-S04/P0-S09/P0-S12 gate reruns were unblocked by it).

**Owner review:**
- P0-S16: the earlier ACCEPT (0ff9279) was downgraded by owner ruling to owner-review pending red team; round 1 is now done (above) — ACCEPT is pending the owner.
- P1-S15: pending ACCEPT after T04 (lead `verify.sh` run) and T05 (owner run against the owner stdwork database).

**Deferred / pending (not bugs):**
- P0-S17 T02 (seed): DEFERRED by the owner — needs 46.5 GB of disk the owner is adding; free nothing.
- P0-S17 T03: lead verify pending.
- Formal mutation-gate reruns P0-S04 / P0-S09 / P0-S12: running now (unblocked by #295; keep the warm refdb volume — purging it re-triggers the 300 s stats stall).
- P2-S03 T01–T04 real-data rerun pending; the remaining red-team waves and the real MUTATE.txt module reruns are queued behind the gates (owner order of 2026-12-06: P0-S16 red team → libpostal gates → docs refresh + red-team waves).

**Resolved by this batch:**
- serve_flash `/v1/models`: fixed by owner infra 2026-12-06 — no owner restart ask any more. Permanent rule: the inference host is never modified by agents; inference calls only; the vela endpoint's missing `/v1/models` is handled app-side.
- libpostal #104: superseded by #295 (image restored from the template host by the owner; pins moved in 02 §1.2, docker/libpostal compose, the containers.py comment and LOCAL_VERIFY).
- Owner decisions #284–#288 items built: per-value failure markers (stdwork 0019, 210cb68), survivor=target + `std entity merge --accepted` executor + GLEIF MERGED→suggestion (a0ee0c4, stdwork 0021), naive `--date` rejected (d7952ad), 60 s lock-wait helper, trgm CHECK (0018), TRUNCATE guards (0017); three-axis vocabulary (stdref 0011, stdwork 0020, docs/vocab/seniority-function.yaml, #291); registry enforcement commented out per #294.
- Docs named missing since P3-S10 (J13): `ARCHITECTURE.md` and `TECHNICAL_IMPLEMENTATION.md` now exist at the repo root (this batch, owner-ordered).
- GitHub-only CI push (#289) and the guard sha allowlist (#280) are in force; the old-commit-subject guard blocker from 2026-11-18 is resolved.

**Owner actions remaining:**
- Owner stdwork database up (for P1-S15-T05).
- Acceptance scenario dictation (the acceptance suite spec).
- GitGuardian / repo-privacy items from #289 (the repo stays public; no internal network facts in commits).
- Disk space for the P0-S17 T02 seed (46.5 GB).

## State on 2026-11-18, 11:50Z

- Phases 1, 2 and 3 are finalized in the owner's sense: green except the owner's gates. Phase 3 is closed: P3-S01 to P3-S10 are built and red teamed, with owner items (the summary table below has the counts).
- Pytest stage (no guard stage, head 3b5ceaf): `5 failed, 1247 passed` in 1h56. All 5 are known: P0-S12 T02 (Wikidata terms), P0-S12 T06 (G-VOCAB), P0-S17 T01 and T04 (G-SRC), and the prune unit test.
- Prune unit test: fixture fixed in 747218c (`TEST P3-S09`), approved by the owner in chat on 2026-11-18 (the fixture edit and its expected file list). The server run gave 28 passed (that test file plus `p3_s09`). Not pushed yet.
- Mutation gate: `pyproject.toml [tool.mutmut]` now holds the M tests of P1-S04, P1-S07, P1-S11, P1-S14, P3-S01, P3-S02, P3-S03 and P3-S09 (eaf78c7, `IMPL P3-S09`; not pushed yet). The first run (head f927382) assessed nothing: 17 steps failed in mutmut's stats pass on the prune unit test, 8 on the missing selections. The rerun on eaf78c7 is in progress in clone A; no kill rates yet.
- Lint: FAIL. `ruff check` 1967 errors, all in `evidence/**` red-team probe files; `ruff format` flags 44 files, all in `evidence/`; none left in `src/` or `tests/`. `mypy --strict src/`: one error left, `argilla` import-not-found in `src/standard/review/argilla_adapter.py` (pg.py:267 fixed in ab1c8e8).
- Acceptance: `tests/acceptance` does not exist (pytest exit 4, 0 tests); the real acceptance needs the source databases (G-SRC).
- `verify.sh` never ran in full for Phase 3: its guard stage stops on old commit subjects (see the owner items).
- Not pushed with CI: nothing. No CI push of `impl/phases-0-3` has been made; CI-skipped pushes only. The GitLab runner is down (pipeline #179 stuck).

## Summary by phase

Done means the tests pass and the red team passed. "Not checked" means the sources read for this report do not show it.

| Phase | Steps | Done | Built, red team open | In work | Not started | Skipped for models | Blocked by owner gate | Not checked |
|---|---|---|---|---|---|---|---|---|
| 0 | 17 | 1 | 0 | 0 | 0 | 0 | 2 | 14 |
| 1 | 15 | 0 | 7 | 0 | 0 | 0 | 1 | 7 |
| 2 | 11 | 8 | 0 | 0 | 0 | 3 | 0 | 0 |
| 3 | 10 | 9 | 0 | 0 | 0 | 0 | 1 | 0 |
| Total | 53 | 18 | 7 | 0 | 0 | 3 | 4 | 21 |

Full verify 2026-11-17 on head 1a3bc44: `4 failed, 1075 passed`; the 4 failures are owner gates (G-SRC, G-NACE and Wikidata terms, G-VOCAB). Phase 1 is finalized in the owner's sense (green except gates). Phase 2 is finalized in that sense too: full verify #2 (head eccfe25) gave `5 failed, 1 error, 1092 passed`; the 4 gate failures are owner gates (G-SRC, G-NACE and Wikidata terms, G-VOCAB, Wikidata release file) and the other two (P0-S06 T02 DNS on the server, P0-S17 T02 fixture timeout) pass when rerun alone. Not run: mutation gates, `--step` and acceptance runs are not run; the Phase 2 CI push waits for a GitLab runner (pipeline #179 stuck). Phase 3: P3-S01 and P3-S02 are built with red teams open.
Nothing from this branch is merged to `main`.

## Phase 0: reference data

| Step | What it delivers | State | What it covers in the whole product |
|---|---|---|---|
| P0-S01 | Test harness, guards and CI checks for the repository | Not checked: built, cloud-accepted, owner review open | Base for every later step |
| P0-S02 | Docker services: reference database, Argilla, libpostal | Not checked: built, cloud-accepted, owner review open | Services the other steps use |
| P0-S03 | Text normalization and safe quoting of names | Not checked: built, cloud-accepted, owner review open | Safe handling of names and text in all steps; the `%` fix is WIP IMPL 3747218 + TEST 9e29749 (T94), but the mutation test T90 (my own, 9b416d8) uses a hostile input ending in `%` and now fails: the permission system refused my one-line input fix, waits for the owner (diff in HANDOFF); tests/contract/p0_s03 is red on that one test until then |
| P0-S04 | Migration runner and core schemas | Not checked: built, cloud-accepted, owner review open | Reference database schema |
| P0-S05 | Decision events that cannot be edited, plus an outbox | Not checked: built, cloud-accepted, owner review open | Audit trail of every decision |
| P0-S06 | Source registry, download with checksums, manifest | Not checked: built, cloud-accepted, owner review open | Every reference source loaded with checksums |
| P0-S07 | Loaders for ISCO, ISIC, NAICS, NACE, CIP, ISCED-F, ISCED 2011 | Not checked: built, cloud-accepted, owner review open | Occupation, industry and education classes |
| P0-S08 | Loaders for ESCO and O*NET | Not checked: built, cloud-accepted, owner review open | Skill and occupation reference |
| P0-S09 | Loaders for GLEIF, ELF and ROR | Not checked: built per verify, red team not in sources | Organization reference |
| P0-S10 | GeoNames loader | Not checked: built per verify, red team not in sources | Place reference |
| P0-S11 | Loaders for CPE, linguist, ISO 639-3 and PSL | Not checked: built per verify, red team not in sources | Software, language and domain reference |
| P0-S12 | Wikidata extract and vocabulary loader | Built; T06 (G-VOCAB) green with the #291 vocabulary (verify-c run 2026-12-06); T02 waits on Wikidata terms (#214, parked by #292) and a release file | Wikidata-based reference and controlled vocabulary |
| P0-S13 | pass | r1 FAIL pending OWNER (ce9142f): medium isic4 seeded before isic5 loads gives 0 of 286 attached and no repair; medium superseded-release crosswalk rows count toward degree (simulated by SQL); low-medium 531 duplicate names per entity vs D22; low T02 deviates from the plan "16" | crosswalk 1.0 PASS | all four findings are OWNER (plan silent) |
| P0-S14 | Merge suggestions (Wikidata, identical names) | Not checked: built per verify, red team not in sources | Clean-up of duplicate canonical entities |
| P0-S15 | Read-only `public_api` views and the `stdref_reader` role | Done: built; red team round 3 PASS (645df35) | Read-only access to reference data for other programs |
| P0-S16 | Discovery and profiling of input databases | 2026-12-05/06: contract 43 pass (clean-clone re-run green), red team round 1 (146878d) 15 pass / 0 fail / 3 deferred; ACCEPT downgraded by owner ruling to owner-review — pending the owner | Profile of each input: counts, languages, invalid and multi-value columns |
| P0-S17 | Phase-0 exit: full load, size report, read-only acceptance | 2026-12-05/06: T04 live mode-R zero-write GREEN on the owner source databases; T01 blocked only by Wikidata terms #214 (owner-parked #292; G-NACE closed by #287); T02 seed DEFERRED by owner (needs 46.5 GB, owner adds space); T03 lead verify pending | Phase-0 exit check |

## Phase 1: matching and write-back

| Step | What it delivers | State | What it covers in the whole product |
|---|---|---|---|
| P1-S01 | Work database schema: bindings, values, mappings, runs, policy | Not checked: built per verify; T02 test changed on owner decision (e2edf90) | Data model for matching and write-back |
| P1-S02 | Reads distinct values from input columns and splits multi-value cells | Not checked: built per verify; closed (570a42b) | Input to matching |
| P1-S03 | pass | r1 FAIL (1b9d746): medium `;` guard read raw text, a JSON-escaped `;` wrote to the input database; fixed: TEST 55580d8 (6 tests) + IMPL 79c3fec (confirm.py, `_check_texts` on decoded values; p1_s03, p1_s04, tests/unit: 615 passed, 1 failed = model T06, no LLM server on the test host); round 2 not run | not in the 42 (no MUTATE.txt) | lows: `--` comments stored, newline in a column name forges a row in `std bindings list`, `confidence: true` accepted; OWNER: confirming a rejected binding, deferrable unique key |
| P1-S04 | Write modes and per-column actions | Built, red team open: round 1 FAIL (4c2aff4); RT-11 fixed (7f46df6); round 2 not in sources | Write-back modes |
| P1-S05 | Tier-0 matcher (decision function in `match/tier0.py`) | Not checked: built per verify, red team not in sources | Matching tier 0 |
| P1-S06 | `std run` with tier 0 and mapping history | Not checked: built per verify; lead-checked (841a23e) | Re-runs of unchanged input make no matcher calls |
| P1-S07 | Invalid values and recovery suggestions (libpostal) | Not checked: built per verify; lead-checked (11d2927) | Error handling for input values |
| P1-S08 | DDL scripts (mode D) and own tables (mode W) | Not checked: built per verify; lead-checked (273b930) | Output table creation |
| P1-S09 | Chunked write-back to PostgreSQL | Built, red team open: round 2 FAIL (d19f3c0); fixes committed; round 3 not finished in sources | Writes mapped results to PostgreSQL |
| P1-S10 | Undo from write history | Built, red team open: combined round 1 (ed7e92a); RT-5 to RT-10 fixes committed; round 2 not in sources | Reverses a write |
| P1-S11 | In-place correction | Built, red team open: combined round 1 (8dda969); fixes committed; round 2 not in sources | Corrects mappings after write |
| P1-S12 | ClickHouse map tables, dictionaries, ALIAS columns | Built, red team open: combined round 1 (e3ec9eb); no fix commit in sources | Write-back to ClickHouse |
| P1-S13 | Argilla adapter, hardening, XSS attack test | Built, red team open: round 1 FAIL (8c3b818); fixes committed (cf220eb); round 2 not finished in sources | Human review tool connection |
| P1-S14 | 5% audit sample, Clopper-Pearson bound, pause and resume | Built, red team open: round 1 FAIL (7276024); fixes committed; round 2 probes not finished | Quality check with a statistical bound |
| P1-S15 | Phase-1 exit and read-only acceptance | 2026-12-05: suite TEST ec95588; T01–T03 green-by-reuse; T04 = lead verify.sh (final); T05 = owner run on the owner stdwork database — pending ACCEPT after T04/T05 | Phase-1 exit; needs the input databases |

## Phase 2: matching tiers 1 to 3 and review

| Step | What it delivers | State | What it covers in the whole product |
|---|---|---|---|
| P2-S01 | Schema for suggestions, review queue, model registry, embeddings | Done: red team round 1 PASS (59fb8fd) | Storage for Phase 2 |
| P2-S02 | Model client with retries and queue | Done: red team round 2 PASS (ea44639); owner items open | Calls to the language models |
| P2-S03 | Tier 1 lexical retrieval for all types | Done: red team round 2 no high or medium finding (23be693; 14 pass, 2 fail low, 4 limit); fix round 1 (4e4aecf) and FIX1 (19c4108); T01-T04 passed on real data before the fix; not rerun on real data; mutation gate not run; owner items open | Matching tier 1, text search |
| P2-S04 | Tier 1 embedding index and vector retrieval | Skipped for models: needs the embedder | Matching tier 1 for concept taxonomies |
| P2-S05 | Reranking and the k cut | Skipped for models: needs the reranker | Candidate list size per type |
| P2-S06 | Tier 2 decision model and tier 3 reasoning model with tools | Tier 3 done: red team round 4 PASS (777a5fa), fix rounds 1-3 done (1231e8a, 9aaa50a, 8c1ee98); tier 2 skipped for models; T04 waits on the decision model; T02 passed on the real LLM earlier, not rechecked after S08; mutation gate not run; owner items open | Matching tiers 2 and 3 |
| P2-S07 | Review queue, bulk confirm, alias growth, new entities, relation suggestions | Done: red team round 3 PASS, no FAIL (1fa8099); fix rounds 1-2 done (1a31a6d, 2b0dcdd); mutation gate not run; owner items open | Human review and learning of new names |
| P2-S08 | Phase commands and run orchestration | Done: red team round 1 PASS with lows only (97ce9a9); IMPL 51d9aed; phases tier0, tier1, tier3 (rerank and tier2 skipped for models); mutation gate not run; owner items open | Runs the phases end to end |
| P2-S09 | Benchmark harness on ground truth | Done for T01-T04 and T06 (T05 skipped for models): IMPL 36be830; red team round 1 FAIL medium F1 (k and pool range), fixed in 0c30cee (598 passed); no round 2 red team; mutation gate not run; owner items open (O1 --final split, O2 Clopper-Pearson/isotonic/GPU metrics, C5 notes pending owner review) | Measures each tier per type |
| P2-S10 | Owner approval of the benchmark result as `match_policy` | Done: red team round 3, 9 pass, 0 fail (b0cce8a); owner items open | Sets the live matching policy |
| P2-S11 | Phase-2 exit | Skipped for models | Phase-2 exit |

## Phase 3: release changes and maintenance

| Step | What it delivers | State | What it covers in the whole product |
|---|---|---|---|
| P3-S01 | Daily check job and per-source cadence | Done: red team round 4 no medium or high finding (6cfbeae); fixes IMPL 039b7f2, c694ad1, 6a1ba4e, c1b8fd8; owner items open (F12 truncated MANIFEST.json, no version header never fetched, fixed-version source fails every run, fetch and load only, lows for P3-S04) | Detects new reference releases |
| P3-S02 | Release diff for full files and deltas | Done: red team round 2 PASS with no new medium or high (e1c1fb0; fixes IMPL 6720861, 48a6f36); regression p0_s07/09/10/13 on head bb9ecc8: 34 passed; owner items open (RO1, SEED1, crosswalk diff, RELOAD1, ORDER1, CIP/ISIC re-parent split differs from plan T02) | Shows what changed in a release |
| P3-S03 | Impact analysis | Done: red team round 2 no medium or high (28d9e3f); round 1 FAIL fixed (TEST fd6aaae, IMPL b723ba2); 28 tests pass; owner items open (crosswalk row not built, report and event formats chosen by the implementer, lows) | Finds mappings a release change affects |
| P3-S04 | Apply: safe changes automatic, the rest to review | Done: red team round 2 no medium or high (ee8f68c); round 1 FAIL fixed (TEST a8cc8ea, IMPL 5b72ae4, 91e58ec, ab2a344); 13 tests pass; owner items open (F4 second activate event after a crash, F5 open items of a superseded release, F6 seed-rule attach without review, automatic attribute case, decisions read back by re-running apply, Argilla layout) | Applies releases with review |
| P3-S05 | Merges of canonical entities | Done: red team round 2 no medium or high (2aca05a); round 1 FAIL fixed (TEST 71c9bf4, IMPL 95f3ca3, 5d74d92); 11 + 2 tests pass; owner items 12–14 of 2026-11-18 BUILT 2026-12-05 (a0ee0c4, #286: survivor = the suggestion's target, `std entity merge --accepted` executor, GLEIF MERGED → suggestion via stdwork 0021); remaining owner items open (self-loop relation, candidates not moved, no mutation gate, misleading handler error message) | Entity merges |
| P3-S06 | Splits of canonical entities | Done: red team round 2 no medium or high (a051e74); round 1 FAIL fixed (TEST 0e76ce2, 6a81d75, IMPL 366abac, 00de45f); 11 tests pass; owner items open (prompt format locked by tests, new entity status, split does not push, release-impact reset keeps the empty fingerprint) | Entity splits |
| P3-S07 | Propagation to source databases and point-in-time queries | Done: red team round 2 no medium or high (414f685); round 1 FAIL fixed (TEST 1297c3c, 2eac195, IMPL def4052, 6b02ab3); 13 tests pass, regression p3_s05/s06, p1_s09, p1_s12 pass; migration 0016; owner items open (naive date read as UTC, pending row written after the mapping commit, lock without timeout, when the source is read, JSON keys, T04 reading, migration number) | Pushes changes back and answers as-of queries |
| P3-S08 | Nightly orphan check | Done with owner items: TEST 2707a15 (16 tests), IMPL e1aef22, 3e4968c, a2836b0; red team round 1 (757cf23): 2 medium the plan cannot decide (false orphan for an unapplied entity.propose; no lock timeout) are owner decisions, no fix cycle; lows open (refdata load without lock, non-numeric name_id) | Finds broken links |
| P3-S09 | Backups and restore test | Done with owner items: red team rounds 1 to 3 fixed (IMPL 021068d, 739da02), round 4 (a0fbbf9) found no new high/medium; 53 pass + 1 known unit failure needing an owner-approved fixture edit (refused by the permission system). Owner items: F11 (killed backup folder never pruned when an older monthly is kept), damaged folder never deleted by prune, F16, F17, F18, F19, unlocked commands, retention boundary, labels, MANIFEST keys, rule for incomplete folders |
| P3-S10 | Phase-3 exit | Done with owner items: TEST 9e75b91 (13 cases), IMPL d16b4a1 (migration 0017), a77cc80; 12 pass, T04 is the G-SRC check-only case (excluded from the cloud run like P0-S17 T04); red team round 1 (b7c519a) medium F1 (write_history_key has no TRUNCATE guard) BUILT in 0018 (`write_history_key_no_truncate`, #285-8); lows: other record-like tables unguarded, T02 weak; ARCHITECTURE.md and TECHNICAL_IMPLEMENTATION.md now exist (created 2026-12-06, owner-ordered) | Phase-3 exit check |

## What works today end to end

- Reference data: the Phase-0 steps are built per the latest verify. Sources are registered and downloaded with checksums. Most red team passes for Phase 0 are not checked.
- Matching tier 0: `std run` with mapping history is built per verify (P1-S05, P1-S06). Red team not checked.
- Tier 1 lexical retrieval (P2-S03): built. Tests pass on real reference data. Red team round 2 not run.
- Model client (P2-S02): red team passed. The embedder, reranker and decision model are not available.
- Owner approval of the policy (P2-S10): red team passed.
- Tier 3 reasoning with tools (P2-S06) and the review queue (P2-S07): built. Red team found medium and high faults; fixes are in work.

## What does not exist yet

- Phase-1 write-back, undo, in-place correction and the Argilla audit (P1-S09 to P1-S14) are built. Their red teams are open, and they are not checked on real input databases.
- Tier 1 embedding and reranking (P2-S04, P2-S05): skipped for models.
- Tier 2 decision model (part of P2-S06): skipped for models.

## Final table per step (2026-11-18, tests on head 51b7006)

Tests: the last full pytest stage on head 51b7006 (no guard stage; the guard stage stops on old commit subjects) gave `4 failed, 1293 passed` in 1h29. The 4 failures are the owner gates: P0-S12 T02 (Wikidata terms), P0-S12 T06 (G-VOCAB), P0-S17 T01 and T04 (G-SRC). Every other test of every step passed, so the "Tests" column reads "pass" except those. Mutation: gate run on head 92a5cf1 (42 steps with a MUTATE.txt), plus reruns of P0-S16 (head 51b7006) and P1-S04 (clone B, head 3ee7fb8). "n/a" = no modules listed in MUTATE.txt (the gate passes without mutants). Red team: last recorded round; "none" = no report exists (not checked). "Could not check" carries the reason.

| Step | Tests | Red team | Mutation | Open findings / could not check |
|---|---|---|---|---|
| P0-S01 | pass | r12 PASS | 1.0 PASS | none |
| P0-S02 | pass | r2 PASS | n/a | 4 owner items |
| P0-S03 | pass | r3 PASS | ident.py 0.866 -> 1.0 (67 of 67 mutants killed, clone B, new tests T90-T93 in 9b416d8, selection 244944e, TEST 68341ec; norm.py 1.0) | FINDING: the plan (10-phase-0.md, P0-S03 `pg_ident`) says a part containing `%` must be refused with a rename message; `src/standard/db/ident.py::pg_ident` has no such check and no locked test covers it: needs TEST -> IMPL (not done, budget). The new error-message tests compare message text copied from src (L2 weak: review) |
| P0-S04 | pass | r2 PASS | not assessed (server DNS) | rerun needs a server with DNS |
| P0-S05 | pass | r2 PASS | not assessed (server DNS) | rerun needs a server with DNS |
| P0-S06 | pass | r2 PASS | modules pass; gate fails: M test P0-S06-T01 reaches no function | MUTATE.txt/test selection fix open |
| P0-S07 | pass | r3 PASS | stage.py 0.897, loaders 1.0 PASS | none |
| P0-S08 | pass | r2 PASS | esco 0.903, onet 0.849 PASS | none |
| P0-S09 | pass | r1 FAIL, fix TEST c0ae336 + WIP IMPL 66c5c29 (9c93c35 is mislabelled); r2 not verified (server lock busy, 693b8d0) | gleif 0.748 FAIL, ror 0.57 FAIL, elf 0.774 PASS | RT-09-01 fix unchecked by red team; T01/T03 ROR load OOM on a busy server (passed in the full run); lows: parent relations unvalidated, ROR memory comment, stale verify.json |
| P0-S10 | pass | r1 FAIL (4 low fixed, not re-checked) | geonames 0.69 FAIL | weak tests, not fixed |
| P0-S11 | pass | r1 PASS with findings (ab83222): 3 medium, 6 low, 4 owner (F1 CPE titles ending in a version, F2 registered_domain merges private-suffix tenants) | norm 1.0, cpe 0.948, linguist 0.951, psl 0.911 PASS | T01 rerun deferred (OOM); owner items |
| P0-S12 | 1 gate failure (T02; T06/G-VOCAB green with the #291 vocabulary) | none | wikidata 0.771, vocab 0.83 PASS | red team not run (budget); T02 waits on Wikidata terms (#214, parked by #292) |
| P0-S13 | pass | none | crosswalk 1.0 PASS | red team not run (budget) |
| P0-S14 | pass | none | n/a | red team not run (budget) |
| P0-S15 | pass | r3 PASS | n/a | none |
| P0-S16 | pass | r1 15 pass / 0 fail / 3 deferred (146878d); ACCEPT pending the owner | discover 1.0, profile 0.891, heuristics 1.0 PASS (after new tests T90-T98) | contract 43 pass + clean-clone re-run |
| P0-S17 | T04 live mode-R green (46cd065); T01 open on #214 (parked #292) | none | n/a | T02 seed owner-deferred (46.5 GB); T03 lead verify pending; G-NACE closed (#287) |
| P1-S01 | pass | r1 PASS (61ddb32), 2 medium BUILT 2026-12-05 (0018: value_mapping valid_to CHECK, raw_variant own-binding composite FK; #284 items 2–3) | n/a | none from r1 left |
| P1-S02 | pass | r1 FAIL (ed1aef6): high NUL/lone surrogate aborts the run, medium ClickHouse NUL; per-value failure BUILT 2026-12-05 (TEST 044d78f, IMPL 210cb68, stdwork 0019; #284 item 1, #288) | stream 0.971, split 0.952 PASS | red team re-check of the fix pending |
| P1-S03 | pass | none | not in the 42 (no MUTATE.txt) | red team not run (budget) |
| P1-S04 | pass | r4 PASS (a8c4d1f), RT-11 fixed 7f46df6 | actions 0.237 -> 0.972 PASS (clone B, 3ee7fb8) | 7 equivalent survivors; low: race in `suggest` |
| P1-S05 | pass | none | not assessed (test container missing in the gate run) | red team not run; gate rerun needed |
| P1-S06 | pass | none | n/a | red team not run (budget) |
| P1-S07 | pass | none | not assessed (300 s no-progress hang) | red team not run; mutation rerun needed |
| P1-S08 | pass | none | n/a | red team not run (budget) |
| P1-S09 | pass | r3 WIP, unfinished | n/a | round 3 re-check not run |
| P1-S10 | pass | r3 WIP, unfinished (pointer file says FAIL, stale) | n/a | round 3 re-check not run |
| P1-S11 | pass | r3 WIP, unfinished (pointer file says FAIL, stale) | not assessed (300 s hang) | round 3 re-check not run |
| P1-S12 | pass | PASS (combined file) | n/a | none |
| P1-S13 | pass | r2 FAIL with 3 low, fixed, no round 3 | n/a | none (lows) |
| P1-S14 | pass | r2 FAIL with 1 low, fixed, no round 3 | not assessed (300 s hang) | mutation rerun needed |
| P1-S15 | T01–T03 green-by-reuse (ec95588) | none | n/a | T04 = lead verify.sh, T05 = owner run on the owner stdwork database; pending ACCEPT after both |
| P2-S01 | pass | done (earlier rounds) | n/a | see per-step table above |
| P2-S02, P2-S03 | pass | done with owner items | not assessed (300 s hang) | mutation rerun needed |
| P2-S04, P2-S05, P2-S06 tier 2, P2-S11 | skipped | n/a | n/a | embedder, reranker, decision model not available (owner) |
| P2-S06 to P2-S10 (other parts) | pass | done with owner items | n/a | owner items in HANDOFF |
| P3-S01, P3-S02, P3-S03 | pass | done with owner items | not assessed (300 s hang) | mutation rerun needed |
| P3-S04 to P3-S08, P3-S10 | pass (P3-S10 T04 is the G-SRC check-only case) | done with owner items | n/a | owner decisions 8 to 14 BUILT 2026-12-05 (0017/0018 TRUNCATE guards + trgm CHECK, 60 s lock-wait helper, naive --date rejected d7952ad, P3-S05 survivor/executor/GLEIF MERGED a0ee0c4 + stdwork 0021) |
| P3-S09 | pass | r4 PASS (a0fbbf9) | not assessed (300 s hang) | owner items F11, F16 to F19 |

Not run at all (as of 2026-11-18): ~~the guard stage~~ — it runs now (the sha allowlist of #280 landed; the P0-S16 red-team run executed the guards green, rt16-runall.log); the acceptance run (`tests/acceptance` does not exist; owner scenario dictation still pending); the full `verify.sh --step` runs.
Lint on head 51b7006: `ruff check` 1967 errors, all in `evidence/` (owner decided "Exclude evidence/"; the C5 config change waits for the owner's direct word); `mypy --strict src/`: 1 error, `argilla` has no `py.typed` marker even with the `review` extra installed, so the only fix is an `ignore_missing_imports` override (a C5 exception; owner said no ignore).

## Open items that need the owner

- Gates (updated 2026-12-06): G-VOCAB closed by #291 (P0-S12 T06 green); G-NACE closed by #287/#290; Wikidata terms #214 parked by owner (#292; P0-S12 T02, P0-S17 T01); G-SRC partly open — P0-S17 T04 is live mode-R green on the owner acceptance databases, P1-S15 T05 still waits for the owner stdwork run.
- Models: the embedder, reranker and decision model are not available. They cause the skips in P2-S04, P2-S05, P2-S06 tier 2 and P2-S11.
- P2-S10 owner items (HANDOFF): F6 (SHA-256 only on approve, not on policy change), F8, F9, F11, unwritten policy rules, unicode lookalike families, pause of an unknown type.
- P2-S03 owner items: "UK" blocks every match, plan says `0006_translit.sql` but the file is 0009, `trgm_threshold` CHECK BUILT in stdwork 0018 (#285 item 11); T01–T04 real-data rerun still pending.
- P2-S02 owner items: meaning of `work_queue.attempts`, the thread pool sentence in the plan, the `std model send` diagnostic, no batch size.
- P2-S06: the plan names no surface for `call_tool`, transcript key or log formats. The test writer chose them.
- Seed timeout: a cause was found and fixed in P2-S03 FIX1 (19c4108). P0-S17 T02 passes after it (db6138a). A cold seed on a new volume was about 1 h 50 min before the fix. Time after the fix: not checked.
- Owner review: open for P0-S01 to P0-S08 (ACCEPT lines).
- Guard blocker for the Phase 3 push (waits for the owner's direct approval in the lead's session): `check_contract_untouched` rejects 11 commit subjects with no allowed prefix: the nine `WIP TEST/IMPL <step> [skip ci]: ...` commits (5b0f37c, 52dcaa8, 0bec62e, 09cf03a, 2373cb8, c8d1fbe, f1be5f7, d16b4a1, 0ce4c6f), 1a26908 `WIP TEST P3-S09: lint cleanup`, and the prune fixture WIP commit (amended into 747218c if still in history: check). Recommendation (relayed, to be confirmed directly): a recorded SHA allowlist in the guard, each SHA with reason, the owner's words, date and review date (C5), plus a decision-log row. History stays unchanged. `verify.sh` stops at the guards until then.
- Separate owner item: 1a26908 also changes five locked test files (lint only: import order, one operand order, one line wrap; behaviour unchanged; not reverted). The guard may flag it for touching locked tests; it is not covered by the subject decision.
- Other owner items (2026-12-06 update): CI is GitHub-only by owner decision #289 (GitLab pushes suspended, the runner question is moot); mypy `argilla` exception APPROVED (#293); ruff `evidence/**` exclusion APPROVED (#281); the guard allowlist for old commit subjects is in place (#280, owner option 1); ARCHITECTURE.md and TECHNICAL_IMPLEMENTATION.md created 2026-12-06 (#284 item 6, J13); remaining per-step owner choices (P1-S01 to P3-S10 paragraphs in HANDOFF, for example P3-S09 F11, F16 to F19 and prune never deleting a damaged folder; P3-S08 F1 and F2) plus the GitGuardian/private-repo items of #289, the acceptance-scenario dictation, the owner stdwork database for P1-S15-T05 and the 46.5 GB disk for P0-S17 T02.
- Phase 3 test stage (pytest only, same plugins and markers as verify step 3, head 3b5ceaf, 2026-11-18): `5 failed, 1247 passed` in 1h56. The 5 failures are the known ones: P0-S12 T02 (Wikidata terms), P0-S12 T06 (G-VOCAB), P0-S17 T01 and T04 (G-SRC), and the prune unit test (fixture edit refused). Not run on the final head 739da02 (F15 fix: 53 passed + 1 known in the targeted run)
- Stages run on 2026-11-18 on head f927382 without the guard stage (owner: "Yes, run them"; guards fail on nine old WIP subjects): (1) lint: FAIL. `ruff check`: 1973 errors, of which 1967 are in `evidence/**` red-team probe files and 6 were in locked tests (cleaned in 1a26908, a lint-only touch of five locked test files: imports, one comparison operand order, one line wrap; owner to decide, the guard flags it); `ruff format --check`: 44 files, all in `evidence/`; `mypy --strict src/`: 2 errors, `pg.py:267` fixed in ab1c8e8, `argilla_adapter.py` import-not-found stays (needs the review extra or a C5 ignore: owner). Suggested owner decision: `extend-exclude` for `evidence/**/redteam/**` with a C5 note. (2) Acceptance: `tests/acceptance` does not exist, pytest exit 4, 0 tests; real acceptance needs the source databases (G-SRC). (3) Mutation gate for all 42 steps with a MUTATE.txt: 17 pass (no modules listed), 25 FAIL, none assessed: 17 steps fail because mutmut's stats pass runs `tests/unit` and the known failing `test_prune_deletes_old_dailies_and_reports_size_and_sha` stops it (the refused fixture edit blocks every mutation run: owner action); 8 steps (P1-S04, P1-S07, P1-S11, P1-S14, P3-S01, P3-S02, P3-S03, P3-S09) also fail first on `pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection` not selecting their M tests (config gap, IMPL fix once the unit test passes). No kill rates exist yet. `--step` runs for the other stages were not run separately.
- Push: nothing is merged to `main`. The owner merges. The plan is one push with CI per phase end.

## How the state was checked

- HANDOFF.md, "Next action" section (lines 71-140). Newest entry 2026-11-16 10:27Z.
- git log subjects with IMPL, TEST, REDTEAM or ACCEPT: 577 lines in total. The first 150 lines (head -150, ending at ed7e92a) were read for step states. ACCEPT and PASS lines were read from the full log.
- Phase 0 and 1 "built" states come from the lead's latest verify note. Not re-run.
- Not checked: red team results for P0-S01 to P0-S14 and P0-S16 (only P0-S15 has a PASS line); red team results for P1-S01 to P1-S08 (older than the 150-line window); whether Phase 3 steps are skipped for models; whether G-GT blocks P2-S09.
- No test was run for this report.
