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

## Implementation planning (2026-10-20)

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 99 | 10-20 | Implementation plans | Full step-by-step plans for phases 0–3 in `docs/implementation/`; agents implement them without new architecture decisions | phase 0 only; 0–1 full with 2–3 outlined (gaps for agents) | Owner, Rec. |
| 100 | 10-20 | Test integrity | Tests are written first by a separate agent and locked; mutation testing; real services only (mock libraries banned in CI); a red-team verifier agent attacks every step | trusting the implementer's own tests (can be bent to pass) | Owner, Rec. |
| 101 | 10-20 | Live proof | All tests run against disposable containers; final acceptance on the owner's real databases in R (read-only) mode only | test schema on real servers (needs grants); containers only (no proof on real schemas) | Owner, Rec. |
| 102 | 10-20 | Libraries | Chosen now and pinned in `docs/implementation/02-stack-and-layout.md`; CLI on stdlib `argparse`; in-house numbered-SQL migration runner | each agent decides per F7 (drift); alembic (pulls SQLAlchemy); yoyo (stale, psycopg2) | Owner, Rec. |
| 103 | 10-20 | LGPL | psycopg 3 and pycountry allowed (LGPL, used unmodified) | asyncpg only (async-only, more code); no pycountry | Owner |
| 104 | 10-20 | libpostal | Reuse the existing local image `normalization-libpostal:latest` (image ID `99103e2b82da`, HTTP `/health` `/parse` `/expand` on port 8081) through this project's own compose file; never rebuild or delete it (it belongs to the normalization project) | building our own image; native install; deferring address parsing | Owner |
| 105 | 10-20 | Review tool | Keep Argilla 2.8.0 (supersedes nothing; confirms #70/#80) but hardened: bound to 127.0.0.1, markdown off, all values escaped in one adapter module; an XSS attack test must pass, else stop and ask the owner. Research found Argilla frozen since 2025-03 with unpatched stored-XSS reports (Oct 2026) | Label Studio CE (bulk, review, agreement are Enterprise-only); Potato (GPL, young, API push unconfirmed); INCEpTION (span model, no bulk accept); Doccano (stale); custom app now (more code) | Owner, Rec. |
| 106 | 10-20 | Mutation gate | Kill rate ≥ 90% on core modules, ≥ 75% elsewhere; each surviving core mutant justified to the owner | ≥ 95% core; ≥ 80% everywhere | Owner, Rec. |
| 107 | 10-20 | Test models | GPU tests call the owner's shared GPU endpoint; the owner starts and stops models, agents only call URLs from `.env` with a bearer key; a down tunnel makes GPU tests fail, never pass or skip silently | small CPU models in Docker; agents starting models over SSH | Owner |
| 108 | 10-20 | Where tests run | `scripts/verify.sh` runs everything locally (GPU included); GitHub Actions runs the non-GPU container tests on every PR | local only; self-hosted runner | Owner, Rec. |
| 109 | 10-20 | Test versions | Fixture source DBs match production: PostgreSQL 16.15 and ClickHouse 26.8; reference DB `pgvector/pgvector:0.8.7-pg17` | latest versions (could pass on features production lacks) | Owner, Rec. |
| 110 | 10-20 | Input DB list | Plans are generic; the owner fills `.env` from `.env.example` before the read-only acceptance | naming the DBs in the plan | Owner, Rec. |
| 111 | 10-20 | Branches | Each plan step = two branches: `test/<step>` adds the contract tests, which CI must see fail, merged by the owner; `impl/<step>` must not touch `tests/contract/**` | one branch per step; one branch per phase (huge PRs) | Owner, Rec. |
| 112 | 10-20 | Entity seeding | One seed authority per type creates the canonical entities; a concept of another authority attaches to an existing entity only through an official 1:1 crosswalk, otherwise it becomes its own entity with a typed link. Wikidata links and identical names across authorities only create merge **suggestions** for review | one entity per authority concept (no unique names, tier 0 blocked); seed only (loses concepts); Wikidata auto-attach (noisy) | Owner, Rec. |
| 113 | 10-20 | Seed authorities | skill: ESCO · occupation: ESCO (+ ISCO-08 groups as parent entities; O*NET attaches) · job_title: created only via review · field_of_study: CIP 2020 (+ ISCED-F 2013 fields as broad parents) · industry: ISIC Rev.5 (NACE/NAICS attach or link) · organization: GLEIF and ROR · technology: linguist, CPE, O*NET software (merges via review) · location and country: GeoNames · language: ISO 639-3 · seniority and job function: the owner-approved draft list | — | Owner, Rec. |
| 114 | 10-20 | Job titles | One `job_title` entity per approved title, with relations to occupation, seniority and job function; created only via review | mapping titles to the occupation ID (the row's ID would lose "senior") | Owner, Rec. |
| 115 | 10-20 | Trusted names | Trusted for tier 0: authority preferred and alternative labels, official codes and identifiers, legal names, review-approved aliases. Not trusted (candidates only): ESCO hidden labels, O*NET sample of reported titles, Wikidata aliases, NAICS index entries, GeoNames alternate names flagged colloquial or historic | preferred labels only (too little automation); all names (noisy) | Owner, Rec. |
| 116 | 10-20 | Loader test data | Tests read the real releases in `STD_DATA_DIR` and assert facts verified against the authorities; edge cases are generated by test code; no dataset rows in Git | committed excerpts (editable to pass) | Owner, Rec. |
| 117 | 10-20 | ClickHouse dictionary source | The app writes the mapping into `std.map_<binding_id>` on the same ClickHouse server; the dictionary uses `SOURCE(CLICKHOUSE(...))` | `SOURCE(POSTGRESQL)` (network path and PG password inside ClickHouse) | Owner, Rec. |
| 118 | 10-20 | Audit failure | If the audit's Clopper-Pearson upper bound for a type exceeds its target, tier-0 auto-approval for that type pauses (new matches go to review), the owner gets a report, and it resumes only on the owner's recorded approval | alert only | Owner, Rec. |
| 119 | 10-20 | Vacuum in mode D | PostgreSQL write-back in mode D waits for autovacuum between chunks (polls `pg_stat_user_tables`); the DBA script may lower the table's autovacuum thresholds; mode W runs `VACUUM` itself | app as table owner (too many rights); manual DBA vacuum | Owner, Rec. |
| 120 | 10-20 | Review alias scope | A review-approved `exact` alias is scoped to its binding; the reviewer may mark it global, which is blocked unless the name is unique within the entity type | global by default (ambiguous abbreviations such as "PM") | Owner, Rec. |
| 121 | 10-20 | Invalid values | Empty or whitespace-only values are marked `invalid` by tier 0; other suspicious values get a `suspected_invalid` flag and go to review; values recovered from other columns (e.g. libpostal) are review suggestions only, never auto-approved | AI tiers marking invalid; recovered values auto-approved via tier 0 | Owner, Rec. |
| 122 | 10-20 | Backups | Nightly `pg_dump -Fc` of `stdref` + `stdwork` together into `BACKUP_DIR` (from `.env`), checksummed; keep the last 7 dailies plus the first backup of every month forever; weekly restore test into a throwaway container | keep every dump; owner-managed backups | Owner, Rec. |
| 123 | 10-20 | O*NET occupations | Keep #112 as is. Fact checked 2026-10-20: the ESCO→O*NET-SOC 2019 crosswalk has 8,627 rows (3,350 ESCO codes, 959 O*NET codes), no match-type column, and only 16 pairs that are 1:1; so most O*NET occupations become their own entities with a crosswalk link. Shared trusted names (e.g. "Software Engineer") are not unique and go to review first; approved aliases then resolve them (#120) | ESCO wins ties (an authority precedence, rejected in #5); O*NET names untrusted only (official titles would never auto-resolve) | Owner, Rec. |
| 124 | 10-20 | Crosswalk chains | A concept attaches to a seed entity through a chain of official crosswalks only if every hop is 1:1; any n:m hop → own entity + typed link | direct crosswalks only (more duplicates) | Owner, Rec. |
| 125 | 10-20 | Trusted names (detail of #115) | GLEIF: LegalName, ALTERNATIVE_LANGUAGE_LEGAL_NAME, AUTO_ASCII_TRANSLITERATED_LEGAL_NAME trusted; PREVIOUS_LEGAL_NAME and TRADING_OR_OPERATING_NAME untrusted. ROR: display name, labels, aliases trusted; acronyms untrusted. GeoNames: main and alternate names trusted unless isColloquial/isHistoric; link/wkdt/post entries excluded; IATA/ICAO/UN-LOCODE/abbr trusted as codes. CPE: one entity per vendor:product, derived names untrusted. Wikidata: all names (labels and aliases) untrusted | previous legal names trusted; GeoNames preferred/short only; CPE derived names trusted; Wikidata labels trusted | Owner, Rec. |
| 126 | 10-20 | ClickHouse context from joined tables | When a binding's context comes from another table, the ALIAS column uses a chained context dictionary (join key → context value, sourced from that ClickHouse table) inside `dictGet`; only for joins with one row per key, otherwise the ALIAS keys on the value alone and context-dependent values show `ambiguous` | context-free values only for all such bindings | Owner, Rec. |
| 127 | 10-20 | Audit pause rule (refines #118) | Tier-0 auto-approval for a type pauses when the audit's one-sided 95% Clopper-Pearson **lower** bound exceeds the type's error target (errors proven too high); until enough audits exist the type is reported "not yet certified" with its upper bound and keeps auto-approving | pause on the upper bound only after 300 audits; literal pause until certified (tier 0 off at start) | Owner, Rec. |
| 128 | 10-20 | In-place correction needs a row key | In-place correction (D17) is offered and allowed only on tables with a primary key or a unique NOT NULL key (needed to restore originals); ID/status columns work on every table | physical row position (ctid; changes on every update, unsafe undo) | Owner, Rec. |
| 129 | 10-20 | CIP → ISCED-F parents | No official US CIP↔ISCED-F crosswalk exists (NCES, UNESCO, OECD, Eurostat checked 2026-10-20). The official Statistics Canada table CIP Canada 2016 → ISCED-F 2013 (joined via the NCES CIP 2010→2020 crosswalk) is used only to **propose** parent links into review; codes that don't join get name-similarity proposals; nothing links automatically | review only without StatCan; no links in v1 | Owner, Rec. |
| 130 | 10-20 | Model phases in production | One model phase per command (`std run --phase tier1 / rerank / tier2 / tier3`); the owner starts the matching model on the GPU between phases (or scripts it); values wait in the queue between phases; the app never controls the GPU | app switches models via llama.cpp router (llama.cpp only, unverified API); all endpoints up at once (exceeds 80 GB, #67) | Owner, Rec. |

## Cloud run (2026-10-20)

Probe of the cloud on 2026-10-20: branch `probe/cloud-check-2026-10-20`, `probe/REPORT.md`. Owner answers are quoted from the chat.

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 131 | 10-20 | Cloud plus local | Phases 0–3 are implemented by an hourly cloud routine (kit adapted from `phase-kit`, kit itself unchanged). Deferred to local: libpostal, GPU (the cloud never calls it), ESCO, NACE, ROR, Wikidata before the handoff-02 terms, read-only acceptance, owner gates (vocabulary, ground truth, input DBs). `verify.sh --cloud` deselects those markers and allows only the failures listed in `60-cloud-run.md` §5. Ponytail skills vendored into `.claude/skills/`, `.mcp.json` for codebase-memory-mcp, because the cloud has no plugin marketplace. Owner: "mix local and cloud", "1. a", "4. a", "7. b" | local only (machine must stay on; agent beside other projects); cloud only (libpostal, GPU and ESCO cannot run there) | Owner, Rec. |
| 132 | 10-20 | Cloud workflow (supersedes #111 for cloud runs only) | One work branch `impl/phases-0-3`; each step is a series of commits with fixed prefixes (`TEST`, `IMPL`, `REDTEAM`, `ACCEPT`, `LEAD`); `check_contract_untouched.sh --cloud` checks each commit by its prefix; the lead checks test failures instead of the owner's test-branch merge; the owner reviews the whole branch at the end. Owner: "1. a" | per-step branches with owner merges (the run stalls after one step) | Owner, Rec. |
| 133 | 10-20 | Argilla in the cloud (extends #105) | Our Argilla compose copy removes the Elasticsearch `ulimits: memlock` block: the official file does not set `bootstrap.memory_lock`, so the limit has no effect, and the cloud forbids raising it (probe: "error setting rlimit type 8"). If Argilla still does not start in the cloud, its tests are deselected there and run locally. Owner: "3. a" | Argilla tests local only from the start | Owner, Rec. |
| 134 | 10-20 | Building on deferred checks | A step whose cloud-runnable tests all pass is `cloud-accepted` (with its deferred tests listed in `LOCAL_VERIFY.md`); later steps and phases may build on it. Owner accepts that a failed local check can mean rework. Owner: "1. a" | strict order (the cloud stops after about 12 steps) | Owner, Rec. |
| 135 | 10-20 | CI container tests trigger (changes #108) | `tests.yml` runs on pull requests, pushes to `main` and `workflow_dispatch`; the cloud lead starts it at each phase end. Docs and rule checks stay on every push. Reason: private-repo Actions minutes. Owner: "2. a" | every push (about 100+ container runs per night) | Owner, Rec. |

## Cloud run, first block (2026-10-21)

The cloud lead blocked after the P0-S01 test commit `abfe321` with owner questions 1–5 in `docs/implementation/cloud/HANDOFF.md`; questions 6–7 came from the assistant's check of the run. Owner answer to all seven: "a".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 136 | 10-21 | P0-S01 T09 database | The mutation probe connects through `src_pg` (plain pinned PostgreSQL 16.15), not `refdb`, which needs P0-S02 and P0-S04 | move T09 after P0-S04 (P0-S01 accepted without its mutation spike) | Owner, Rec. |
| 137 | 10-21 | Lint exceptions (C5) | `per-file-ignores` for `tests/**` and `scripts/**`: exactly S101, S603, S607, S311, S314; approved 2026-10-21, review 2027-04-21 | lint `src/` only (tests unlinted); `noqa` per line | Owner, Rec. |
| 138 | 10-21 | Guard self-tests pass early | P0-S01's guard self-tests (T04–T08, T12, T13) pass on the TEST commit because the guards land there; accepted for P0-S01 only; RT-GUARD-06 (break each guard, its self-test fails) replaces the "fail first" proof (L3) | guards in IMPL commits (contradicts 60-cloud-run.md §4) | Owner, Rec. |
| 139 | 10-21 | Tests that run `verify.sh` | Marker `full_verify` on P0-S01-T11, P0-S17-T03, P1-S15-T04, P3-S10-T04; deselected by CI and `verify.sh --cloud`; local `verify.sh` runs them in a final stage, which the nested run skips (`STD_VERIFY_NESTED`). CI also deselects `libpostal` (the image is local only, #104) | defer T11 in the cloud only (CI still breaks once libpostal tests exist) | Owner, Rec. |
| 140 | 10-21 | Work-branch cleanup | `impl/phases-0-3` reset to `abfe321` (drops the `LEAD` commit `91b7506` that committed `.pyc` files and stale verify logs), `main` merged in, `HANDOFF.md` rewritten, force-pushed | a cleanup commit (the guard flags `91b7506` forever) | Owner, Rec. |
| 141 | 10-21 | Python version (supersedes the 3.13.16 pin, #102) | Python 3.13, any patch; commands use `--python 3.13`; `verify.json` records the patch. uv 0.12.17 offers no 3.13.16 download (newest 3.13.15) | keep 3.13.16 (CI install path unknown) | Owner, Rec. |
| 142 | 10-21 | Ryuk image | testcontainers' Ryuk reaper pinned by digest (`testcontainers/ryuk:0.8.1@sha256:bf3f74a4…`, 02 §1.2) through `RYUK_CONTAINER_IMAGE` | unpinned with a C5 exception | Owner, Rec. |

## Cloud run, second block (2026-10-24)

Owner question 8 came from red-team finding RT-OWN-20 of P0-S01; question 9 from the assistant's check of the run. Owner: "8. a 9. a and merge it".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 143 | 10-24 | CLI contract tests under mutation | While mutmut runs, `run_std` calls `standard.cli.main` in the test process (mutmut 3.8.0 records hits only in-process, checked in its source); other runs keep the subprocess; `mutation_gate.py` fails when an M test reaches no mutated function; a trial in P0-S01 proves it first | feed subprocess hits into mutmut's private internals (fragile, feasibility unknown); drop CLI tests from mutation (the gate then rests on the implementer's own tests) | Owner, Rec. |
| 144 | 10-24 | Ryuk start (refines #142) | The test fixtures start the digest-pinned Ryuk themselves, bound to 127.0.0.1, with testcontainers' own reaper off (red-team finding RT-OWN-21: the default reaper listens on all interfaces) | #142's `RYUK_CONTAINER_IMAGE` alone (reaper port open on all interfaces) | Owner, Rec. |

## Cloud run, third block (2026-10-24)

Owner questions 10–12 came from red-team round 2 of P0-S01. Owner: "10. a 11. a 12. a and merge it".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 145 | 10-24 | Locked pytest configuration | `check_contract_untouched.sh` (both modes) also fails when an implementation commit adds or changes a `conftest.py` outside `tests/unit/` and `tests/property/`, `pytest.ini`, `tox.ini`, `setup.cfg`, `[tool.pytest.ini_options]` in `pyproject.toml`, or a `.py`/`.pth` file in the repository root (red team RT-OWN-05 turned a failing test into a pass with a root `conftest.py`) | plus a per-test expected-outcome check in `verify.sh` (more code); accept the risk (red team only) | Owner, Rec. |
| 146 | 10-24 | P0-S01 T10 | T10 also puts a random password into `STD_REF_URL` (the only database `std db status` connects to) and becomes an M test; before, it could not fail | a separate new test; unit tests only | Owner, Rec. |
| 147 | 10-24 | Self-tests for harness fixes | T09 asserts that the mutation gate clears `mutants/` and counts only the step's own contract tests; T10 asserts that the child environment drops `BACKUP_DIR` and lower-case keys | red team re-checks each round | Owner, Rec. |

## Cloud run, fourth block (2026-10-24)

Owner questions 13–14 came from red-team rounds 3–5 of P0-S01. Owner: "13 a′ 14 a and merge it".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 148 | 10-24 | Code that runs before or inside pytest (extends #145) | `verify.sh`, `tests.yml` and `mutation_gate.py` run pytest with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` and an explicit `-p` list of the dev-group plugins; `check_contract_untouched.sh` also locks the `[build-system]` and `[tool.uv]` tables of `pyproject.toml` for implementation commits (red team RT-OWN-39b: an in-tree build backend wrote a `.pth` into site-packages; a plugin dependency is auto-loaded) | lock the dependency tables and `uv.lock` too (every later step would need a TEST commit for a dependency); accept the risk | Owner, Rec. |
| 149 | 10-24 | Tooling that runs in the lead's sessions | Implementation commits must not change `.githooks/**`, `scripts/refresh_graphs.py`, `scripts/check_docs.sh` or `scripts/check_docs_line.sh` (60-cloud-run.md §4 and the guard; red team RT-OWN-41: an edited post-commit hook ran in a later lead commit) | the lead locks them in the guard without a plan change (the plan would no longer match the guard); accept the risk | Owner, Rec. |
| 150 | 10-24 | Red-team verdict for new guard bypasses | From P0-S01 round 6 on, a new route around a guard that needs deliberately hostile code outside the plan, and that the step's diff does not use, is a LIMIT: recorded for the owner's review at the end, not a FAIL and not an owner question. Listed attacks, accidental triggers and any route the diff uses stay FAIL; RT-ALL-06 checks every step's diff for such routes. Reason: a file-change guard cannot be complete against hostile code, so P0-S01 could not pass (5 rounds, each finding a new route). Owner: "a and merge it" | cap the rounds at one more, then accept with questions (still a block per round); keep every find a FAIL (P0-S01 may never pass) | Owner, Rec. |
| 151 | 10-24 | #149 lock and the older commit 37a0f05 | `check_contract_untouched.sh` exempts exactly commit `37a0f05` (WIP IMPL P0-S01, 2026-10-21, before #149) for `scripts/refresh_graphs.py` only, with a C5 comment (reason: ruff formatting and two lint fixes made before the lock existed; approved: owner, 2026-10-24; review: 2027-04-24). Every other commit and path stays checked. Owner question 15, answer "15 a and merge it" | apply #149 only to commits after it landed (exempts all four paths in all older commits); rewrite history (force-push); merge the branch to `main` to move the base (merges unaccepted work) | Owner, Rec. |
| 152 | 10-24 | `check_evidence.py` reads verdicts, not the word FAIL | The guard fails only on a FAIL verdict in the latest round of `REDTEAM.md` (a `FAIL` verdict cell, a `**Result:**` FAIL count above 0, or no `**Result:**` line; 03 §4); a `TEST P0-S01` commit changes it and T12 covers both cases and a passing report that names FAIL in prose. Reason: since #150 every report carries the legend "PASS / FAIL / LIMIT", so the old substring check refused even a round with 0 FAIL. Owner question 16, answer "16 a and merge it" (2026-10-25) | keep the substring check and word reports without "FAIL" (rewords evidence to pass a guard, every later step must avoid the word) | Owner, Rec. |

## Cloud run, cost limits (2026-10-25)

P0-S01 took 12 red-team rounds and more than half of the owner's weekly usage. Owner: "1a 2a 3a 4a 5a and merge it".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 153 | 10-25 | Red-team scope per round | The playbook and step attacks, a re-check of the previous round's FAILs only, and at most 5 attacks of the red team's own; findings closed earlier are not re-run (60-cloud-run.md §4, 50-red-team-playbook.md) | unlimited own attacks and a re-run of every earlier finding (the P0-S01 cost) | Owner, Rec. |
| 154 | 10-25 | Red-team rounds per step | Round 1 FAIL to the implementer; round 2 FAIL fixed once by the lead; round 3 re-checks the round-2 FAILs only. A FAIL still open then, or one that needs a design or plan change, is OWNER: one batch of owner questions, and the step becomes `cloud-accepted, owner-review`, so dependent steps may start (risk of rework accepted, as in #134). Supersedes the takeover rule of 60-cloud-run.md §4 step 5 and the `blocked-owner` rule for design-change FAILs | no cap (P0-S01: 12 rounds); block the step until the owner answers (the run idles) | Owner, Rec. |
| 155 | 10-25 | Files every session reads | `REDTEAM.md` holds only the latest round (older ones in `evidence/<step>/redteam/rounds.md`); at each ACCEPT the step's lead notes and guard limits move from `cloud/HANDOFF.md` to `cloud/HANDOFF_ARCHIVE.md`, which the lead does not read in a normal tick | keep everything in the read-every-tick files (P0-S01: a 909-line report) | Owner, Rec. |
| 156 | 10-25 | Lead effort | The routine's lead runs Opus 5.5 at medium effort (set by the owner in the Routines UI); test writer and red team stay Opus | keep high; also move the test writer to Sonnet | Owner, Rec. |
| 157 | 10-25 | Usage checkpoint | After `ACCEPT P0-S02` the lead stops with Next action "waiting for the owner: usage checkpoint after P0-S02"; the owner compares the usage meter and decides whether the run continues | let it run unmeasured | Owner, Rec. |

## Cloud run, startup cost and lost agents (2026-10-25)

Owner: agents lost with a session that hit the usage limit were restarted from scratch, and the cloud cost more than expected. Owner: "1. a 2. a 3. a and merge it".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 158 | 10-25 | Saving agent progress | Every agent pushes a `WIP` commit after each finished unit and keeps its section in `evidence/<step>/progress.md`; a replacement agent continues from it; new prefix `WIP REDTEAM <step>:`; in the rate-limit warning band the lead starts no new agent or long run, commits and exits (replaces "the warning band is not a reason to stop"). The guard change is a `TEST P0-S01` commit | only the warning-band rule (work inside a running agent is still lost); no change | Owner, Rec. |
| 159 | 10-25 | Reading list and command output | Each role reads `AGENTS.md`, its agent file, the step's section and the plan sections it cites, plus a fixed per-role list (60-cloud-run.md §3), never whole plan files; test, verify and mutation output goes to a log file and only the summary and failure blocks are read | whole files every session (about 40k tokens per agent before any work) | Owner, Rec. |
| 160 | 10-25 | Red team by risk | Opus red team for the risk steps P0-S05, P0-S15, P1-S04, P1-S09, P1-S10, P1-S11, P1-S12, P1-S13, P3-S04, P3-S05, P3-S06, P3-S07; Sonnet red team for the others, running the playbook and step attacks and the re-check of the previous round's FAILs without attacks of its own | Opus everywhere (cost); no red team (P0-S01 rounds 1-2 found 26 real defects the lead had missed) | Owner, Rec. |
| 161 | 10-25 | `AGENTS.md` read once | The lead does not read `AGENTS.md` again (its session loads it through `CLAUDE.md`); an agent reads it only if its rules are not already in its context | read it in every role every session (about 5k tokens twice) | Owner, Rec. |
| 162 | 10-25 | One red-team agent per step | The lead continues the same red-team agent with `SendMessage` for rounds 2 and 3 of a step while it exists; after a session break a fresh one continues from `progress.md` (#158). It stays independent of the implementer and re-runs `verify.sh` itself | a fresh agent per round (a cold start each round) | Owner, Rec. |
| 163 | 10-25 | Implementer test runs | While working, the implementer runs only the step's contract tests and `tests/unit`; it runs the full `verify.sh --cloud --step` with the mutation gate once at the end. The red team's and the lead's own full runs stay (I4) | the full run after every change | Owner, Rec. |

Rows #161–#163: owner answer "yes do all three and merge it" (2026-10-25).

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 164 | 10-25 | Graph use in the cloud run | The lead and all three agents find code through the graphs first (AGENTS.md E1: graphify, graft, codebase-memory-mcp), raw files last, and record in `progress.md` / `HANDOFF.md` whether they used them, so the usage checkpoint (#157) shows real use. Before, only the implementer's file named the graphs, and no record showed whether any session queried them. Owner: "a and merge it" | leave it (E1 applies through AGENTS.md, but nothing shows it is followed) | Owner, Rec. |

## Cloud run, P0-S02 questions (2026-10-25)

Owner questions 17–20 came from the P0-S02 test writer and the lead; point 21 from the assistant's check of the local Docker. Owner: "17a 18a 19a 20a 21b and merge it".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 165 | 10-25 | Red-team write scope | `REDTEAM` and `WIP REDTEAM` commits may change only `evidence/<step>/REDTEAM.md`, `evidence/<step>/redteam/**` and `evidence/<step>/progress.md`; raw outputs live in `redteam/`; the guard enforces it (a `TEST P0-S01` commit, T12 case) | keep any path under `evidence/<step>/` (a red-team commit could change `verify.json`) | Owner, Rec. |
| 166 | 10-25 | refdb `.env.example` | `REFDB_DATA_DIR=/path/with/enough/disk/refdb` as a placeholder, as reference-data-setup.md §2.1 | `${REFDB_DATA_DIR:?…}` in compose (T01 still fails); T01 sets a temporary folder (changes the test text) | Owner, Rec. |
| 167 | 10-25 | Mutation gate without modules | A step whose `MUTATE.txt` lists no module and no M test passes the gate without mutmut; `mutation.json` records "no modules"; T09 covers it (a `TEST P0-S01` commit) | verify such steps without `--step`; skip the gate when `MUTATE.txt` is missing (a missing file would then pass silently) | Owner, Rec. |
| 168 | 10-25 | libpostal `/parse` shape | T06 accepts only `[{"input", "components": [{"label", "value"}]}]`, from the normalization project's `services/libpostal/server.py` (read from source; the running image was not available) | accept both shapes | Owner, Rec. |
| 169 | 10-25 | Missing libpostal image | `normalization-libpostal:latest` / `99103e2b82da` (#103) was not found in the local Docker on 2026-10-25; the decision is left to local verification (`cloud/LOCAL_VERIFY.md` §1); the cloud does not use it | the owner rebuilds it now and the plan takes the new ID | Owner |

## Cloud run, P0-S02 owner items (2026-10-25)

Questions 22–25 are red-team OWNER verdicts of P0-S02 (#154); 26 is a lead call. Owner: "22a 23a 24a 25a 26a, continue and merge it".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 170 | 10-25 | Elasticsearch on x86 | Allow `-XX:+IgnoreUnrecognizedVMOptions` in `ES_JAVA_OPTS` and `CLI_JAVA_OPTS` (02 §1.2): the official file's ARM-only `-XX:UseSVE=0` stops the JVM on x86 | delete `-XX:UseSVE=0` (moves further from the official file) | Owner, Rec. |
| 171 | 10-25 | libpostal image check | The image ID is named in a compose comment with `pull_policy: never`; T06 and `LOCAL_VERIFY.md` §1 step 3 check it locally (the cloud cannot resolve it, #169) | an executable start check in the plan | Owner, Rec. |
| 172 | 10-25 | Untested compose settings | New static test P0-S02-T08 checks `shm_size`, `restart`, the refdb `environment:` block, the read-only init mount, the Hugging Face offline variables, no memlock, libpostal `mem_limit` and `pull_policy` (red team RT-OWN-05: their deletion survived) | accept the gap | Owner, Rec. |
| 173 | 10-25 | Password override by the shell | An exported shell variable overrides `docker/refdb/.env` for the role passwords, as for `REFDB_PORT`; a compose comment states it | another fail-closed design | Owner, Rec. |
| 174 | 10-25 | Strict T06 | T06 requires exactly `input` (equal to the address sent) and `components` of `label`/`value`, no extra keys; it matches `server.py`'s FastAPI response model, checked by the assistant on 2026-10-25 | relax to the listed keys | Owner, Rec. |

## Cloud run, P0-S03 to P0-S07 owner questions (2026-10-27)

Questions 27–30 came from the P0-S03 test writer, 31–36 from the P0-S04 red team, 37 from the P0-S05 red team, 38 from the P0-S06 red team, and 39–50 from the P0-S07 test writer (`cloud/HANDOFF.md` and `evidence/<step>/` on `impl/phases-0-3` at `dca1c94`). The assistant re-checked each against #1–#174 and added two refinements (40, 44). Owner: "27a 28a 29a 30a", "All a + 2 additions", "31b, rest as lead", "Branch, no merge".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 175 | 10-27 | `norm_value` idempotent (Q27) | NFKC → casefold → **NFKC** → whitespace → strip, in `norm_value` and in ground-truth-guide §3.5 `norm_name` (as Unicode NFKC_Casefold); T01 pins `@example("İ̖")`. The plan's version changed `"İ̖"` on a second pass (checked with Python `unicodedata`). No ground-truth lookup existed yet, so nothing is rebuilt | T01 without combining marks (weaker test); accept rare random failures | Owner, Rec. |
| 176 | 10-27 | PostgreSQL identifiers over 63 bytes (Q28) | `pg_ident` raises `IdentifierError` for a part over 63 UTF-8 bytes; P0-S03 T04 expects it for such names. Same "no silent truncation" rule as #37 | T04 draws only short names (weaker) | Owner, Rec. |
| 177 | 10-27 | ClickHouse table-name limit (Q29) | `ch_ident` unchanged; T04 uses the hostile name for the column always and for the table only where its escaped form fits 210 characters, and expects ClickHouse's error otherwise. The app adds columns (#37) and names its own tables (#117), so long hostile table names never come from the app | `ch_ident` checks the 210-character limit (copies a server rule that may change) | Owner, Rec. |
| 178 | 10-27 | Backslashes in ClickHouse identifiers (Q30) | `ch_ident` doubles backslashes as well as backticks; T06 checks `x\y` and a trailing `\`. Discovered names may contain any character (#1) | reject backslashes (a discovered column would become unusable) | Owner, Rec. |
| 179 | 10-27 | Lookup tables read-only for the app (Q31, RT-PRIV-02) | `REVOKE INSERT, UPDATE ON ref.entity_type, ref.authority, work.action_type FROM std_app`; P0-S04 T05 checks it. Their rows come only from migrations; `action_type` defines what D35 records | accept (red team: app code is trusted) | Owner, Rec. |
| 180 | 10-27 | Advisory-lock test by timing (Q32, RT-S04-03) | Accept T03 as is; the lock was correct in 8-process runs | a deterministic T03 variant | Owner, Rec. |
| 181 | 10-27 | TRUNCATE as `std_admin` (Q33, RT-S04-10) | P0-S04 T04 also checks that `TRUNCATE work.decision_event` as `std_admin` fails with "append-only" | leave it untested | Owner, Rec. |
| 182 | 10-27 | Non-active releases coexist (Q34, RT-S04-11) | P0-S04 T06 also checks that a `staged` and a `superseded` release of one authority can exist beside the active one | leave it untested | Owner, Rec. |
| 183 | 10-27 | `--target all` with an edited file (Q35, RT-S04-16) | Accept: pending `stdref` migrations may apply before the abort; each database stays consistent and a re-run finishes (D20a) | check every target before applying any | Owner, Rec. |
| 184 | 10-27 | Migration gaps and order (Q36, RT-S04-17) | Accept for now; rules for gaps, order and deleted applied files are set with the next migration-runner change | add rules to 02 §5 and T02 now | Owner, Rec. |
| 185 | 10-27 | One event applier (Q37, RT-S05-ORDER) | `std events apply` takes a stdwork advisory lock before its loop, so "stop at the first failing event" holds across processes and P0-S13 handlers can rely on order; P0-S05 T06's implementation line changes | accept order per process only; SKIP LOCKED plus a lower-id check (more SQL, still racy) | Owner, Rec. |
| 186 | 10-27 | Release folder names (Q38, S06-18) | Release folders use the authority codes everywhere (`isco08`, `isic5`, `iscedf2013`, `gleif_elf`, `iso639_3` …), as the ground-truth label format does (ground-truth-guide §5); reference-data-setup §4 `dl` commands changed, with a rename note | map the old §4 folder names to authority codes (two names per source; §4 put isic4 and isic5 under one folder) | Owner, Rec. |
| 187 | 10-27 | ISCO file layout (Q39) | Only `ISCO_version = ISCO-08` rows; the leading zero of armed-forces codes is restored by level width; 619 codes, the ILO count (10 + 43 + 130 + 436) | other readings | Owner, Rec. |
| 188 | 10-27 | CIP `Action` values (Q40) | `Deleted` and `Moved from` → `deprecated`; `Moved to` rows are the live new codes and stay active; a `Moved from` row gets `replaced_by` from "Moved from X to Y" (assistant's addition, for #19 and D33) | the plan's "contains Moved" rule (deprecates 149 live codes) | Owner, Rec. |
| 189 | 10-27 | ISCED-F statistical codes (Q41) | `UNK`, `OTH`, `NSP`, `NRP` are excluded and flagged `aggregate_code` (reference-data-setup §4.5: non-field codes are never entities); fields are `F` + 2–4 digits; T04 names the four codes (a TEST commit) | load them as parentless concepts | Owner, Rec. |
| 190 | 10-27 | NAICS cross-reference rows (Q42) | The 25 `******` index rows ("… -- see …") are a documented exclusion counted in `counts.excluded`; T05 subtracts them | the literal count (cannot pass: no concept carries them) | Owner, Rec. |
| 191 | 10-27 | naics2022 reachability (Q43) | The cloud lead fetches naics2022 before verify; it stays outside the release-gated class (a public URL, unlike #131's manual sources) | add naics2022 to the release-gated class | Owner, Rec. |
| 192 | 10-27 | Crosswalks with an unloaded side (Q44) | A crosswalk row whose other authority has no active release is deferred and counted; unresolved means that authority is active but lacks the code (fails validation). When an authority activates, it loads the deferred rows of other active releases pointing to it from their stored files, inside its `release.activate` event (assistant's addition: otherwise rows such as the NACE ones in `isic4` never load, because staging is dropped and a second load stops at `validated`; #113 and #124 need them) | reject on any unloaded side (isic4 rejected forever); deferral without the reload (rows lost) | Owner, Rec. |
| 193 | 10-27 | NAICS 2017 code `0` (Q45) | `naics2017_isic4` rows with NAICS code `0` ("Multiple NAICS industries") are a documented exclusion | reject naics2022 | Owner, Rec. |
| 194 | 10-27 | ISCED 2011 rules (Q46) | Flat levels without parents, aggregates by the ISCED-F rule, kinds `isced_name` (common, trusted) and `isced_code` (code, trusted) added to the trust table | length-derived parents (codes like `ED3SW` have none) | Owner, Rec. |
| 195 | 10-27 | Kind check before P0-S13 (Q47) | P0-S07 checks name kinds against the plan's trust table as a constant; P0-S13 turns it into the table | skip the check until P0-S13 | Owner, Rec. |
| 196 | 10-27 | Release event subject (Q48) | Release events have `subject_kind = 'release'` and `subject_id = release_id` | another key | Owner, Rec. |
| 197 | 10-27 | NAICS parents and titles (Q49) | Parent = code minus one digit; a 2-digit result inside a range sector maps to it (`31-33`, `44-45`, `48-49`); titles from `2-6 digit_2022_Codes.xlsx` (Descriptions titles end in a stray `T`) | other rules | Owner, Rec. |
| 198 | 10-27 | NACE tests (Q50) | Accept: no P0-S07 test uses a NACE file; NACE tests come with the G-NACE files (#131) | add NACE tests now | Owner, Rec. |

## Cloud run, guard argument check (2026-10-27)

The assistant called `check_contract_untouched.sh --cloud` without `<base>` while checking the run branch: `shift 2` with one argument left fails without shifting, so the argument loop never ended (about 50 minutes, no output). The run always passes `<base>`, so no tick was affected. Owner: "Add the guard's missing-base endless loop as a small owner item for the run: it should exit 2 with its own message when --cloud has no base."

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 199 | 10-27 | Guard with a missing base | `check_contract_untouched.sh --cloud` with no `<base>` exits 2 with its own "needs a base commit" message instead of looping; a `TEST P0-S01` commit changes the guard and P0-S01 T12 covers it (03 §4) | leave it (the run always passes `<base>`, but a hung guard looks like a slow one and hides the mistake) | Owner, Rec. |

## Cloud run, test passwords in committed evidence (2026-10-28)

The assistant checked the run on 2026-10-28 and found test-database passwords (`POSTGRES_PASSWORD`, `STD_APP_PASSWORD`) in four committed files: `evidence/P0-S04/logs/pytest.log` and `junit.xml` (commit `14b2627`) and `evidence/full/logs/pytest.log` and `junit.xml` (commit `ea0b507`). When a test container fails to start (Docker Hub errors), the traceback prints the container's environment. `verify.sh` reported "a test secret appears in a log or in evidence/", and the lead committed the logs anyway. The values are random per test run, for throwaway containers; the repository is private. Owner chose "Redact, keep history" and "Redact + lead rule".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 200 | 10-28 | Committed test passwords | A `LEAD:` commit replaces the leaked values with `***` in the four files; git history is not rewritten | rewrite history with a force-push (B2; pauses the run, every clone re-fetches; the values open nothing); delete the files (loses the logs); accept (values stay in the current files) | Owner, Rec. |
| 201 | 10-28 | Keeping secrets out of evidence | `verify.sh` replaces every value in `secrets.txt` with `***` while it copies logs into `evidence/<step>/logs/` (03 §11 step 7); the secret scan of the run's own logs still fails the run. A `TEST P0-S01` commit changes `verify.sh` and adds P0-S01 T14. The lead never commits evidence from a run whose secret check failed (SUPERVISOR.md step 5) | lead rule only (passwords still land in `evidence/` on disk); redaction only (nothing stops a commit after a failed check) | Owner, Rec. |

## Cloud run, P0-S08 to P0-S16 owner questions (2026-10-28)

The run wrote the tests of P0-S08 to P0-S12 and P0-S16 and stopped on 41 owner questions (HANDOFF.md "Owner questions" and `evidence/<step>/progress.md`). The assistant wrote them up with options, the lead's picks and its own. Owner answers: S08–S11 "Mine (6b)", S12 "All as recommended", S16 "All as recommended", non-blocking "1a 2a 3a 200a 201a". Question numbers are the run's; run questions 200–201 are not decisions #200–#201. Checked by the assistant: `/usr/bin/time` is missing on the owner's machine too (2026-10-28).

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 202 | 10-28 | ESCO→O*NET rows with ISCO codes (Q4) | The 913 rows (344 codes) holding 4-digit ISCO-08 codes become crosswalk `isco08_onet` from `isco08` concepts; 7,714 rows resolve through `esco_code` into `esco_onet`; the trailer note row is the one reported empty code. Smaller readings accepted: relation file names may carry `_<lang>`; names stripped, blank lines dropped; `unresolved_empty_code` a count or a list; direction `esco`→`onet`; `onet_software` keeps a list of (element ID, element name) pairs; `iscoGroup` is a 4-digit code or the ESCO ISCO URI | ISCO rows as a documented exclusion (loses 913 links #113 needs: ISCO groups are the parents O*NET attaches to) | Owner, Rec. |
| 203 | 10-28 | File-only T01 tests (Q5, Q8) | P0-S08 T01 and P0-S09 T01 also load the release and check a rule-derived outcome, so they fail before the loader exists (03 §2) | exempt them from "must fail first" (#138 allowed that for P0-S01 only) | Owner, Rec. |
| 204 | 10-28 | Peak-RSS measurement (Q6) | Peak RSS is measured by a wrapper process that runs the command and reports `resource.getrusage(RUSAGE_CHILDREN).ru_maxrss` (KiB, the number GNU time prints); it replaces `/usr/bin/time -v` in P0-S09 T04, P0-S10 T05 and P0-S16 T05. "2 GB" = 2,000,000,000 bytes, "500 MB" = 500,000,000 bytes | install GNU time in `scripts/cloud_setup.sh` (the owner's machine lacks it too, so local verify would fail); a deferral row | Owner, Rec. (assistant's pick; the lead picked GNU time) |
| 205 | 10-28 | Mutation tests for loaders (Q7) | P0-S09, P0-S10 and P0-S11 each get an M test on a generated small release that exercises the loaders' status and name-kind rules; the loaders are listed in `MUTATE.txt` | no mutation testing of the loaders | Owner, Rec. |
| 206 | 10-28 | P0-S09 readings (Q8) | GLEIF version folder = the newest `releases/gleif/` folder with a `MANIFEST.json`; the ROR reader takes the one `.json` member without `schema_v1` in its name, else fails naming the members; T01 asserts the `rr` columns it finds; T05 asserts no release status | — | Owner, Rec. |
| 207 | 10-28 | Non-current country codes (Q9) | P0-S10 T04 accepts withdrawn codes found in `pycountry.historic_countries` when the alpha-3 matches (`CS`, `AN`), and names `XK` (user-assigned) as the one exception | country concepts for ISO rows only (contradicts "every row"); keep failing | Owner, Rec. |
| 208 | 10-28 | GeoNames name rules order (Q10) | The alternate-name rules apply in their listed order, first match wins (excluded, codes, colloquial, historic, other): 5,171 `geonames_colloquial` names in the 2026-10 file; one name per row, duplicates kept; T03 also checks a seeded sample of 2,000 excluded rows is absent | codes with the colloquial flag as colloquial (5,192); the literal 5,224 (contradicts #125) | Owner, Rec. |
| 209 | 10-28 | GeoNames parser and load cost (Q11) | The parser exposes `standard.refdata.loaders.geonames.COLUMNS` (`{"allCountries": [...], "alternateNamesV2": [...]}`, names as `readme.txt` spells them); per-test full loads stay, their disk and time are measured once the loader exists | one shared load (needs a fixture design the locked `verify.sh` does not select) | Owner, Rec. |
| 210 | 10-28 | Empty GeoNames names (Q12) | An empty `alternate name` is a documented exclusion counted in `counts.excluded` | other rules (#121: empty values are never names) | Owner, Rec. |
| 211 | 10-28 | PSL lookup offline (Q51) | `norm.registered_domain(url)` reads the newest `releases/psl/` folder with a `MANIFEST.json` under `STD_DATA_DIR` from `.env`; T04 runs it in the pinned `src_pg` image with `--network none` and read-only mounts; a new test with a generated PSL release proves the release file is used | the `active` psl release in stdref (needs the database, so no `--network none` run) | Owner, Rec. |
| 212 | 10-28 | Untested P0-S11 rules (Q52) | Tests are added for the CPE derived names, kinds and attributes, CPE "deprecated only if all", the linguist `type` attribute and the PSL load check and counts; ISO 639-3 retirements and name-index tests come with their files (handoff 02) | leave them to the red team | Owner, Rec. (assistant's addition: the ISO 639-3 files are not in the registry yet) |
| 213 | 10-28 | P0-S11 readings (Q53) | CPE pairs are counted after unescaping (NISTIR 7695); `-` counts as a vendor or product; ISO 639-3 codes are compared as sets; tests find concepts by name, not `external_id` | — | Owner, Rec. |
| 214 | 10-28 | QLever gate record (Q54) | The gate opens on one line in reference-data-setup.md §4.11: `QLever terms: verified <date>, <URL>`; the loader reads that line; T01 is rewritten in a `TEST` commit when the gate opens | T01 then runs a real fetch over the network | Owner, Rec. |
| 215 | 10-28 | P0-S12 T02 scope (Q55) | T02 checks the committed `.rq` files statically and loads the owner's fetched release; it does not run the fetch | T02 runs the fetch (fails in the cloud, no deferral class) | Owner, Rec. |
| 216 | 10-28 | Wikidata file names (Q56) | A query's property is the one `wdt:P…` in its text; TSVs are `<P>.tsv`; the variable is `?id`; no `DISTINCT`; version = newest `wikidata` folder with a `MANIFEST.json` | — | Owner, Rec. |
| 217 | 10-28 | Wikidata counts shape (Q57) | `counts.per_property = {"P4652": n, …}` | any mapping | Owner, Rec. |
| 218 | 10-28 | Label or alias (Q58) | Each query binds `?src` to `"label"` or `"alias"` in its UNION branches; the TSV header is `?item ?id ?name ?lang ?src` | two queries per property (24 files); every name an alias | Owner, Rec. |
| 219 | 10-28 | P0-S12 T04 (Q59) | T04 checks every item is a concept with its TSV names and every kind is `wikidata_label` or `wikidata_alias`; "untrusted after seeding" stays in P0-S13 T08 | T04 runs the seed (fails until P0-S13) | Owner, Rec. |
| 220 | 10-28 | Malformed QID (Q60) | The rest of the release loads; the row is a documented exclusion in `counts.excluded` naming the QID; T03 asserts it | reject the release | Owner, Rec. |
| 221 | 10-28 | Vocabulary approval (Q61) | `std vocab approve --file F` (owner-only) prints and requires the typed confirmation `approve vocab <sha256>`; it is added to 02 §4 | tests insert the event with their own SQL | Owner, Rec. |
| 222 | 10-28 | Vocabulary YAML (Q62) | The file is a top-level YAML list of items; names are `(label_en, 'en', vocab_label)` and `(alias.text, alias.lang, vocab_alias)`; a `maps_to` target must exist as a loaded concept, else the load fails naming it | leave `maps_to` targets unchecked | Owner, Rec. |
| 223 | 10-28 | Missing vocabulary draft (Q63) | P0-S12 T05 and T07 use generated YAML; T06 also loads the owner's file and fails as "Owner gate" until it exists. Owner action: run `docs/handoffs/03-seniority-function-draft.md` before P0-S12's YAML part | tests use the owner's file only | Owner, Rec. |
| 224 | 10-28 | Duplicate vocabulary id (Q64) | A duplicate `id` makes the load exit non-zero naming the id (J11); T07 asserts it | — | Owner, Rec. |
| 225 | 10-28 | Untested P0-S12 rules (Q65) | Tests are added for the Wikidata attribute names per property (at least), then the WDQS fallback, `maps_to` and `definition` | leave them to the red team | Owner, Rec. |
| 226 | 10-28 | `--db` name case (Q66) | `std profile run --db NAME` accepts the name in either case | upper case only | Owner, Rec. |
| 227 | 10-28 | Profile counts (Q67) | `distinct_count` = distinct non-NULL values, blanks included; `null_count` = NULL rows; `blank_count` = non-NULL rows blank by `norm.is_blank`; JSON compared as text, arrays as whole values | other definitions | Owner, Rec. |
| 228 | 10-28 | ClickHouse schema name (Q68) | `profile_column.schema_name` of a ClickHouse column is the database name | — | Owner, Rec. |
| 229 | 10-28 | Denied tables (Q69) | A denied table is reported in `work.profile_run.error` as `error: permission denied` plus the table name, with no `profile_column` row, and the run finishes; the second fixture user gets REFERENCES (PG) / SHOW COLUMNS (CH) so the table is visible; ClickHouse read-only users need `SELECT ON system.parts` (90-owner-actions §3); T04 runs on PG and CH | — | Owner, Rec. |
| 230 | 10-28 | Share denominators (Q70) | Shares are over the distinct non-NULL values, blanks included | — | Owner, Rec. |
| 231 | 10-28 | Share precision (Q71) | No rounding; tests compare shares to 1e-9 | a fixed rounding | Owner, Rec. |
| 232 | 10-28 | P0-S16 T05 (Q72) | T05 measures as #204, runs on PG and CH, and the run reports `distinct_count` 2,000,000 | — | Owner, Rec. |
| 233 | 10-28 | P0-S16 T06 cost (Q73) | Keep 200 Hypothesis examples; measure at implementation; if the mutation gate stalls, the plan names a pure share function for T06 | a test-own `max_examples` (C5) | Owner, Rec. |
| 234 | 10-28 | P0-S16 T07 (Q74) | T07 uses 6,000 distinct values, rewrites the rows in another order between runs, and checks the `languages` JSON shape (two-letter keys, positive counts, sum ≤ 2,000) | equality only | Owner, Rec. |
| 235 | 10-28 | P0-S16 T01 (Q75) | T01 also checks that only text-like columns are profiled, that a second PG schema is included and that the `source_db` row exists | — | Owner, Rec. |
| 236 | 10-28 | Untested P0-S16 rules (Q76) | Tests are added at least for the length percentiles and histogram and `suspect_invalid_share` | leave them to the red team | Owner, Rec. |
| 237 | 10-28 | P0-S16 MUTATE.txt (Q77) | `bindings/heuristics.py` stays listed; its kill rate rests on the implementer's unit tests | drop it | Owner, Rec. |
| 238 | 10-28 | mypy overrides (Q1) | The `[[tool.mypy.overrides]]` for openpyxl and lxml are approved (C5), review date 2027-04-28 | pinned stub packages | Owner, Rec. |
| 239 | 10-28 | Missing P0-S07 loaders (Q2) | The NACE, `cip2010_cip2020` and `statcan_cip_iscedf` loaders are deferred to the steps that get their files (90-owner-actions §1–2) | add the download URLs now | Owner, Rec. |
| 240 | 10-28 | `%` in identifiers (Q3) | `pg_ident` raises `IdentifierError` for a part containing `%`, with a message to rename (psycopg reads `%` as a placeholder when parameters are bound) | keep and document | Owner, Rec. (assistant noted #178 chose escaping for backslashes; escaping `%` was not checked for feasibility) |
| 241 | 10-28 | TRUNCATE as `std_admin` (Q200) | A plain `TRUNCATE work.decision_event` fails on the foreign keys before the trigger; P0-S04 T04 checks that it fails with any error and that `TRUNCATE … CASCADE` fails with "append-only" | change the schema so the plain form reaches the trigger | Owner, Rec. |
| 242 | 10-28 | Every event applier takes the lock (Q201) | `refdata/stage.py::apply_until_done` (used by `std refdata load`) takes the same stdwork advisory lock as `std events apply` (#185) | leave it (order holds per process only) | Owner, Rec. |

## Cloud run, Docker Hub rate limit (2026-10-28)

Every Docker error the run recorded on 2026-10-28 (06:00, 08:59, 13:54) is `429 Too Many Requests` from `registry-1.docker.io`, even on HEAD requests, which Docker Hub does not count; the "500" lines wrap the 429. Docker Hub allows 100 anonymous pulls per 6 hours per IP and 200 per 6 hours per free account (docs.docker.com/docker-hub/usage, checked 2026-10-28). A run pulls about 3 to 7 images, so the limit is most likely used up by others sharing the cloud's outgoing IPs (inference, not checked). Owner chose "Login + mirror".

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 243 | 10-28 | Docker Hub pulls in the cloud | `scripts/cloud_setup.sh` starts dockerd with `--registry-mirror=https://mirror.gcr.io` and, when the cloud environment sets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (a Public Repo Read-only token), logs in to Docker Hub with the token on stdin; a failed or missing login only warns. Image pins stay by digest. Owner action: create the token and add both variables to the `standard-impl` environment (90-owner-actions.md §0, LAUNCH.md §3) | keep retrying each tick (runs stall for hours); copy the images to ghcr.io (the cloud proxy already blocks github.com; changes locked image names); mirror only (it caches only frequently pulled images) | Owner, Rec. |

## Run moves from the cloud to a local agent; P0-S01 to P0-S12 owner questions (2026-10-29)

On 2026-10-29 the run had stopped on P0-S10's disk use (one full GeoNames load needs about 25 GB at its peak; four ran at once on the cloud's ~39 GB) and on 24 open questions. The assistant wrote them up (options, the lead's picks, its own). The owner answered the questions "All as I recommend" and then moved the run off the cloud. Owner, on the run location: "i want to run and test and ci test here but databases should be on remote … all databases and docker services except what each projects really need like langfuse should be on remote". On the agent: "you should not continue implementation and run by yourself you should write guide … that agents is only one lead and could not able to create sub agents". On libpostal: "tell it to download libpostal but don't delete it after test is finished. and ask about model on phase 2". The test server's layout and rules are its own `/home/benchmark/README.md`; its SSH target is in the git-ignored `.env.ssh`, which agents use but never print.

| # | Date | Topic | Decision | Rejected alternatives (why) | By |
|---|---|---|---|---|---|
| 244 | 10-29 | Where the run happens (supersedes the cloud part of #131) | The hourly cloud routine stops (`Autonomy: off`). The run continues on the owner's laptop with one agent, in sessions the owner opens; code, tests and the CI checks run on the laptop | keep the cloud routine (disk, Docker Hub limits, container restarts); a hybrid with local checks only for full loads | Owner |
| 245 | 10-29 | Git remotes | GitLab (`ssh://git@git.personal.com/bayern/standard.git`) is `origin`; GitHub is `github`. `origin` has both URLs as push URLs, so every push goes to both | keep GitHub as origin; GitLab only | Owner, Rec. |
| 246 | 10-29 | Databases and Docker services on the test server | No database and no Docker service runs on the laptop, except tools a project needs for itself (for example langfuse). Tests start their throwaway containers (labelled `std.test=1`, removed after the run) on the test server's Docker through an SSH-forwarded Docker socket and connect over the LAN. The server's own stacks are never touched; `diffbot-pg` and `zoominfo-ch` are read-only | containers on the laptop (owner rule); fixed stacks with a database per test (a larger plan change) | Owner, Rec. |
| 247 | 10-29 | Harness change for remote containers | An owner item for the run, as a `TEST P0-S01` commit: the locked harness (`tests/support/containers.py`) publishes container ports on the server's LAN interface and connects to the server's address when the Docker host is remote (Ryuk included), and stays on `127.0.0.1` for a local Docker; a new P0-S01 test covers both. The server's firewall admits only the laptop (10.10.9.137) to container ports | change the server's firewall or Docker defaults (not the run's to change) | Owner, Rec. |
| 248 | 10-29 | Reference files | Releases (`STD_DATA_DIR`) live on the server in `/home/benchmark/data/public/reference-data/` (`releases/<source>/<version>/`, with `MANIFEST.json` and `SHA256SUMS`). The laptop mounts that folder with `sshfs`: read-only for tests and loads, read-write only while `std refdata fetch` or `register-manual` writes a new release. `sshfs` is installed by the owner (sudo) | files on the laptop (owner rule: data lives on the server) | Owner, Rec. |
| 249 | 10-29 | Roles without subagents | One session per role per step: the owner opens a fresh session and pastes the role's start line from `local/GUIDE.md` (test writer, lead check, implementer, red team, lead accept). A fresh session has no memory of the code it checks, which keeps the independence the separate agents gave. The role files in `.claude/agents/` stay the role cards. Only one session works at a time | one session for all roles (it checks its own code); the owner or the assistant replaces the red team | Owner, Rec. |
| 250 | 10-29 | Where the guide and the run state live | New `docs/implementation/local/GUIDE.md`. `60-cloud-run.md` stays the run rules (commit prefixes, states, rounds, deferral table), because the locked `verify.sh` and guards cite it. `cloud/HANDOFF.md` stays the run state at its path (the guard's `LEAD:` rule is unchanged). `cloud/SUPERVISOR.md` and `cloud/LAUNCH.md` move to `docs/archive/cloud-run/`, each leaving a pointer | move HANDOFF.md (needs a guard change); archive 60 too (locked files would cite an archived file) | Owner, Rec. |
| 251 | 10-29 | Setup | The assistant records the decisions; the agent does the machine setup and the harness item by `local/GUIDE.md` §3–§4, the owner installs `sshfs` and logs the server's Docker in to Docker Hub if pulls hit the limit | the agent also records the decisions | Owner |
| 252 | 10-29 | CI | The CI checks run on the laptop before every push (G3); the GitHub Actions workflows stay on the GitHub mirror and are not relied on | port them to GitLab CI (no runner checked) | Owner, Rec. |
| 253 | 10-29 | Verify mode | The local agent runs the full `scripts/verify.sh --step <step>` (no `--cloud` deferrals). Releases the cloud could not get (ESCO, NACE, ROR, Wikidata once its gate opens) are fetched or registered onto the server first; the checks listed in `cloud/LOCAL_VERIFY.md` are run as part of the run | keep `--cloud` deferrals | Owner, Rec. |
| 254 | 10-29 | libpostal | The agent obtains the libpostal image as `docker/libpostal` describes, on the server's Docker (a Docker service, #246), and never deletes it after tests; its image ID is recorded in `cloud/HANDOFF.md` and replaces the lost local pin (#104, #169) through an owner question if the plan's ID differs | keep the lost pin (the image no longer exists, #169) | Owner |
| 255 | 10-29 | GPU models | Where the phase-2 models run is decided at phase 2: the agent asks the owner before P2-S02 | decide now | Owner |
| 256 | 10-29 | P0-S10 disk (supersedes the cloud constraint) | Full-release tests run on the server's Docker (174 GB free on `/home`, measured 2026-10-29), where four parallel GeoNames loads (~100 GB) fit; the first full `verify.sh` measures peak disk and RAM and records them | one test worker; a leaner `stage.py` first | Owner, Rec. |
| 257 | 10-29 | P0-S01 live probe test | `test_refdata_live.py::test_last_modified_probe…` failed once in the cloud; it is re-run once (two requests from the laptop on 2026-10-29 both returned `Last-Modified: Wed, 22 Jul 2026 17:03:19 GMT`); if it fails again, both header values are recorded and it is an owner question | move live tests out of the gate | Owner, Rec. |
| 258 | 10-29 | P0-S09 readings (P0-S09-a to -e) | T06 also generates a small ELF release (so `loaders/elf.py` is mutation-tested); a ROR name gets one name per type it carries; ROR `external_id` is the full URL `https://ror.org/…` (ground-truth-guide `authority_id` is a URI); only `ACTIVE` GLEIF `rr` relationships become parents, `INACTIVE` ones are kept in attributes; the ELF migration is `stdref/0004_legal_form.sql` (0003 is taken, #179) | inactive relationships as parents; reuse 0003 | Owner, Rec. |
| 259 | 10-29 | P0-S10 readings (P0-S10-a, -b) | `counts.excluded` counts the empty names and the link/wkdt/post rows; a name with both `isPreferredName` and `isShortName` gets `geonames_alt_preferred`; T06 asserts both | empty names only; short wins; two names | Owner, Rec. |
| 260 | 10-29 | O*NET crosswalk codes without a dot (P0-S08 red team 28) | A crosswalk code without a dot (1–4 digits) is an ISCO-08 code and goes to `isco08_onet`; ESCO occupation codes always have a dot. With the 2026-10 workbook: `esco_onet` 7,706 rows, `isco08_onet` 921 rows (supersedes the numbers of #202) | keep 7,714/913 and accept a rejected load; skip with a count | Owner, Rec. |
| 261 | 10-29 | Parents in another authority (P0-S08 red team 29) | A parent target (for example `iscoGroup` → `isco08`) missing from that authority's active release fails validation naming it; while that authority has no active release the parent link is deferred and loaded when it activates, as crosswalk rows are (#192) | leave unchecked (`iscoGroup` 9999 loaded active) | Owner, Rec. |
| 262 | 10-29 | ESCO file headers (P0-S08 red team 30) | The skill-pillar relation and `ISCOGroups_<lang>.csv` headers are decided when the real ESCO files are on the server (G-ESCO) | decide now without the files | Owner, Rec. |
| 263 | 10-29 | P0-S11 readings (P0-S11-a to -e) | PSL counts are `counts.icann_rules` and `counts.private_rules`; CPE derived titles are a set per concept and the version is the title's last word; quoted CPE vendor and product are stored unescaped and T06 adds a quoted case; titles come from every title, deprecated and non-English included; a cached `registered_domain` keys on `STD_DATA_DIR` | one `counts.rules`; keep duplicates; escaped values | Owner, Rec. |
| 264 | 10-29 | P0-S12 readings (test writer 13–15) | T08 maps both P4652 and P4644 to `esco_uri`; new rows T09 (a `maps_to` target missing → the load fails naming it, #222) and T10 (`definition` is stored); the WDQS fallback is tested on the laptop once the QLever gate opens; `std vocab approve` only records the file's SHA-256 and `std vocab load` validates, so T07 asserts that approval succeeds and the load fails naming the duplicate id | approval validates items; leave the rules to the red team | Owner, Rec. |
| 265 | 10-29 | Process rules | Only one session works at a time, and a session never starts a second full-release load while one runs. An implementer never builds on an open owner question: the step waits or it works on another part (A1). Both are in `local/GUIDE.md` §6 | leave them implicit (the cloud's parallel agents crashed each other's database and corrupted a shared release; P0-S11 was built on unanswered questions) | Owner, Rec. |
| 266 | 11-03 | Roles as subagents (supersedes the one-role-per-session rule of `local/GUIDE.md` §5, #249) | One lead session starts the test writer, implementer and red team as subagents, one at a time; each is a fresh context and replies in at most 10 lines. Rules: `local/LEAD-RUN.md`. Owner: "i choose option one but not for this session i start new session with opus 5.5 lead and it could have access to sonnet 5.5 and haiku 5.5 too" | separate sessions per role (every cold start re-reads HANDOFF, the role card and the plan; most tokens) | Owner, Rec. |
| 267 | 11-03 | Where work lands | Everything stays on `impl/phases-0-3`; `main` stays clear. Main was merged into the branch once (the GitLab CI files) on the owner's "merge it". Owner: "everything should stay on this branch not on main. main should stay clear" | working on main (B1) | Owner |
| 268 | 11-03 | Usage limits and context | The lead reads `get_usage`, saves state and stops at 85% of the 5-hour or the weekly window, and tries a scheduled wake-up at the reset (untested). It also hands over to a fresh lead at 35% context. Reading HANDOFF.md whole is forbidden (43 KB). Owner: "when it close to session limit should save everything and stop and then continue when session limit reset"; "it should not use context size a lot" | stop at 75% or 90%; resume by hand only | Owner, Rec. |
| 269 | 11-03 | Autonomy and GitLab runner | The lead runs through one phase and stops at owner questions, gates, a FAIL after round 3, blocks, and the phase end. The GitLab runner runs the cheap checks (docs, TODO, Docs-line, contract guard) on every push; `verify.sh` stays on the laptop against the server's Docker | stop after every step; run through all phases; `verify.sh` on the runner (needs the server's Docker; runner location not known) | Owner, Rec. |
| 270 | 11-03 | Loop caps, red-team models, wake-up checks (adds to #266–#269) | A step's tests may be rejected twice, then an owner question; an implementer may run 3 times per step (red-team fixes not counted), then an owner question; a red-team round 3 is the last (60 §4). The red team's model follows #160 (Opus for 12 risk steps, Sonnet otherwise). After a limit stop the wake-up checks every hour until the window resets, at most 6 checks (the cap is the agent's proposal, owner can change it); the lead records the 5-hour usage percent per step. Owner: "it should check every 1 hour. do you agree?" | unlimited retries; stop at once without a retry | Owner, Rec. |
| 271 | 11-03 | Headroom before launching an agent (adds to #268) | The lead starts an agent only if the 5-hour usage percent plus that role's largest measured cost stays below 85; until measured, only below 85. Owner: "Yes, add it" | check only against the 85% stop (an agent started at 84% can hit the limit mid-run and be lost) | Owner, Rec. |
| 272 | 11-03 | Context handover at 20% (supersedes the 35% in #268) | The lead hands over to a fresh session at 20% context, not 35%. The owner's `~/.claude/settings.json` has `autoCompactWindow` 200000 as a safety net, so auto-compact fires near 200k tokens. Owner: "20% safety net" | 35% (350k tokens, every turn re-reads it); a fresh lead after every step (owner pastes the prompt each time) | Owner, Rec. |
| 273 | 11-03 | Run on the laptop while the test server is down (supersedes #246 and the server parts of #247, #248) | Tests and databases run on the laptop's own Docker with the default `127.0.0.1` harness; no tunnel, no mount, no harness item #247. `local/LEAD-RUN.md` §6 lists the changes. Owner: "my remote machine is not available because of some reason. so implementation of standard should stay on this device" | wait for the server | Owner, Rec. |
| 274 | 11-03 | Releases in `~/std-data` | `STD_DATA_DIR=$HOME/std-data`, outside the repo; fetched directly, free disk checked before every load (G2) | a mounted server folder (unavailable); another disk (none named) | Owner, Rec. |
| 275 | 11-03 | One pytest worker (chosen option b of the P0-S10 disk question) | `PYTEST_XDIST_AUTO_NUM_WORKERS=1` for every `verify.sh`; about 48 GB free disk, one GeoNames load peaks near 25 GB | more disk first; a leaner staging design | Owner, Rec. |
| 276 | 11-03 | Live checks deferred | The read-only checks on `diffbot-pg` and `zoominfo-ch` (P0-S17, P1-S15) are deferred and those parts marked `blocked-owner` until the server is back | stop the run at P0-S17 | Owner, Rec. |
| 277 | 11-04 | Context handover at 20 points above the session's start (supersedes #272) | The lead records `context.percentUsed` at session start in HANDOFF and hands over when it is 20 or more points above that value. A fresh lead session already starts at 46% (tools, system prompt, memory), so the absolute 20% of #272 stopped every session at once. Owner, 2026-11-04: "20 points above start" | an absolute stop such as 70% | Owner, Rec. |
| 278 | 12-03 | P0-S03 T90 mutation fixture (percent) | **APPROVED**: the one-line edit in `tests/contract/p0_s03/test_p0_s03_mutants.py` (the `%` removed from the hostile fixture, plus the comment "input changed 2026-11-18: pg_ident refuses % (plan P0-S03, T94)"), exactly the diff of HANDOFF 2026-11-18 21:16Z; the pending percent-check IMPL (3747218) lands with it and `tests/contract/p0_s03` runs green (21 passed) | leave T90 red; change pg_ident back | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
| 279 | 12-03 | P3-S09 prune unit-test fixture | **APPROVED**: the fixture edit already committed as 747218c; `tests/unit/test_ops_backup.py::test_prune_deletes_old_dailies_and_reports_size_and_sha` runs green (1 passed) | keep the mutation-run stats pass blocked on the unit failure | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
| 280 | 12-03 | Guard allowlist for old commit subjects | **ALLOWED**: `check_contract_untouched` consumes an explicit sha list `scripts/guards/commit-allowlist.txt` (never a rule change): 5b0f37c, 52dcaa8, 0bec62e, 09cf03a, 2373cb8, c8d1fbe, f1be5f7, d16b4a1, 0ce4c6f, 1a26908, d23f7a8 (subjects carrying the extra "[skip ci]" marker; paths still checked as the recorded role). When the subject failures stopped masking, two old REDTEAM commits with an off-list report name (a8c4d1f `evidence/P1-S04/REDTEAM_round4.md`, 693b8d0 `evidence/P0-S09/REDTEAM_round2.md`) surfaced and got named-sha `path` entries; flagged to the owner in the final report | rewrite history (forbidden, B1); weaken the prefix rule | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
| 281 | 12-03 | Ruff exclude `evidence/**` | **ALLOWED**: `extend-exclude` gets `evidence/**` with a C5 note (reason: probe scripts and run logs of the test rounds, not shipped code; approval: owner 2026-12-03; review 2027-03-03); the probe files stay unchanged (confirms the 2026-11-18 decision 4) | fix 1967 lint errors in 44 evidence files | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
| 282 | 12-03 | G-SRC acceptance databases | **ALLOWED**: the live acceptance (P0-S16 profiling, P0-S17, P1-S15) runs against `diffbot-pg` (PostgreSQL 16, port 5401, db `testdiffbot`) and `zoominfo-ch` (ClickHouse, http 8101, db `testzoominfo`) on host 10.10.9.41, **mode R (read-only) only**; nothing is ever written there; credentials stay on the box's own README, never in the repo | run acceptance only on throwaway containers | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
| 283 | 12-03 | Reference-data registration | **APPROVED**: the agent may run `std refdata register-manual` for **esco** (from the cached copy 1.2.1 on 10.10.9.41, after verifying its MANIFEST sha256) and for **nace2/nace21** after its own verified download from the official Eurostat URLs (handoff 02 checklist, URL+sha256 recorded) | leave G-ESCO/G-NACE closed and the P0-S08 T01–T04 deferred | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
| 284 | 12-03 | Confirmed owner decisions 1–7 of 2026-11-18 | (1) P1-S02 bad cell: fail only that value, the rest of the column loads, the run ends normally; (2) P1-S01 F1: new migration `CHECK (valid_to IS NULL OR valid_to >= valid_from)` on `work.value_mapping` (existing data checked first); (3) P1-S01 F2: enforce — reject cross-binding `raw_variant` and nonexistent `part_value_ids`; (4) ruff: exclude `evidence/` (#281); (5) 1a26908 "Keep it" (formatting-only touches to five locked tests, approved); (6) `ARCHITECTURE.md` and `TECHNICAL_IMPLEMENTATION.md` after the weekly reset (now: this run, Q6); (7) mypy runs with the `review` extra installed (argilla==2.8.0), no ignore override | the rejected options of the 2026-11-18 chat | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
| 285 | 12-03 | Confirmed owner decisions 8–11 of 2026-11-18 | (8) P3-S10 F1: new migration adds the TRUNCATE-blocking trigger to `work.write_history_key` like the other record tables in 0017; (9) every unbounded lock wait gets ONE shared 60 s helper (one-line error naming the holder, "retry later"; backup excluded — it keeps its documented `STD_BACKUP_LOCK_WAIT_S` exit-6 behavior); (10) `std entity at --date` without an offset: reject with a one-line error asking for `+HH:MM`; (11) `CHECK (trgm_threshold BETWEEN 0 AND 1)`; items 8+11 and F1/F2 batch into as few migrations as the numbering rules allow (each refdb migration costs a ~40 min volume rebuild) | unbounded waits; accept naive dates; no check | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
| 286 | 12-03 | Confirmed owner decisions 12–14 of 2026-11-18 (P3-S05) | (12) survivor of an accepted suggestion merge = the suggestion's target (a suggestion "B into A" keeps A; the reviewer chooses the direction when accepting); (13) build the executor command that performs accepted `std_merge_suggest` items via the existing merge code (no second implementation); (14) GLEIF `MERGED` → create a merge suggestion for review, never an automatic merge | survivor = source; a second merge implementation; auto-merge | owner decision, relayed via the verifier agent's prompt `docs/implementation/local/EXECUTE-2026-12-03.md` |
