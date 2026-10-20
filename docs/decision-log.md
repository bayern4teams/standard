# Decision Log

Every design decision taken in the design conversations (2026-10-12 → 2026-10-19), **including rejected options and the reason they were rejected**.

- "Owner" = the project owner (user).
- "Rec." = recommended by the assistant.
- Decision IDs `D#` refer to `design.md`.
- **Append-only:** new decisions get new rows. A changed decision gets a new row that says `supersedes #n`. Old rows are never edited.

## Scope and principles

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 1 | 10-12 | Input | Normalized values from **any** PostgreSQL and ClickHouse DB; no fixed schema or fields (D2) | fixed schema (the owner's databases vary) | Owner |
| 2 | 10-12 | Entity type source | From the column/binding or an explicit field; flag when missing; never guess silently | classifying every value independently (wrong type, e.g. "Python" as tech in a skill column) | Owner |
| 3 | 10-12 | Context | Use available context (other columns); optional; never force a match | mandatory context (often absent) | Owner |
| 4 | 10-12 | Canonical ID | Platform-owned stable ID; external IDs stored as mappings (D33) | using an authority's ID as canonical (dependency on one provider) | Owner, Rec. |
| 5 | 10-12 | Authorities | No rigid precedence; source-specific IDs, provenance, typed crosswalks | fixed ESCO > ISCO > O*NET hierarchy (they differ in level of detail) | Owner |
| 6 | 10-12 | Job titles | Keep the full title; link to occupation, seniority and function | collapse to occupation only (loses seniority) | Owner, Rec. |
| 7 | 10-12 | Hierarchies | Relations with provenance (skill→category, city→region→country, subsidiary→parent, title→occupation…) | flat names only | Owner |
| 8 | 10-12 | Unmatched values | Never auto-approved; stored with candidates; provisional entity possible | auto-creating approved entities | Owner |
| 9 | 10-12 | Locations | Most specific level the evidence supports; ambiguous → candidates for review | choosing by population (no evidence) | Owner |
| 10 | 10-12 | Organizations | Legal entity, brand, parent and subsidiary kept distinct, with relations | merging by shared name | Owner |
| 11 | 10-12 | Precision | Precision first; exact unambiguous aliases may auto-resolve; other methods need validated thresholds | high recall with errors | Owner |
| 12 | 10-12 | Aliases | Global + scoped (context-aware) aliases; ambiguous abbreviations never universal | one global alias list | Owner |
| 13 | 10-12 | Rejections | Stored with reviewer, time, reason, context, versions; scoped | forgetting rejections (same bad candidate repeated) | Owner |
| 14 | 10-12 | Record-level ER | Separate module, not v1 (D6) | mixing record dedup into value standardization | Owner |
| 15 | 10-12 | Approval | Single approver; no second approver | dual approval | Owner |
| 16 | 10-12 | Edits | Approved mappings may change, with history | immutable approvals | Owner |
| 17 | 10-12 | Releases | Never blindly overwrite; stage → diff → impact report → policy | overwrite on each release | Owner |
| 18 | 10-12 | Merge/split | Merge → redirect; split → reviewed reassignment, never a guess | redirecting a split to one arbitrary entity | Owner |
| 19 | 10-12 | Point in time | Must be able to answer "what did X map to on date D" | current state only | Owner |
| 20 | 10-12 | Tenancy | Internal only, single tenant | multi-tenant | Owner |
| 21 | 10-12 | Commercial | Not a commercial product | — | Owner |
| 22 | 10-12 | Stack | Python, PostgreSQL, ClickHouse; local; GPUs available | — | Owner |
| 23 | 10-18 | Open source | Every component open source and served locally | proprietary or SaaS components | Owner |
| 24 | 10-19 | v1 scope | All six entity types in v1 (+ locations, countries, languages as context) | staged types (owner wants all in v1) | Owner |
| 25 | 10-18 | Skill vs technology | Two linked entities | one entity with two roles (mixes "knows Python" with "uses Python") | Owner, Rec. |
| 26 | 10-19 | Model licences | Non-commercial model licences acceptable for internal use; permissive equivalent preferred | OSI-only (owner accepts NC for internal use) | Owner |

## Input handling

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 27 | 10-18 | Column types | App suggests column types; a human confirms; agents later (D8) | manual config per DB (doesn't scale); fully automatic (one wrong guess corrupts a whole column) | Owner, Rec. |
| 28 | 10-18 | Invalid values | Mark invalid and report, **and** try to recover from other columns (D10) | mark only; recover only | Owner |
| 29 | 10-18 | Multi-value cells | The platform splits only clearly-list formats (JSON arrays); unclear cells flagged (D9) | normalization step must split (inputs not under the owner's control) | Owner, Rec. |
| 30 | 10-18 | Connections | Per-database connections in env files with examples and setup commands | hardcoded connections | Owner |
| 31 | 10-18 | Resources | Distinct values, streamed; no table clones; no full RAM loads (D12) | CTAS + swap, VACUUM FULL, pg_repack (≥1× extra disk) | Owner, research |

## Output and write-back

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 32 | 10-19 | Where results go | Written into the source tables (D13). **Supersedes** the assistant's recommendation of a mapping table + views. | mapping table + views (owner needs the ID in the row) | Owner |
| 33 | 10-19 | Internal IDs | Never changed under any condition | — | Owner |
| 34 | 10-19 | Actions per column | App suggests (add ID columns / in-place correction); a human confirms (D16) | fixed per type; hand-written config | Owner |
| 35 | 10-19 | Original values | Saved in the app's history table before any in-place change (D17) | extra column in the source (storage); discarding (no undo) | Owner |
| 36 | 10-19 | IDs written | Only the canonical ID; external IDs come from the reference DB | canonical + chosen external IDs; all external IDs (storage, new columns per source) | Owner |
| 37 | 10-19 | Column naming | `<col>_std_id`, `<col>_std_status` | configurable / per-column names | Owner |
| 38 | 10-19 | Pending values | ID empty + status column | ID empty only (reason invisible in the source) | Owner |
| 39 | 10-19 | Multi-value IDs | Arrays: `bigint[]` / `Array(UInt64)` + status array (D15) | side table (breaks "ID in the row"); first value only (loses data) | Owner, Rec. |
| 40 | 10-19 | ClickHouse write-back | ALIAS column via dictionary (0 bytes, no rewrite) (D14) | physical column filled by mutation (rewrites data) | Owner, Rec. |
| 41 | 10-19 | Propagation | Later changes rewrite already-written rows automatically (D18) | confirm first; never propagate | Owner |
| 42 | 10-19 | Correction language | en-US | same language; per-column choice; en-GB | Owner |
| 43 | 10-19 | Proper names | Official registered name (never translated) | English common name; no in-place for orgs | Owner |
| 44 | 10-19 | No English name | Keep the original, write the ID only (rec. after the research on real products) | machine translation (wrong names); review to add English | Owner, Rec. |
| 45 | 10-19 | In-place condition | Only for proven-exact matches (D17) | always overwrite (would replace specific with broader) | Owner, Rec. |
| 46 | 10-19 | Name variants | Stored once per entity (legal/common/short/full/former + language), read through views (D22) | name columns in every source row (storage × rows) | Owner, Rec. |
| 47 | 10-19 | Write modes | Per database, auto-detected, human-confirmed; default **D** (DBA-prepared DDL, column-level UPDATE) (D19) | default W (owner-level rights); one global rule | Owner, Rec. |

## Reference data and storage

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 48 | 10-18 | Object store | Plain folder + checksums (D24) | MinIO (community edition archived Feb 2026); SeaweedFS / Garage (an unneeded service) | Owner, Rec. |
| 49 | 10-19 | Alias / reference DBs | Built and populated by this app (only the normalized DB exists today) | — | Owner |
| 50 | 10-19 | Sources | Per type, as in `reference-data-setup.md` §1 | full Wikidata dump (156 GB, later version); OpenAlex (duplicates ROR); Natural Earth (not needed); OpenCorporates, SO tags, Lightcast, Wappalyzer (licence) | Rec., Owner |
| 51 | 10-19 | Wikidata | SPARQL **extract** in v1; full dump in a later version (mentioned in plan and architecture) | full dump in v1; no Wikidata at all | Owner |
| 52 | 10-19 | Update schedule | One daily check job; per-source interval = the source's publication cadence (evidence in the setup doc §6) | a single fixed interval for all | Owner, Rec. |
| 53 | 10-19 | ESCO download | Manual (the form emails a link); the app alerts a person | scripted download (impossible) | fact |
| 54 | 10-19 | ISCED-F 2013 | Eurostat SDMX codelists (ISCEDF13, ISCED11) | manual transcription; Wikidata (P12446 has only 2 uses); skip | Rec. |
| 55 | 10-19 | Docker | Docker Compose, **separate files** per service (refdb, argilla) | native install; one combined compose file | Owner |
| 56 | 10-19 | Reference server | New dedicated PostgreSQL **17** + pgvector | the existing PostgreSQL 16 server | Owner |
| 57 | 10-19 | DB layout | **Two databases on one server**: `stdref` (reused by other projects) + `stdwork` (D20–D20b) | one DB with two schemas (Rec.; rejected because other projects reuse the reference DB); two servers | Owner |

## Matching

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 58 | 10-19 | Architecture | **Fixed backbone + measured slots**: tier 0 rules → tier 1 retrieval → tier 2 decision model → tier 3 reasoning LLM → review (D25) | dictionary only (no meaning matching); decision-model-first (unproven models); ensemble everywhere (cost, complexity); A without slots | Owner, Rec. |
| 59 | 10-19 | Who approves | Only tier 0 (deterministic) auto-approves; AI tiers only suggest (D26) | AI tiers approve when certified | Owner |
| 60 | 10-19 | Reasoning tier | May think and search our reference data via tools; no internet | think only; internet search (data leaves; not reproducible) | Owner |
| 61 | 10-19 | Candidates to the LLM | As few as possible: the smallest k that keeps the right answer ≥99% (measured) | fixed large k | Owner |
| 62 | 10-19 | Model families | Tiers use different base families | choose purely by benchmark (correlated errors) | Owner |
| 63 | 10-19 | Match types | `exact`, `value_narrower`, `value_broader`, `related`, `none` (D27) | SKOS broadMatch/narrowMatch (easy to read backwards) | Owner |
| 64 | 10-19 | Exact verification | authority label → token comparison → LLM suggestion → reviewer; default "not exact" | — | Owner |
| 65 | 10-19 | Serving | llama.cpp + vLLM now, SGLang possible later → OpenAI-compatible API + decision-model adapter (D28) | a single engine | Owner |
| 66 | 10-19 | GPU | Shared 80 GB+ via tunnel; timeouts + retries; when retries run out → queue and continue | fail the run; wait forever | Owner |
| 67 | 10-19 | GPU phases | Sequential model phases per batch; speed measured first, more GPUs if the numbers require it | all models loaded at once (memory > 80 GB; only helps real-time) | Owner |
| 68 | 10-19 | Error target | 1% default, adjustable per type (D5) | 1% everywhere (some types can't be verified at 1% given human disagreement) | Owner |
| 69 | 10-19 | Audit | 5% random audit of auto-approvals | 2% (slower certification); fixed number per run | Owner |
| 70 | 10-19 | Review | Argilla; bulk confirm allowed (D29) | CLI only; one-by-one only | Owner |
| 71 | 10-19 | Run time | No time limit per batch run | overnight limit; GPU-hour budget | Owner |
| 72 | 10-19 | Real-time | None in v1 (D31) | real-time API | Owner |
| 73 | 10-19 | Run triggers | Manual command + called by another program | schedule only | Owner |
| 74 | 10-19 | Seniority / job function | The app ships a draft list; the owner approves; changes via review | owner supplies the list; skip in v1 | Owner |

## Ground truth and benchmark

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 75 | 10-19 | Size | Start with 300 per type; grows via reviews and audits | ~1000 upfront; 3% target first | Owner |
| 76 | 10-19 | Timing | In parallel with app development | after the reference DB is built | Owner |
| 77 | 10-19 | Labels point to | Authority IDs (ESCO URI, LEI, GeoNames ID, codes) | names only (ambiguous) | Owner, Rec. |
| 78 | 10-19 | Roles | The agent proposes, the human decides; both recorded | agent labels with spot-checks; human only | Owner |
| 79 | 10-19 | Bias | Model rotation + 20% blind subset | different model only; candidates only; accept risk | Owner, Rec. |
| 80 | 10-19 | Tool | Argilla (exported to CSV/Parquet) | CSV files (silent errors); Label Studio CE (key features are Enterprise-only) | Owner, Rec. |
| 81 | 10-19 | Second labeler | Only for hard types (occupation/title, skill), on 10% of items | none (supersedes the earlier "No" after the evidence on human disagreement); 100% | Owner |
| 82 | 10-19 | Splits | 2/3 calibration, 1/3 test | 1/2 + 1/2 | Owner |
| 83 | 10-19 | Brand names | A common name maps to the group parent's legal entity when context fits; else ambiguous | always ambiguous; separate brand entity | Owner |
| 84 | 10-19 | Storage | `/home/bayern/Projects/ground-truth/` (not in Git; only the guide is in Git) | this repository; separate repository | Owner |
| 85 | 10-19 | Benchmark scope | Accuracy + speed and resources + model comparison | — | Owner |
| 86 | 10-19 | Benchmark → production | Config changes only after the owner approves the report (D30a) | automatic | Owner |
| 87 | 10-19 | Model downloads | Each benchmark model download is confirmed separately | download all | Owner |

## Search

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 88 | 10-19 | Search engine | None separate in v1; PostgreSQL `pg_trgm` + `pgvector` for the app's search tasks (D32) | OpenSearch/Meilisearch now (second copy + sync, not needed for batch) | Rec., Owner |
| 89 | 10-19 | Vectors | Only for concept taxonomies; companies and places use spelling search + filters | embedding all names (tens of GB, little benefit) | Rec. |
| 90 | 10-19 | User-facing search | Out of the app's scope; DBA document `search-architecture.md` (engine options, multilingual, hierarchy, typeahead) | building it in the app | Owner |

## Records, retention, process

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 91 | 10-19 | Runtime records | **Every** approve, reject, AI suggestion (all tiers), column-type confirmation, action and write-mode confirmation, write-back, merge/split, release event and policy approval is recorded (D35) | partial logging | Owner |
| 92 | 10-19 | Retention | All records kept **forever** | pruning AI details after N months | Owner |
| 93 | 10-19 | Design records | This append-only decision log | — | Owner |
| 94 | 10-19 | Housekeeping | Done by another agent using the owner's generic prompts 1–3 plus one extra housekeeping prompt; generic prompt 1 runs first; prompts 2 and 3 after code exists | the assistant restructuring files itself | Owner |
| 95 | 10-19 | Out-of-scope work | `docs/backlog.md` + one handoff prompt per task in `docs/handoffs/` | backlog only | Owner |
| 96 | 10-19 | Originals | `architecture.md` and `sources.md` → `docs/archive/` (marked superseded) | keep in root; delete | Owner |
| 97 | 10-19 | Commit | Initial commit on `main` | feature branch | Owner |
| 98 | 10-20 | Housekeeping done | Design documents moved into `docs/`; `architecture.md` and `sources.md` moved to `docs/archive/` with a superseded banner; links fixed; `matching-architecture.md` §6 reduced to the per-type rules table and the GPU fallback; root `README.md` added. Branch `chore/docs-housekeeping` | keeping §6 whole; removing §6 completely | Owner |
