# Status report: phases 0 to 3 of the standardization platform

The platform maps input databases to one set of reference entities, then writes the result back.
Phase 0 builds the reference data. Phase 1 builds matching and write-back for one tier. Phases 2 and 3 build the other matching tiers and the release-change handling.

Built and tested: 20 of 53 steps.
Phase 0: 17 of 17 built and tested.
Phase 1: 3 of 15 built and tested, 2 in progress, 9 not started, 1 waits on the owner.
Phase 2: 0 of 11 built.
Phase 3: 0 of 10 built.
Nothing from this branch is merged to `main`.

## Phase 0: reference data

| Step | What it delivers | State | What it covers in the whole product |
|---|---|---|---|
| P0-S01 | Test harness, guards and CI checks for the repository | Built and tested | Base for every later step |
| P0-S02 | Docker services: reference database, Argilla, libpostal | Built and tested | Services the other steps use |
| P0-S03 | Text normalization and safe quoting of names | Built and tested | Safe handling of names and text in all steps |
| P0-S04 | Migration runner and core schemas | Built and tested | Reference database schema |
| P0-S05 | Decision events that cannot be edited, plus an outbox | Built and tested | Audit trail of every decision |
| P0-S06 | Source registry, download with checksums, manifest | Built and tested | Every reference source loaded with checksums |
| P0-S07 | Loaders for ISCO, ISIC, NAICS, NACE, CIP, ISCED-F, ISCED 2011 | Built and tested | Occupation, industry and education classes |
| P0-S08 | Loaders for ESCO and O*NET | Built and tested | Skill and occupation reference |
| P0-S09 | Loaders for GLEIF, ELF and ROR | Built and tested | Organization reference |
| P0-S10 | GeoNames loader | Built and tested | Place reference |
| P0-S11 | Loaders for CPE, linguist, ISO 639-3 and PSL | Built and tested | Software, language and domain reference |
| P0-S12 | Wikidata extract and vocabulary loader | Built and tested | Wikidata-based reference and controlled vocabulary |
| P0-S13 | Seeding of canonical entities, links and trust | Built and tested | The canonical entity list that matching points to |
| P0-S14 | Merge suggestions (Wikidata, identical names) | Built and tested | Clean-up of duplicate canonical entities |
| P0-S15 | Read-only `public_api` views and the `stdref_reader` role | Built and tested | Read-only access to reference data for other programs |
| P0-S16 | Discovery and profiling of input databases | Built and tested | Profile of each input: counts, languages, invalid and multi-value columns |
| P0-S17 | Phase-0 exit: full load, size report, read-only acceptance | Built and tested | Phase-0 exit check |

## Phase 1: matching and write-back

| Step | What it delivers | State | What it covers in the whole product |
|---|---|---|---|
| P1-S01 | Work database schema: bindings, values, mappings, runs, policy | Built and tested | Data model for matching and write-back |
| P1-S02 | Reads distinct values from input columns and splits multi-value cells | In progress | Input to matching; long-value fix (hash-based keys) under way |
| P1-S03 | Detects the type of each input column; a person confirms | Built and tested | Column step before matching |
| P1-S04 | Write modes and per-column actions | In progress | Write-back modes; tests written, code not started |
| P1-S05 | Tier-0 matcher (decision function in `match/tier0.py`) | Built and tested | Matching tier 0 |
| P1-S06 | `std run` with tier 0 and mapping history | Not started | Re-runs of unchanged input make no matcher calls |
| P1-S07 | Invalid values and recovery suggestions (libpostal) | Not started | Error handling for input values |
| P1-S08 | DDL scripts (mode D) and own tables (mode W) | Not started | Output table creation |
| P1-S09 | Chunked write-back to PostgreSQL | Not started | Writes mapped results to PostgreSQL |
| P1-S10 | Undo from write history | Not started | Reverses a write |
| P1-S11 | In-place correction | Not started | Corrects mappings after write |
| P1-S12 | ClickHouse map tables, dictionaries, ALIAS columns | Not started | Write-back to ClickHouse |
| P1-S13 | Argilla adapter, hardening, XSS attack test | Not started | Human review tool connection |
| P1-S14 | 5% audit sample, Clopper-Pearson bound, pause and resume | Not started | Quality check with a statistical bound |
| P1-S15 | Phase-1 exit and read-only acceptance | Waits on owner | Phase-1 exit; needs the input databases |

## Phase 2: matching tiers 1 to 3 and review

| Step | What it delivers | State | What it covers in the whole product |
|---|---|---|---|
| P2-S01 | Schema for suggestions, review queue, model registry, embeddings | Not started | Storage for Phase 2 |
| P2-S02 | Model client with retries and queue | Not started | Calls to the language models |
| P2-S03 | Tier 1 lexical retrieval for all types | Not started | Matching tier 1, text search |
| P2-S04 | Tier 1 embedding index and vector retrieval | Not started | Matching tier 1 for concept taxonomies |
| P2-S05 | Reranking and the k cut | Not started | Candidate list size per type |
| P2-S06 | Tier 2 decision model and tier 3 reasoning model with tools | Not started | Matching tiers 2 and 3 |
| P2-S07 | Review queue, bulk confirm, alias growth, new entities, relation suggestions | Not started | Human review and learning of new names |
| P2-S08 | Phase commands and run orchestration | Not started | Runs the phases end to end |
| P2-S09 | Benchmark harness on ground truth | Not started | Measures each tier per type |
| P2-S10 | Owner approval of the benchmark result as `match_policy` | Not started | Sets the live matching policy |
| P2-S11 | Phase-2 exit | Not started | Phase-2 exit |

## Phase 3: release changes and maintenance

| Step | What it delivers | State | What it covers in the whole product |
|---|---|---|---|
| P3-S01 | Daily check job and per-source cadence | Not started | Detects new reference releases |
| P3-S02 | Release diff for full files and deltas | Not started | Shows what changed in a release |
| P3-S03 | Impact analysis | Not started | Finds mappings a release change affects |
| P3-S04 | Apply: safe changes automatic, the rest to review | Not started | Applies releases with review |
| P3-S05 | Merges of canonical entities | Not started | Entity merges |
| P3-S06 | Splits of canonical entities | Not started | Entity splits |
| P3-S07 | Propagation to source databases and point-in-time queries | Not started | Pushes changes back and answers "as of" queries |
| P3-S08 | Nightly orphan check | Not started | Finds broken links |
| P3-S09 | Backups and restore test | Not started | Backup and recovery |
| P3-S10 | Phase-3 exit | Not started | Phase-3 exit |

## What works today end to end

- Reference data: sources are registered and downloaded with checksums. The Phase-0 loaders run and seed the canonical entity list. Merge suggestions and read-only views exist.
- Input profiling: an input database can be profiled (P0-S16).
- Decisions: decision events are recorded and cannot be edited. Events can be applied through the CLI (P0-S05).
- Column detection: a binding can detect and confirm column types (P1-S03).
- Values: distinct values can be streamed and multi-value cells split (P1-S02, long-value fix still open).
- Tier 0: the matcher decision function exists and has tests (P1-S05). No command runs it on a whole input yet.

## What does not exist yet

- No run that maps a whole input database (`std run` is P1-S06).
- No write-back to PostgreSQL or ClickHouse. The results are not written to any target.
- No undo, no in-place correction, no audit sample.
- No Argilla review connection.
- No matching tiers 1 to 3 and no review queue.
- No release diff, impact analysis, merges, splits, propagation, point-in-time queries, orphan check or backup test.

## Open items that need the owner

- Phase-0 gates: NACE data (P0-S07), Wikidata and QLever (P0-S12), the seniority vocabulary file (P0-S12), and the input database block (P0-S17). These cause the 10 failures of the Phase-0 full verify.
- Input databases: P1-S15 and the Phase-0 read-only acceptance wait on them.
- GPU models: one P1-S03 test needs an LLM endpoint. Phase 2 needs the owner to start the models (G-GPU) and export ground truth (G-GT).
- Seed timeout: on a freshly built test database the reference seed runs longer than the 1-hour test timeout; a second run finishes it. The Phase 1 verify must allow for this.
- Seed timeout: the first seed run on a new volume may hit the 3600 s timeout. A re-run may be needed. The lead kept the timeout.
- Phase-1 full verify and red-team round: not run yet.
- Merge: nothing is merged to `main`. The owner merges.

## How the state was checked

Taken from the run handoff (`docs/implementation/cloud/HANDOFF.md`) and the repository on 2026-11-12. Not re-tested for this report. Counts and states come from the lead's note of the same date and from the handoff rows.
