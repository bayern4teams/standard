# Reference-Based Search Architecture (for DBA implementation)

**Status:** recommendation, v0.2 (2026-10-19).
- §0 covers **every** search task in the project. Tasks S1–S4 are built by the app or the ground-truth tooling.
- §1–§11 describe **S5 (user search)**. S5 is out of the app's scope and is built by the DBA.

**Depends on:** the reference DB design in `design.md`. Table and column names here are provisional until that design is final.

---

## 0. All search tasks in this project, and whether a search engine is needed

There are five search tasks. Only the last one belongs to the DBA.

| # | Search task | Who searches | What is searched | Built by | Engine in v1 |
|---|---|---|---|---|---|
| S1 | **Candidate retrieval**: find entities that could match a value (main task, tier 1) | the app, in batch | the reference DB's name and alias table (text + vectors) | app | PostgreSQL: `pg_trgm` + `pgvector` + btree |
| S2 | **Reasoning-tier tools**: `search_reference(text)`, `get_entity`, `get_parents/children` | the tier-3 LLM | same as S1 | app | same as S1 |
| S3 | **Reviewer lookup**: a reviewer searches for the right entity when no suggestion is right | human / agent reviewer | same as S1 | app (CLI / Argilla) | same as S1 |
| S4 | **Ground-truth lookup**, before the app exists | labelers and their agent | raw downloaded files | ground-truth tooling | DuckDB over the files (`reference-data-setup.md` §5) |
| S5 | **User search** of people/companies by any name, language or hierarchy | end users | source rows via the reference DB | **DBA, out of the app's scope** | sections 1–11 below |

### Decision: no separate search engine (Elasticsearch/OpenSearch/Meilisearch) in v1

Reasons:
1. **S1–S3 are lookups over a bounded name table, with filters by entity type and country.** That is exactly what `pg_trgm` (trigram similarity with GIN indexes), `pgvector` (nearest-neighbour vectors with HNSW indexes) and plain btree indexes do inside the reference PostgreSQL.
2. **A separate engine means a second copy of all names**, plus a sync pipeline, plus another service. Every merge, redirect or new alias would have to reach both copies.
3. **The work is batch, not interactive.** v1 has no real-time callers, so a few milliseconds per query don't matter. Throughput comes from processing distinct values in batches.
4. **S4 is temporary** and only needs file-level queries, which DuckDB handles.

**When to add one later**, after measurement in the Phase-0 benchmark:
- trigram retrieval on the large name sets (GLEIF ~3.5M entities; GeoNames millions of places) is too slow or misses too much
- or CJK / Arabic tokenization quality is insufficient
- or S5 latency targets can't be met

The first candidates then would be Meilisearch Community Edition (MIT) or OpenSearch (Apache 2.0).

### How S1 works

**Lexical part (all entity types):**
- `norm_name` stored per name/alias; `GIN (norm_name gin_trgm_ops)`
- query: `WHERE entity_type = $1 AND norm_name % $2 ORDER BY similarity(norm_name, $2) DESC LIMIT k`
- plus exact `btree (entity_type, norm_name)` lookup for tier 0

**Blocking filters before search:**
- organizations by country / domain / legal form
- locations by country / admin region

This keeps the candidate set small and precise.

**Semantic part (vectors): only for concept taxonomies,** not for names of companies or places.

| Use vectors for | Don't use vectors for |
|---|---|
| skills, occupations, job titles, majors, industries, technologies | GLEIF companies, ROR institutions, GeoNames places |
| meaning matters: "Coder" ≈ software developer | names are proper names; similar-meaning names are not the same company |

**Why vectors aren't used for company and place names: size.**
- One 1024-dimension vector takes 4 KB as `vector`, or 2 KB as pgvector's `halfvec`, before the index.
- Embedding all names of GLEIF + GeoNames (millions of rows, several names each) would cost **tens of GB**, for little benefit.
- The concept taxonomies (ESCO ~14k skills + ~3k occupations with labels in 28 languages, O*NET titles, CIP, ISIC/NACE/NAICS, technologies) are on the order of **hundreds of thousands to ~1–2 million labels**. That is a few GB with `halfvec`. The real count will be measured in Phase 0.

Index: `HNSW (embedding halfvec_cosine_ops)`, one partial index or one table per entity type, so a search never mixes types.

**k (number of candidates):** the smallest k that still contains the correct entity ≥99% of the time on ground truth, measured per entity type (`matching-architecture.md` §4). If it can't be reached, k is capped and recall is reported.

### What this means for the DBA (S5)

S5 reuses the same reference DB objects (name table, trigram index, hierarchy). It adds only the user-facing pieces described below:
- the closure table
- the resolve / expand functions
- the indexes on source `_std_id` columns

---

## 1. What this search must do

| Need | Example |
|---|---|
| Multilingual name lookup | Query `Moscow`, `Москва` or `Moskau` returns every person or company located in Moscow |
| Hierarchy search | Query `Russia` returns rows in Moscow, Kazan…. Query `Microsoft` (with "include subsidiaries") also returns rows at Microsoft's subsidiaries |
| Typeahead | Typing `mosc` suggests `Moscow (city, RU)`, `Moscow (Idaho, US)`… |
| Any name form | Legal, common, short, full and former names, in any language |

## 2. What the standardization app provides

1. **Source rows hold only IDs.** Every standardized column gets `<col>_std_id` and `<col>_std_status`. Multi-value cells get arrays.
   - **PostgreSQL:** physical columns (`bigint` / `bigint[]`).
   - **ClickHouse:** `ALIAS` columns computed with `dictGet` from a dictionary, so they store 0 bytes (see §6.3).
2. **The reference DB (PostgreSQL) holds names once per entity.** It contains:
   - the entity
   - its name variants (type: legal, common, short, full, former; with a language tag)
   - authority aliases, e.g. GeoNames alternate names
   - relations (city → region → country, subsidiary → parent)
   - merge redirects (old ID → surviving ID)

## 3. Core principle: turn the query into IDs, then filter by ID

Industry practice: LinkedIn's search tags query text with standardized entity IDs (title, company, geo) and then searches by ID ([LinkedIn query understanding](https://www.slideshare.net/slideshow/better-search-through-query-understanding/34679364)). It runs a separate typeahead service per entity type ([patent US10606895](https://patents.google.com/patent/US10606895)).

| Approach | Storage | When aliases change | Verdict |
|---|---|---|---|
| **Query → entity IDs → filter rows by ID** | names stored once | refresh one small index | **Recommended** |
| Synonym expansion in a search engine ([Elastic synonyms](https://www.elastic.co/docs/solutions/search/full-text/search-with-synonyms)) | synonym files | reload synonyms | Only matches rows that contain the name text, and ours contain IDs |
| Copy all aliases into every row/document | aliases × rows | reindex every affected row | Rejected: breaks "names stored once" |

## 4. Reference DB objects to build

### 4.1 `search.entity_name_index` (materialized view)

| Column | Meaning |
|---|---|
| `entity_type` | skill, occupation, organization, location, … |
| `entity_id` | canonical ID **after following merge redirects** (always the surviving entity) |
| `name` | display form |
| `norm_name` | lowercased, `unaccent`-ed, whitespace-collapsed form |
| `lang` | BCP-47 tag (e.g. `en-US`, `ru`) |
| `name_type` | legal / common / short / full / former / alias |
| `rank_weight` | preferred names above aliases; optional popularity (count of source rows referencing the entity) |

Only active entities are included. Proposed, rejected and split entities are excluded.

Indexes:
- `btree (entity_type, norm_name)`: exact lookup
- `GIN (norm_name gin_trgm_ops)`: prefix, typo-tolerant and typeahead lookup ([pg_trgm](https://www.postgresql.org/docs/current/pgtrgm.html))
- Optional, per language: `GIN (to_tsvector(<config>, name))` for word-based search

### 4.2 `search.entity_closure` (table)

`(ancestor_id, descendant_id, depth, relation_type)`, including self rows with `depth = 0`.

Built from the reference DB relations (`located_in`, `subsidiary_of`, `broader`, `in_category`). Refreshed together with the name index.

| Hierarchy option | Read cost | Write cost | Verdict |
|---|---|---|---|
| **Closure table in the reference DB** | one indexed join | rebuilt on refresh | **Recommended**: hierarchy changes never touch source rows |
| Ancestor-ID arrays on every source row | fastest filter | rewrite all rows under a moved node | Rejected (storage, rewrites) |
| Recursive CTE at query time | slower | none | Acceptable fallback for rare queries |
| `ltree` paths | fast | path rewrite on move | Not needed |

Source: [comparison of adjacency list, closure table and ltree](https://dev.to/dowerdev/implementing-hierarchical-data-structures-in-postgresql-ltree-vs-adjacency-list-vs-closure-table-2jpb).

### 4.3 Functions

- `search.resolve(query text, types text[], lang text, limit int)` returns ranked `(entity_id, entity_type, display_name, score)`.
  - Ranking order: exact `norm_name`, then prefix, then trigram similarity. Within each band, order by `rank_weight`.
  - Ambiguous names return **several** candidates, e.g. Moscow RU and Moscow ID-US. The caller lets the user pick, or uses its own context. Never silently pick one.
- `search.expand(ids bigint[], include_descendants bool, relation_types text[])` returns the ID set from `entity_closure`.

## 5. Query flow

```
user text ──► search.resolve() ──► candidate entity IDs ──(user/caller picks)──►
          ──► search.expand() (optional: descendants) ──► ID set ──► filter source tables
          └─► no entity resolved ──► fallback: plain text search on raw source column
```

The "include subsidiaries / sub-locations" option is a **request flag**, never stored data.

## 6. Filtering source tables by ID

### 6.1 PostgreSQL sources (physical ID columns)

- Scalar: `WHERE city_std_id = ANY(:ids)` with a `btree` index on `city_std_id`.
- Arrays: `WHERE skill_std_id && :ids` with a `GIN` index on `skill_std_id`.

### 6.2 Status

Filter `<col>_std_status = 'resolved'` when only confirmed matches are wanted.

### 6.3 ClickHouse sources (ALIAS ID columns)

An `ALIAS` column is computed at read time, so filtering on it calls `dictGet` for every scanned row and cannot use a stored index.

Recommended pattern: **reverse the lookup**. Translate the ID set back into the raw values that map to it, using the standardization app's value→ID mapping, and filter the **raw column**: `WHERE city IN (:raw_values)`. That raw column can use the table's sort key or a `bloom_filter` / `set` skip index.

Alternative: a reverse dictionary (ID → raw values) queried inside ClickHouse.

**Decision for the DBA:** measure both on real tables.

## 7. Typeahead

Query `entity_name_index` with `norm_name LIKE :prefix || '%'`, falling back to trigram similarity. Group by `entity_id`. Return the display name in the user's language, falling back to `en-US`. Add context such as type and country so duplicates can be told apart.

## 8. Keeping it fresh

- `REFRESH MATERIALIZED VIEW CONCURRENTLY search.entity_name_index` and rebuild `entity_closure`:
  - after each reference-data update or review batch (the standardization app can emit a signal or touch a timestamp table), or
  - on a schedule.
- Merges need no change to source rows, because the index always maps names to the surviving ID and the app redirects old IDs.
- No CDC pipeline (Debezium/outbox) is needed while everything lives in the same PostgreSQL. Revisit only if an external engine (§9) is added. ([Debezium/logical decoding](https://aiven.io/developer/cdc-multiple-postgresql-tables-logical-decoding))

## 9. Engine options and pick

| Engine | Licence (open source?) | Strengths | Cost | Verdict |
|---|---|---|---|---|
| **PostgreSQL + pg_trgm + unaccent + FTS** | PostgreSQL licence | already in the stack; the name index is small | none extra | **Pick for v1** |
| Meilisearch Community Edition | MIT; Enterprise is BUSL, sharding only ([Meilisearch](https://www.meilisearch.com/blog/enterprise-license)) | typo tolerance, fast typeahead | one service | Later, if pg_trgm typeahead latency or quality is insufficient |
| OpenSearch | Apache 2.0 | strong analyzers, CJK plugins | JVM cluster | Later, only for heavy multilingual full-text needs |
| Typesense | GPL-3.0 | typo tolerance | one service | Alternative to Meilisearch |
| Elasticsearch | AGPL option since 2024 ([BigDATAwire](https://www.bigdatawire.com/this-just-in/elastic-announces-open-source-license-for-elasticsearch-and-kibana-source-code)) | strong | cluster | Only if AGPL is acceptable |
| ParadeDB pg_search | AGPL-3.0 ([PGXN](https://pgxn.org/dist/pg_search)) | BM25 in PostgreSQL | extension | Not needed for a small name index |
| ClickHouse text index | GA in 26.2+ ([ClickHouse](https://clickhouse.com/blog/full-text-search-ga-release)) | full text over ClickHouse rows | built in | For free-text search on raw ClickHouse columns, not for name→ID resolution |

**Pick:** PostgreSQL with pg_trgm. Revisit if CJK tokenization, typo tolerance or typeahead latency targets are not met. Measure first.

## 10. Out of scope

- Ranking of person or company results (relevance or business rules)
- Semantic/vector search over people
- Copying names into source rows
- Search UI and API

## 11. Questions for the DBA

1. Expected query rate and latency target for typeahead and for search?
2. Which source tables or columns must be searchable first?
3. Is the ClickHouse "reverse lookup" (§6.3) acceptable, or must ClickHouse ID columns be physically stored for search?
