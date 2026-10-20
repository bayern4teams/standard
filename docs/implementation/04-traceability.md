# Traceability: decision → step → test

Every design decision and exit criterion, and where it is built and proven. A row with no test is a gap, and none should exist. A reviewer checks this file against the phase files at every phase end.

## Exit criteria (design.md §4)

| Criterion | Step | Tests |
|---|---|---|
| X0.1 All sources loaded with checksums | P0-S06…S12, P0-S17 | P0-S17-T01, P0-S07-T07, P0-S06-T02 |
| X0.2 Profile per DB: distinct counts, languages, invalid columns, multi-value columns | P0-S16, P0-S17 | P0-S16-T01…T07, P0-S17-T04 |
| X0.3 Names and vectors per type, size of `stdref` (handoff 05) | P0-S17, P2-S04 | P0-S17-T02, P2-S04-T01 |
| X1.1 Re-running unchanged input makes 0 matcher calls | P1-S06, P1-S15 | P1-S06-T01, P1-S15-T01 |
| X1.2 Write-back can be reversed from `write_history` | P1-S09, P1-S10 | P1-S10-T01…T03, P1-S15-T02 |
| X1.3 0 table clones | P1-S08, P1-S09, P1-S12 | P1-S08-T06, P1-S09-T02, P1-S12-T02, P1-S15-T03 |
| X2.1 Benchmark report per type | P2-S09, P2-S11 | P2-S09-T05, P2-S11-T01 |
| X2.2 Smallest k per type chosen | P2-S09, P2-S10 | P2-S11-T01, P2-S10-T01 |
| X3.1 A release import changes 0 mappings without a decision event | P3-S04, P3-S10 | P3-S04-T01, P3-S10-T01 |

## design.md decisions

| D | Topic | Steps | Tests |
|---|---|---|---|
| D1 | any PG/CH DBs → canonical IDs | P0-S16, P1-S02 | P0-S16-T01, P1-S02-T01 |
| D2 | no hardcoded schemas; env per DB | P0-S01, P0-S16 | P0-S01-T02, P0-S16-T02 |
| D3 | v1 entity types | P0-S04, P0-S13 | P0-S04-T07, P0-S13-T05 |
| D4 | open source, local | 02 §1; P0-S02 | P0-S02-T02, RT-NET-02 |
| D5 | 1% default, adjustable | P1-S01, P1-S14, P2-S10 | P1-S01-T04, P1-S14-T02, P2-S10-T01 |
| D6 | record-level ER not v1 | — (out of scope; L4) | — |
| D7 | skill ↔ technology linked | P0-S14 (proposals), P2-S07 (accepted in review → `relation.add`) | P0-S14-T06, P2-S07-T01 |
| D8 | column-type detection + human confirm | P1-S03 | P1-S03-T01…T04 |
| D9 | split only clear lists | P1-S02, P1-S03 | P1-S02-T03, P1-S03-T02 |
| D10 | invalid + recovery | P1-S05, P1-S07 | P1-S05-T09, P1-S07-T01 |
| D11 | context for orgs and ambiguous locations | P1-S01, P1-S05 | P1-S05-T03, T04, RT-RULE-11 |
| D12 | distinct values, streamed, no clones | P0-S16, P1-S02 | P0-S16-T05, P1-S02-T05, RT-RES-01 |
| D13 | `_std_id` + `_std_status`, canonical ID only | P1-S08, P1-S09, P1-S12 | P1-S09-T01, P1-S12-T01 |
| D14 | PG chunked UPDATE; CH ALIAS + dictionary | P1-S08, P1-S09, P1-S12 | P1-S08-T01…T03, P1-S09-T02, P1-S12-T02 |
| D15 | arrays for multi-value | P1-S08, P1-S09, P1-S12 | P1-S09-T05, P1-S12-T05 |
| D16 | per-column actions, human-confirmed | P1-S04 | P1-S04-T03 |
| D17 | in-place rules | P1-S11 | P1-S11-T01…T05 |
| D18 | automatic propagation | P3-S07 | P3-S07-T01…T03 |
| D19 | write modes D/W/R | P1-S04, P1-S08 | P1-S04-T01, T02, P1-S08-T04 |
| D20 | one server, stdref + stdwork | P0-S02, P0-S04 | P0-S02-T04, T05 |
| D20a | no cross-DB FK; outbox; backups together | P0-S05, P3-S08, P3-S09 | P0-S05-T02…T06, P3-S08-T01…T03, P3-S09-T01, T02 |
| D20b | read-only role + public views | P0-S15 | P0-S15-T01…T04, RT-SEC-04 |
| D21 | sources per type, Wikidata extract | P0-S06…S12 | P0-S06-T01, P0-S12-T02 |
| D22 | names once per entity, name types | P0-S04, P0-S13 | P0-S13-T05 |
| D23 | daily check, cadence, stage→validate→diff→impact→apply | P0-S07, P3-S01…S04 | P3-S01-T01, P3-S03-T01, P3-S04-T01 |
| D24 | plain folder + checksums | P0-S06 | P0-S06-T02, T03 |
| D25 | backbone + measured slots | P1-S05, P2-S03…S06, P2-S10 | P2-S08-T01, P2-S10-T01 |
| D26 | AI only suggests; different families; tier 3 blind to tier 2 | P2-S06, P2-S11 | P2-S06-T03, T04, P2-S11-T03, RT-RULE-01…03 |
| D27 | match types | P1-S01, P2-S06 | P1-S01-T01, P2-S06-T01 |
| D28 | OpenAI-compatible serving, retries, queue, sequential phases | P2-S02, P2-S08 | P2-S02-T07, T08, P2-S08-T02 |
| D29 | review, bulk confirm, alias growth, 5% audit | P1-S13, P1-S14, P2-S07 | P1-S13-T05, P1-S14-T03, P2-S07-T02, T03 |
| D30 | ground truth | handoff 01; P2-S09 | P2-S09-T02, T03 |
| D30a | owner approves benchmark; downloads per model | P2-S10; 90-owner-actions §5 | P2-S10-T01…T03 |
| D31 | CLI and program triggers, no real-time API | 02 §4 | P0-S01-T11 (the CLI exists) |
| D32 | pg_trgm + pgvector; vectors only for concept taxonomies | P2-S03, P2-S04 | P2-S04-T03, T04 |
| D33 | IDs never reused; merge → redirect; split → review; point in time | P0-S04, P3-S05…S07 | P0-S13-T10, P3-S05-T01…T04, P3-S06-T01, P3-S07-T04 |
| D34 | append-only decision log | process (P1 rule, 00-README stage 9) | — (documentation rule; checked in PR review) |
| D35 | everything recorded forever | P0-S04, P0-S05, all steps | P0-S04-T04, T08, P3-S10-T03, RT-DATA-03 |

## Decision-log rows that shape code (selection; every other row is covered by the D-rows above)

| # | Topic | Steps | Tests |
|---|---|---|---|
| #8 | unmatched never auto-approved | P1-S05 | P1-S05-T05 |
| #9 | no population for locations | P0-S10, P1-S05 | P0-S10-T02, RT-RULE-04 |
| #12, #120 | global and scoped aliases | P1-S05, P2-S07 | P1-S05-T06, P2-S07-T01, RT-RULE-08 |
| #13 | stored, scoped rejections | P1-S05, P2-S07 | P1-S05-T07, P2-S07-T05 |
| #15 | single approver | P2-S07 | P2-S07-T01 (new_entity path) |
| #37 | column naming | P0-S03, P1-S04 | P0-S03-T05, P1-S04-T04 |
| #45 | in-place only for exact | P1-S11 | P1-S11-T01, RT-RULE-07 |
| #61 | smallest k | P2-S09 | P2-S09-T01 |
| #62 | different families | P2-S06 | P2-S06-T03 |
| #64 | default "not exact" | P2-S06 (`none` when no exact) | P2-S06-T01 |
| #83 | brand → parent legal entity only with context | P1-S05 (org rule) | P1-S05-T04 |
| #100 | test integrity | 03; P0-S01 | P0-S01-T04…T08, RT-GUARD-* |
| #104 | libpostal image reuse | P0-S02 | P0-S02-T06 |
| #105 | Argilla hardening | P1-S13 | P1-S13-T02, T03, RT-SEC-03 |
| #106 | mutation gate | 03 §6 | P0-S01-T09, RT-ALL-02 |
| #112, #124 | seeding, 1:1 attach, chains | P0-S13 | P0-S13-T01…T03, T09 |
| #114 | job-title entities | P2-S07 | P2-S07-T01 |
| #115, #125 | trusted names | P0-S13 | P0-S13-T05, T08 |
| #116 | real releases in tests | 03 §9 | P0-S07…S12 tests |
| #117, #126 | ClickHouse map table, chained context | P1-S08, P1-S12 | P1-S08-T03, P1-S12-T04 |
| #119 | autovacuum wait in mode D | P1-S09 | P1-S09-T04 |
| #121 | invalid handling | P1-S05, P1-S07 | P1-S05-T09, P1-S07-T01 |
| #122 | backups | P3-S09 | P3-S09-T01…T04 |
| #123 | O*NET own entities | P0-S13, P1-S05 | P0-S13-T02, T03, P1-S05-T02 |
| #127 | audit pause on the lower bound | P1-S14 | P1-S14-T01, T02, T04 |
| #128 | row key for in-place | P1-S03, P1-S04 | P1-S03-T07, P1-S04-T03 |
| #129 | CIP → ISCED-F proposals | P0-S07, P0-S14 | P0-S14-T05 |
| #130 | one phase per command | P2-S08 | P2-S08-T01, T02 |
| #131 | cloud plus local, deferral classes | P0-S01 | P0-S01-T13 |
| #132 | one work branch, commit prefixes | P0-S01 | P0-S01-T12 |
| #133 | Argilla memory-lock limit removed | P0-S02 | P0-S02-T01, T07 |
| #134 | building on deferred checks | 60-cloud-run.md §6 (process, no code) | — |
| #135 | CI container-test trigger | P0-S01 | `.github/workflows/tests.yml` (03 §12) |
