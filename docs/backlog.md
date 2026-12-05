# Backlog: work outside the design sessions

Everything that must still happen, who owns it and where its instructions are. Update this file with the status of each item.

## Now (before or in parallel with implementation)

| # | Item | Owner | Instructions | Depends on | Status |
|---|---|---|---|---|---|
| B1 | Repository housekeeping: run generic prompt 1, then the extra housekeeping prompt | owner → agent | owner's `agent-prompts/1-…` + the housekeeping prompt (given in chat on 2026-10-19) | — | open |
| B2 | Provide the list of input databases + read-only credentials | owner | `ground-truth-guide.md` §3.3, `design.md` D2/D19 | — | open |
| B3 | Verify unverified sources and licences | agent | `docs/handoffs/02-verify-sources.md` | — | open |
| B4 | Manual ESCO v1.2.1 download (email form) | human | `reference-data-setup.md` §4.1 | — | open |
| B5 | Build ground truth (300 per type) + baseline benchmark | agent + human | `docs/handoffs/01-ground-truth.md` → `ground-truth-guide.md` | B2, B4 | open |
| B6 | Draft the seniority + job-function vocabulary for owner approval | agent → owner | `docs/handoffs/03-seniority-function-draft.md` | — | open |
| B7 | Write the Phase 0 implementation plan | design session | done: phases 0–3 in [docs/implementation/](implementation/00-README.md) (supersedes handoff 05) | — | done 2026-10-20 |
| B8 | Measure reviewer capacity (decisions per day) | human | during B5 (Argilla timestamps) | B5 | open |

## Later (after code exists or in later versions)

| # | Item | Owner | Instructions / reference | Trigger |
|---|---|---|---|---|
| L1 | Run generic prompts 2 (docs from code) and 3 (ponytail) | owner → agent | owner's `agent-prompts/` | implementation started |
| L2 | User-facing search (S5) | DBA | `docs/handoffs/04-dba-user-search.md` → `search-architecture.md` | `stdref` populated |
| L3 | Full Wikidata dump instead of the extract | dev | `reference-data-setup.md` §1 | a later version |
| L4 | Record-level entity resolution module (company dedup, Splink) | dev | `design.md` D6 | a later version |
| L5 | Agent reviewer that decides on its own; needs its own proof against ground truth | dev | `matching-architecture.md` §4 | enough labels |
| L6 | Improvement loop: fine-tune embedder/reranker from reviews (option D) | dev | `matching-architecture.md` §3 | enough labels |
| L7 | Real-time API | dev | `design.md` D31 | a real-time caller appears |
| L8 | Second GPU or smaller models | owner | `design.md` D28 | measured run times too slow |
| L9 | Separate search engine (Meilisearch / OpenSearch) | dev / DBA | `search-architecture.md` §0 | measured recall or latency too low |
| L10 | NAICS 2027 (Jan 2027), NACE 2.1 / ISIC 5 transitions, CIP 2030 | dev | `reference-data-setup.md` §6 | source releases |
| L11 | Wikidata re-enable: P0-S12 T01/T02 fetch path + #214 WDQS-v2 endpoint migration (owner parked it 2026-12-03, decision #292 - 'for now forget Wikidata') | owner | `docs/decision-log.md` #291-#292 | owner lifts the park |
