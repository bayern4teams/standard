# Global Entity Standardization Platform: Design v0.2

Status: consolidated decisions as of 2026-10-19. **Nothing is implemented yet.**

Companion documents:

| File | Content |
|---|---|
| `matching-architecture.md` | tiers, thresholds, evidence |
| `models.md` | model analysis and shortlist |
| `reference-data-setup.md` | sources, downloads, Docker, update intervals |
| `search-architecture.md` | all search tasks; DBA part |
| `ground-truth-guide.md` | ground truth and benchmark procedure |
| `research.md` | write-back, storage and update research |
| [implementation/](implementation/00-README.md) | step-by-step implementation plans for phases 0–3, with locked tests (decision-log #99–#130) |

Superseded: the first draft of this file, and `docs/archive/architecture.md` (Redis, Spark and MinIO are not used; see §2).

---

## 1. Decisions

### 1.1 Scope and principles

| # | Decision |
|---|---|
| D1 | Turn normalized values from **any number of PostgreSQL and ClickHouse databases** into stable, platform-owned canonical entity IDs. Internal use only, inside the project. |
| D2 | **No hardcoded schemas.** Databases, tables and columns are discovered. Connections are configured per database in env files (with `.env.example` and setup commands). |
| D3 | v1 entity types: **skills, job titles/occupations, majors/fields of study, organizations/legal entities, industries, technologies**, plus locations, countries and languages, which are also needed as context. All in v1. |
| D4 | Every component is open source and runs locally. Model licences: non-commercial licences are acceptable for internal use, but an equivalent permissive model is preferred. |
| D5 | Precision first. **Default error target 1%** for automatic approvals, adjustable per entity type after measuring how often humans agree. |
| D6 | Record-level entity resolution (deduplicating whole company records) is a **separate later module**, not v1. |
| D7 | Skill and technology are **separate entities linked by a relation**, e.g. `Python (programming language)` ↔ the skill `Python programming`. |

### 1.2 Input handling

| # | Decision |
|---|---|
| D8 | **Column-type detection:** the app scans tables and suggests "column X holds entity type Y" (name heuristics + matching sample values against the reference + a model vote). A **human confirms**; an agent confirms later. Nothing runs on an unconfirmed column. |
| D9 | **Multi-value cells:** split only when the format is clearly a list (e.g. a JSON array). Unclear cells are flagged. |
| D10 | **Invalid values** (e.g. descriptions in name columns) are marked `invalid` and reported. The app also tries to recover the real value from other columns (e.g. parse a full address). |
| D11 | Context comes from other columns or joined tables (country, domain, industry…). It is optional, but required for automatic approval of organizations (country, domain or identifier) and of ambiguous locations. |
| D12 | Processing works on **distinct values**, streamed (server-side cursors / `GROUP BY`). Tables are never cloned, and data is never loaded fully into RAM. |

### 1.3 Output, written into the source databases

| # | Decision |
|---|---|
| D13 | Per standardized column, the app adds `<col>_std_id` (canonical ID) and `<col>_std_status` (`resolved` / `needs_review` / `ambiguous` / `invalid`). **Only the canonical ID** is written; external IDs are looked up in the reference DB. Internal ID columns are never touched. |
| D14 | **PostgreSQL:** physical columns. `ADD COLUMN` (metadata only), then chunked `UPDATE … FROM` a small mapping, with vacuum between chunks. **ClickHouse:** `ALIAS` columns computed from a dictionary, which store 0 bytes and rewrite nothing. |
| D15 | Multi-value cells get arrays: `bigint[]` / `Array(UInt64)`, plus a status array. |
| D16 | **Per-column action**, suggested by the app and confirmed by a human: add ID/status columns, and optionally **in-place correction**. |
| D17 | In-place correction rules: only for **exact** matches; the original value is saved in the app's **history table** first; the new value is **en-US**; proper names (organizations, brands, products) get the **official registered name**; if an entity has no English name, the original is kept and only the ID is written. |
| D18 | Later changes (review approvals, merges, redirects) **propagate automatically** to rows already written. |
| D19 | **Write modes per database**, auto-detected from privileges and confirmed by a human: **D (default)** the app generates a DDL script for the DBA and has `UPDATE` only on its own columns; **W** the app alters tables itself; **R** read-only, results stay in the app's DB. |

### 1.4 Reference data

| # | Decision |
|---|---|
| D20 | **One PostgreSQL 17 + pgvector server** (own Docker Compose file) with **two databases**. **`stdref`** holds the authority data **and** the platform's canonical entities, names, relations, external IDs and redirects; it is **reused by other projects**. **`stdwork`** holds everything about our input data: observed values, mappings, suggestions, reviews, write history, the queue and bindings. |
| D20a | Consequences of two databases. **No cross-database foreign keys**: safe because entity IDs are never deleted or reused (D33), plus a nightly orphan check. **No atomic writes across both**: the decision log in `stdwork` is written first and applied to `stdref` idempotently until both match (outbox pattern). **Backups**: both taken together while no run is active. |
| D20b | Other projects read `stdref` only through a **read-only role** and **stable public views** (e.g. `public_api.entity`, `entity_name`, `entity_relation`, `external_id`, `redirect`), which always resolve merges to the surviving entity. Internal tables may change; the views are a versioned contract. |
| D21 | Sources per type: see `reference-data-setup.md` §1. Includes a **Wikidata SPARQL extract** in v1; the full dump comes in a later version. |
| D22 | **Names are stored once per entity**, with a name type (legal / common / short / full / former / alias) and a language. Readers get them through views and joins, never as copies in source rows. |
| D23 | Updates: one daily check job; each source has its own interval matching its publication schedule. Process: stage → validate → diff → impact report → apply. Safe changes apply automatically; anything touching approved mappings goes to review. **ESCO is downloaded manually** (its form emails the link). |
| D24 | Raw releases live in a plain folder with checksums (`releases/<source>/<version>/`). MinIO is not used (archived Feb 2026). |

### 1.5 Matching (`matching-architecture.md` §4)

| # | Decision |
|---|---|
| D25 | **Fixed backbone plus measured slots.** Tier 0 deterministic (the **only** tier that approves automatically) → tier 1 retrieval (smallest k that still contains the right answer) → tier 2 decision model → tier 3 reasoning LLM with reference-search tools (no internet) → tier 4 review. Whether tiers 2 and 3 run, and which models fill them, is decided per entity type by the benchmark. |
| D26 | AI tiers **only suggest**. Tiers use **different model families**, and tier 3 does not see tier 2's answer. |
| D27 | Match types, from the value's point of view: `exact`, `value_narrower`, `value_broader`, `related`, `none`. |
| D28 | Model serving: llama.cpp / vLLM / SGLang through an OpenAI-compatible API (switching is a config change), plus an adapter for decision models. Shared remote GPU: timeouts and retries; when retries run out, those values are **queued and the run continues**. Models run in **sequential phases** per batch. Speed is measured first; more GPUs are added only if the numbers require it. |
| D29 | **Review:** bulk confirmation is allowed (each item is still recorded with its reviewer). Review decisions add aliases, so tier 0 resolves more values each run. A **5% random audit** of tier-0 approvals verifies the error target. |
| D30a | Benchmark results change the production config (`match_policy`) **only after the owner approves the report**. Every model download for benchmarking is **confirmed per model** before it happens. |
| D30 | Ground truth (`ground-truth-guide.md`): 300 labels per type, then growing; Argilla; agent proposes, human decides; model rotation + 20% blind subset; second labeler on 10% of hard types; 2/3 calibration, 1/3 test. Stored in `/home/bayern/Projects/ground-truth/`. |

### 1.6 Operation and search

| # | Decision |
|---|---|
| D31 | Runs are started by a person (CLI) or by another program in the project. **No real-time API in v1.** |
| D32 | No separate search engine in v1. Candidate search uses PostgreSQL `pg_trgm` + `pgvector`. Vectors are used **only for concept taxonomies**; companies and places use spelling search plus filters. User-facing search is the DBA's job (`search-architecture.md`). |
| D33 | Canonical IDs are `bigint` and never reused. **Merge** gives a redirect. **Split** gives a reviewed reassignment, never a guess. Full history allows answering "what did value X map to on date D". |
| D34 | Design decisions, including rejected options, are kept in the append-only `decision-log.md`. |
| D35 | **Everything is recorded, forever** (`stdwork.decision_event`, append-only, no UPDATE/DELETE rights). Each event has an actor (human / agent / rule / system), a time, a reason and evidence. Recorded actions: column-type suggest/confirm/reject · column-action and write-mode confirm · tier-0 auto-approve · every AI suggestion of every tier (model, prompt hash, probabilities, evidence) · review approve/reject/edit (incl. bulk confirms, recorded per item) · candidate rejection · alias added/retired · entity proposed/approved/rejected/merged/split · write-back with old/new value · audit samples and results · release staged/validated/activated + impact report · policy/threshold changes and benchmark approvals · GPU queue/retry events. |

---

## 2. Architecture

```mermaid
flowchart LR
  subgraph Sources["Input DBs (PostgreSQL / ClickHouse, any schema)"]
    SRC[(tables)]
  end
  subgraph Files["releases/ folder"]
    REL[authority files + checksums]
  end
  subgraph Ref["PostgreSQL 17 + pgvector server (docker/refdb): stdref + stdwork"]
    ENT[stdref: authority data · entities · names · relations · redirects]
    DEC[stdwork: observed values · mappings · decisions · history · queue]
    BND[stdwork: bindings · column actions · write modes]
  end
  GPU[[shared GPU: embedder · reranker · decision model · reasoning LLM]]
  ARG[(Argilla: ground truth, docker/argilla)]

  REL -->|refdata check/load/diff| ENT
  SRC -->|discover + suggest types| BND
  SRC -->|distinct values, streamed| DEC
  DEC --> T0{Tier 0 rules}
  T0 -->|approve| DEC
  T0 -->|unresolved| T1[Tier 1 retrieval] --> T2[Tier 2 decision] --> T3[Tier 3 reasoning + tools]
  T1 -.-> GPU
  T2 -.-> GPU
  T3 -.-> GPU
  T3 --> RQ[Review queue: human / agent, bulk confirm] --> DEC
  DEC -->|write-back: PG columns / CH dictionary + ALIAS| SRC
```

Not used in v1, with reasons:

- **Redis.** Saved decisions are a PostgreSQL index lookup, and a cache would need invalidation on every merge.
- **Spark.** Distinct-value processing plus streaming is enough. Revisit only if measurements say otherwise.
- **MinIO.** Archived; a plain folder is enough.
- **A separate search engine** (see D32).

---

## 3. Data model

Two databases on one server (D20): **`stdref`** holds the authority, entity, name, relation, redirect and embedding tables; **`stdwork`** holds the inputs, decisions, history and queue tables.

Provisional names; proposed design, not DDL to run yet.

```sql
-- authorities & releases
authority(authority_id smallint pk, code text unique, name, license, attribution)
authority_release(release_id int pk, authority_id, version, published_on, retrieved_at,
                  local_path, sha256, status staged|validated|active|superseded|rejected)
external_concept(concept_id bigint pk, authority_id, external_id, concept_type,
                 status active|deprecated|removed, replaced_by, unique(authority_id, external_id))
external_concept_version(concept_id, release_id, content jsonb, content_hash, pk(concept_id, release_id))
concept_crosswalk(from_concept, to_concept, match_type, source_release_id)

-- canonical entities
entity(entity_id bigint identity pk, entity_type, subtype, status proposed|active|rejected|merged|split|deprecated,
       version int, created_event_id)
entity_name(name_id pk, entity_id, name, norm_name, lang, name_type legal|common|short|full|former|alias|abbreviation|code,
            trusted bool, scope_binding_id null, scope_context jsonb null,
            source_release_id null, event_id null, valid_from, valid_to)
entity_embedding(name_id pk, model_id, embedding halfvec(n))        -- concept taxonomies only (D32)
entity_external_map(entity_id, concept_id, match_type, event_id, valid_from, valid_to)
entity_relation(subject_id, relation_type, object_id, source_release_id, event_id, valid_from, valid_to)
entity_redirect(old_entity_id pk, new_entity_id, event_id)
entity_split(old_entity_id, new_entity_id, event_id)

-- inputs (dynamic)
source_db(db_id pk, name, kind postgres|clickhouse, env_prefix, write_mode D|W|R, write_mode_confirmed_by)
source_binding(binding_id pk, db_id, schema, table, column, entity_type, value_format,
               context_sql, detection_score, status suggested|confirmed|rejected, confirmed_by)
column_action(binding_id pk, add_id_columns bool, in_place_correction bool,
              id_column_name, status_column_name, confirmed_by)
observed_value(value_id pk, binding_id, value, norm_value, context jsonb, context_hash, occurrences,
               first_seen, last_seen, unique(binding_id, norm_value, context_hash))

-- decisions (append-only history)
value_mapping(id pk, value_id, state resolved|needs_review|ambiguous|invalid|unresolved,
              entity_id null, match_type, method, tier, score, pipeline_version,
              event_id, valid_from, valid_to)        -- unique current row per value_id
suggestion(value_id, tier, model_id, entity_id, match_type, probability, evidence jsonb, created_at)
candidate_rejection(norm_value, entity_type, scope_binding_id, scope_context_hash, entity_id, entity_version, event_id)
decision_event(event_id pk, at, actor, actor_type human|agent|rule|system, action, payload jsonb)
write_history(id pk, db_id, table, row_key jsonb, column, old_value, new_value, event_id, at)   -- D17 undo
work_queue(value_id, tier, reason gpu_unavailable|…, attempts, next_try_at)                      -- D28
match_policy(entity_type, error_target, audit_rate, k, tier2_model, tier3_model, enabled_tiers)
```

---

## 4. Implementation phases (all six types in v1, built in this order)

| Phase | Content | Exit criteria (measurable) |
|---|---|---|
| 0 | Docker services, reference schema, release loaders for every source, profiling of the input DBs | All sources loaded with checksums. Profile per database: distinct counts, languages, invalid columns, multi-value columns. |
| 1 | Tier 0, column detection + confirmation, write-back (D modes, PG + CH), history, audit sampling | Re-running unchanged input makes 0 matcher calls. Write-back reversible from `write_history`. 0 table clones. |
| 2 | Tiers 1–3 as measured slots, review queue with bulk confirm, alias growth | Benchmark report per type (ground truth). Smallest k per type chosen. |
| 3 | Release diff/impact automation, merges/splits, propagation | A release import changes 0 mappings without a decision event. |

Parallel track: ground-truth work (`ground-truth-guide.md`).

---

## 5. Open items

1. ~~Production review tool~~ **decided: Argilla**, the same tool as ground truth.
2. ~~Seniority / job-function vocabulary~~ **decided: the app ships a draft list**, the owner approves it, and later changes go through review.
3. **Reviewer capacity:** unknown; to be measured during ground-truth labeling.
4. ~~Plain folder vs object storage~~ **decided: plain folder** with checksums.
5. ~~Reference DB layout~~ **decided:** two databases on one server, `stdref` + `stdwork` (D20–D20b).
6. **Unverified licences and URLs:** `reference-data-setup.md` §9.
7. **Input database list and credentials:** to be provided.
