# Phase 2: tiers 1–3, review queue, alias growth, benchmark

Goal (design.md §4): tiers 1–3 as measured slots, the review queue with bulk confirm, and alias growth.

Exit criteria (design.md §4):

- **X2.1** A benchmark report per entity type, computed on ground truth.
- **X2.2** The smallest k per type is chosen.

Binding decisions for this phase:

- D25–D30a, D32, D35
- #58–#72, #75–#87
- #105, #107, #120, #130

**AI tiers only suggest.** No code path in this phase may set `state = 'resolved'` except review approvals by humans, and propagation of human decisions (D26, #59). A guard test (P2-S11 T03) proves this.

## Step overview

| Step | Title | Depends on | Gate |
|---|---|---|---|
| P2-S01 | Schema: suggestions, queue, model registry, embedding tables | P1 complete | — |
| P2-S02 | Model client: OpenAI-compatible, System-One adapter, retries, queue | S01 | G-GPU |
| P2-S03 | Tier 1: lexical retrieval (all types) | S01 | — |
| P2-S04 | Tier 1: embedding index and vector retrieval (concept taxonomies) | S02, S03 | G-GPU |
| P2-S05 | Tier 1: reranking and the k cut | S04 | G-GPU |
| P2-S06 | Tier 2 decision model and tier 3 reasoning LLM with tools | S05 | G-GPU |
| P2-S07 | Review queue, bulk confirm, alias growth, new entities, relation suggestions | S06, P1-S13 | — |
| P2-S08 | Phase commands and the run orchestration (#130) | S02–S07 | — |
| P2-S09 | Benchmark harness on ground truth | S08 | G-GT |
| P2-S10 | Owner approval of the benchmark → `match_policy` (D30a) | S09 | G-GT |
| P2-S11 | Phase-2 exit | all | G-GT |

Gates:

- **G-GPU:** the owner has started the model named by the step on the GPU and filled in the `STD_*_URL` and `STD_*_MODEL` keys ([90-owner-actions.md](90-owner-actions.md) §5). Each model download is confirmed per model (#87).
- **G-GT:** ground truth has been exported to `STD_GROUND_TRUTH_DIR/labels/` and `splits/` (handoff 01).

---

## P2-S01: Schema

**Migration `stdwork/0007_ai.sql`:**

```sql
CREATE TABLE work.model (
  model_key    text PRIMARY KEY,               -- e.g. 'bge-m3', 'qwen3-reranker-4b', 'vela-2.0-9b', 'gpt-oss-120b'
  role         text NOT NULL CHECK (role IN ('embedder','reranker','decision','llm')),
  family       text NOT NULL,                  -- base family, for the "different families" rule (D26, #62): 'qwen','gemma','gpt-oss','xlm-r','bge', …
  served_name  text NOT NULL,                  -- the id returned by /v1/models
  dims         int,                            -- embedders only
  licence      text NOT NULL,
  event_id     bigint NOT NULL REFERENCES work.decision_event
);

CREATE TABLE work.suggestion (                 -- design.md §3; every AI suggestion of every tier (D35)
  suggestion_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  value_id       bigint NOT NULL REFERENCES work.observed_value,
  run_id         bigint REFERENCES work.run,
  tier           smallint NOT NULL CHECK (tier IN (1,2,3)),
  model_key      text NOT NULL REFERENCES work.model,
  prompt_sha256  text,
  entity_id      bigint,                       -- NULL = 'none'
  match_type     text CHECK (match_type IN ('exact','value_narrower','value_broader','related','none')),
  probability    double precision,
  rank           int,                          -- tier 1: position after rerank
  evidence       jsonb NOT NULL DEFAULT '{}'::jsonb,   -- tier 3: tool calls + reasons; tier 2: all option probabilities
  ref_fingerprint text NOT NULL,
  event_id       bigint NOT NULL REFERENCES work.decision_event,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX suggestion_value ON work.suggestion (value_id, tier);
CREATE TRIGGER suggestion_append_only BEFORE UPDATE OR DELETE ON work.suggestion
  FOR EACH ROW EXECUTE FUNCTION work.forbid_change();

CREATE TABLE work.candidate_set (               -- tier-1 output per value (input for tiers 2 and 3)
  value_id       bigint NOT NULL REFERENCES work.observed_value,
  ref_fingerprint text NOT NULL,
  stage          text NOT NULL CHECK (stage IN ('retrieved','reranked')),
  candidates     jsonb NOT NULL,              -- [{entity_id, name_id, lexical, vector, rerank}], ordered
  created_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (value_id, ref_fingerprint, stage)
);

CREATE TABLE work.work_queue (                  -- D28
  value_id     bigint NOT NULL REFERENCES work.observed_value,
  phase        text NOT NULL CHECK (phase IN ('tier1','rerank','tier2','tier3')),
  reason       text NOT NULL CHECK (reason IN ('waiting_phase','gpu_unavailable')),
  attempts     int NOT NULL DEFAULT 0,
  next_try_at  timestamptz NOT NULL DEFAULT now(),
  enqueued_event bigint REFERENCES work.decision_event,
  PRIMARY KEY (value_id, phase)
);

ALTER TABLE work.match_policy_version
  ADD COLUMN tier3_band_low  double precision,     -- tier 3 runs when the calibrated tier-2 top probability is in [low, high)
  ADD COLUMN tier3_band_high double precision,
  ADD COLUMN embedder_model  text,
  ADD COLUMN reranker_model  text,
  ADD COLUMN calibration     jsonb,                -- fitted calibration per tier (isotonic thresholds), from the approved benchmark
  ADD COLUMN trgm_threshold  double precision;     -- pg_trgm.similarity_threshold for tier 1; NULL = pg_trgm default 0.3
```

**Migration `stdref/0005_embedding.sql`** creates no table. Embedding tables are created per model by P2-S04, because their dimension differs per model:

```sql
CREATE TABLE ref.entity_embedding_<model_key_sanitized> (
  name_id     bigint PRIMARY KEY REFERENCES ref.entity_name,
  entity_type text NOT NULL,
  embedding   halfvec(<dims>) NOT NULL
);
-- one HNSW index per vector entity type (D32: a search never mixes types)
CREATE INDEX ON ref.entity_embedding_<k> USING hnsw (embedding halfvec_cosine_ops) WHERE entity_type = '<type>';
```

pgvector limits halfvec HNSW indexes to 4,000 dimensions (research 2026-10-20). A model with more dimensions is refused with that message.

Registering a model is owner-only: `std model register --key K --role R --family F --served-name S [--dims N] --licence L`. It records the action `model.register`, which this migration adds to `work.action_type`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | `UPDATE` and `DELETE` on `work.suggestion` fail. |
| T02 | — | Registering two models with the same `model_key` fails. Registering an embedder with `dims=5000` fails with the 4,000-dimension message. |
| T03 | — | `work.action_type` contains `model.register`, `index.build`, `phase.start`, `phase.end`, `benchmark.run` and `benchmark.final`. |

---

## P2-S02: Model client, System-One adapter, retries, queue (D28, models.md §7, #66, #107)

**Files `models/client.py`, `models/systemone.py`, `models/gpuqueue.py`.** HTTP goes through httpx with the timeouts from `.env` (connect 5 s, read 120 s) and the header `Authorization: Bearer <STD_GPU_API_KEY>`.

| Call | Request | Response used |
|---|---|---|
| health | `GET <url>/health` (llama.cpp), else `GET <url>/models` | 200 = up |
| models | `GET <url>/models` | `data[].id` must contain `STD_*_MODEL`; otherwise error "endpoint serves <ids>, expected <model>" |
| embeddings | `POST <url>/embeddings {"model","input":[…],"encoding_format":"float"}` | `data[].embedding`, in input order (sorted by `index`) |
| rerank | `POST <url>/rerank {"model","query","documents":[…],"top_n":len}` | `results[].index` and `results[].relevance_score` (vLLM/Cohere shape). For llama.cpp the response shape is UNVERIFIED (research); T04 checks it, and a different shape means stop and ask. |
| chat | `POST <url>/chat/completions {"model","messages","temperature":0,"seed":<fixed 0>,"response_format":{…},"tools":[…]}` | `choices[0].message` (content JSON or `tool_calls`) |
| systemone | `POST <url>/systemone {"model","state","questions":[{"id","type":"choice","criteria":{option: description}}]}` | `answers[id].probabilities` (format documented for llama.cpp and vLLM `/v1/systemone`; research 2026-10-20) |

- **Structured output.** vLLM uses `{"type":"json_schema","json_schema":{"name":…,"schema":…}}`. llama.cpp's documented form is `{"type":"json_schema","schema":…}`. The client picks the form by the endpoint's reported engine. The engine is detected once per endpoint from `/v1/models` (llama.cpp entries have `architecture`; T03 asserts which fields identify each engine and stops if neither matches).
- **Retries** (tenacity): exponential backoff with jitter, starting at 1 s and capped at 60 s, up to `STD_GPU_MAX_RETRIES`, on connect errors, read timeouts, HTTP 429 and 5xx. Every retry records a `gpu.retry` event (one per value batch, not per HTTP call).
- **Queue.** When retries run out, the values of the batch go to `work_queue` with reason `gpu_unavailable`, a `gpu.queue` event is recorded, and **the run continues** with the next batch (D28). The next `--phase` command processes queued values first (`next_try_at <= now()`).
- **Concurrency.** At most `STD_GPU_MAX_CONCURRENCY` requests are in flight per endpoint, using a semaphore with a thread pool. httpx is used synchronously, with no async.
- **Determinism.** `temperature: 0` and `seed: 0` are always sent to chat. The prompt templates live in `src/standard/match/prompts/*.txt`, and their SHA-256 is stored with every suggestion.

### Contract tests (GPU tests fail when the endpoint is down, 03 §5)

| ID | M | Given / When / Then |
|---|---|---|
| T01 | gpu | Embeddings for 3 inputs: 3 vectors of length `dims`, L2 norm ≈ 1 ± 1e-3 when the server normalizes (llama.cpp documents this; for vLLM the test records the norm instead of asserting it). |
| T02 | gpu | Rerank: one query and 5 documents, one of which is the query text itself → that document has the highest score. |
| T03 | gpu | `/v1/models` returns the configured model, and the engine detection gives `llamacpp` or `vllm`; anything else fails with the stop message. |
| T04 | gpu | The llama.cpp rerank response shape is recorded. If it isn't `results[].index` + `relevance_score`, the test fails with "rerank shape differs: ask owner". |
| T05 | gpu | Chat with a JSON schema returns content that validates against the schema. |
| T06 | gpu | System-One: a state "The capital of France is Paris." with one choice question {yes, no} returns probabilities that sum to 1 ± 1e-3. If the endpoint returns 501 (not a decision model), the test fails with that message. |
| T07 | — | Retry and queue with a **real** unreachable endpoint: `STD_LLM_URL=http://127.0.0.1:9` (closed port, connection refused) and `MAX_RETRIES=2` → 2 `gpu.retry` events, the values land in `work_queue` with `gpu_unavailable`, and the command exits 0 with "N values queued". No mock is used: the port is really closed. |
| T08 | — | A real slow endpoint: a tiny stdlib `http.server` started by the test in a subprocess, which sleeps longer than the read timeout. It is a real HTTP server, not a mock library, and answers only `/health`; the guard allows `tests/support/slow_server.py` by name. The read timeout triggers retries, then the queue. |
| T09 | M | Backoff schedule: the delays computed by the retry policy for attempts 1…5 are within [base·2^(n-1)·0.5, base·2^(n-1)·1.5] and capped at 60 s. This is a pure function: `gpuqueue.backoff(n, rng)`. |

---

## P2-S03: Tier 1 lexical retrieval (S1, D32, #88)

**File `match/tier1.py`** (lexical part).

**Query key.** `norm_value(v)`. For organizations, also `org_key(v)`: legal-form suffixes and prefixes from `ref.legal_form` (P0-S09) are removed, for the context country if one is known, else for all countries. The local and transliterated abbreviations and names are matched as whole tokens at the end or start of the name. Then whitespace is normalized again. Both keys are searched, and the result is the union.

**Lexical search** for each key:

```sql
SET LOCAL pg_trgm.similarity_threshold = <t>;  -- policy.trgm_threshold; when NULL the statement is skipped (pg_trgm default 0.3)
SELECT n.entity_id, n.name_id, similarity(n.norm_name, :q) AS s
FROM ref.entity_name n
WHERE n.entity_type = :type AND n.valid_to IS NULL AND n.norm_name % :q
  AND (n.scope_binding_id IS NULL OR n.scope_binding_id = :binding)
  <blocking filters>
ORDER BY s DESC LIMIT 50;
```

- Untrusted names are included: tier 1 is candidate search (#115).
- **Blocking filters** (search-architecture.md §0): for organizations and locations with a known context `country`, `AND EXISTS (SELECT 1 FROM ref.entity_attribute a WHERE a.entity_id = n.entity_id AND a.key = 'country' AND a.value = :country)`. Without context there is no filter.
- Results are grouped per entity, keeping the best name and score. Survivors are resolved with `public_api.resolve`. Rejected candidates (#13) are removed.
- The output is saved to `work.candidate_set(stage='retrieved')`, up to 50 entities, ordered by score.
- **Transliteration.** anyascii exists only in Python, so migration `stdref/0006_translit.sql` adds the stored column `ref.entity_name.translit_name text` with a partial GIN trigram index (`WHERE valid_to IS NULL`). Seeding and every new-name handler fill it with `translit_key(name)`; a backfill runs in the migration step through `std refdata seed --backfill-translit`. If `translit_key(v) != norm_value(v)`, the search also runs `translit_name % translit_key(v)`, and the results are unioned with the main search.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | For 500 trusted names sampled from `stdref` (vector and non-vector types), each with one random character edit: the original entity is among the 50 retrieved in ≥ the share the evidence records. This is a measurement for the benchmark, and the test's pass condition is ≥ 0.9, a sanity floor only. Below it means stop and investigate; the threshold is not tuned. |
| T02 | — | Organization "Microsoft Corp." with context US → the candidates include the LEI `INR2EJN1ERAN0W5ZP974` entity (the legal-form key strips "Corp."/"Corporation" via ELF). |
| T03 | — | A location with context `country=FR`: every candidate's country attribute is FR (blocking works). |
| T04 | — | Cyrillic "Москва" (location) → the candidates include the GeoNames Moscow feature, via the alternate names or the transliteration key. |
| T05 | M | `org_key` on generated names with ELF abbreviations of the given country strips exactly whole tokens: "Siemens AG" → "siemens", but "AGFA" stays "agfa". |
| T06 | — | Scoped names of other bindings never appear. Rejected candidates for this value never appear. |

---

## P2-S04: Embedding index and vector retrieval (D32, #89)

**Commands:**

- `std embed build --model-key K` (G-GPU: embedder K running) embeds every current name of entity types with `uses_vectors = true`. It runs in batches of 256, through the queue rules of P2-S02, inserts with COPY, then creates the HNSW indexes per type. It records `index.build` with counts, duration and table size.
  - Resume: names already present are skipped.
  - New names (from aliases or releases) are embedded by `std embed build --incremental`.
- Vector retrieval in `tier1.py`: embed the value. Then, per value, run in its own transaction:

  ```sql
  SET LOCAL hnsw.ef_search = 100;
  SELECT name_id, … ORDER BY embedding <=> :q LIMIT 50;
  ```

  restricted to `entity_type = :type`, which hits the partial index. Merge with the lexical candidates per entity: the union, keeping both scores.
- Organization, location, country and language types never call the embedder (D32). A guard test asserts that 0 embed requests happen for them, counted from the request log.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | gpu | After `build`, the embedding table has exactly one row per current name of the vector types. `pg_total_relation_size` is recorded (X0.3 follow-up). |
| T02 | gpu | The value "Coder" for a job_title/occupation binding retrieves the ESCO "software developer" entity in the top 50, or the evidence records that it did not. This is a measurement; the pass condition is that the candidate list is non-empty and every candidate is of type occupation. |
| T03 | gpu | A partial-index plan: `EXPLAIN` of the vector query shows an `Index Scan using … hnsw`. |
| T04 | — | 0 embedder calls for organization and location bindings. |
| T05 | gpu | Incremental: add 3 aliases, then `--incremental` embeds exactly 3 names. |

---

## P2-S05: Reranking and the k cut (D25, #61)

- `std run --phase rerank` (G-GPU: the reranker) reranks each value's retrieved candidates. The query is the value plus its context as text (`"<value> | country: FR"`). Each document is the candidate's best name, its entity type, and up to 3 parent names, as a fixed template in `match/prompts/rerank_doc_v1.txt`.
- The output is `candidate_set(stage='reranked')`, ordered by rerank score. Every candidate is kept, because tiers 2 and 3 take the top k from it.
- `k` comes from the policy for the type. Until the owner approves a benchmark (D30a), `k` is NULL, and the phase commands for tiers 2 and 3 refuse to run for that type: "k not set: approve a benchmark first (P2-S10)". The tier-1 phases still run, and their results go to review.
- Tier-1 suggestions: the reranked top candidates are stored as `work.suggestion(tier=1, rank, probability = rerank score)` for the review UI, with one `suggestion.record` event per value.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | gpu | For 200 values built from trusted names (the oracle knows the entity), the rank of the true entity after reranking is recorded. The pass condition is that the stored order equals sorting by `relevance_score`, and that every value has a suggestion row per candidate. |
| T02 | — | Tier 2 or 3 with `k` NULL → refused with the message. |
| T03 | — | Rerank documents are built from the template; a change of template changes `prompt_sha256` in the suggestions. |

---

## P2-S06: Tier 2 and tier 3 (D25, D26, D27, #59, #60, #62, #63)

### Tier 2 (`match/tier2.py`, `std run --phase tier2`, G-GPU: the decision model)

- **State:** `"Column: <table>.<column> (entity type: <type>)\nValue: <value>\nContext: <k: v; …>"`.
- **Questions:** one `choice` question per candidate in the top k, `id = c<rank>`. The criteria are the 5 D27 options with descriptions taken verbatim from [ground-truth-guide.md](../ground-truth-guide.md) §6.1, from the value's point of view, plus the candidate's name, type and parents in the question text. If k > 64 (the vLLM limit), questions are split into requests of at most 64.
- **Output:** a `work.suggestion(tier=2)` row per candidate, with all option probabilities in `evidence`. The tier-2 answer for the value is the candidate with the highest `p(exact)`; the "top probability" for the band is the calibrated `p(exact)` of that candidate. If every candidate's highest option is `none`, the answer is `none`.
- **Calibration.** It is applied from `policy.calibration` (fitted in the benchmark). Before an approved calibration exists, the raw probabilities are stored and the band check is skipped (tier 3 runs on all values when enabled).

### Tier 3 (`match/tier3.py`, `std run --phase tier3`, G-GPU: the reasoning LLM)

- **Family rule** (D26, #62): the tier-3 model's `family` must differ from the tier-2 model's `family`. Otherwise the command refuses: "tier 3 must use a different model family than tier 2 (D26)".
- **Which values:** when tier 2 is enabled for the type, values whose calibrated top probability is in `[tier3_band_low, tier3_band_high)`. When tier 2 is disabled, every value tier 1 processed. **Tier 3 never sees tier 2's answer** (D26). The prompt contains only the value, the context and the tier-1 top k.
- **Tools** (OpenAI tool calling; S2 of search-architecture.md), all served by our own code over `stdref`, read-only, with **no network** (#60):
  - `search_reference(text, entity_type, limit≤20)`: the lexical search plus, for vector types, the vector search from P2-S03/S04
  - `get_entity(entity_id)`: names (trusted flag included), type, attributes, external IDs
  - `get_parents(entity_id)` and `get_children(entity_id, limit≤50)`
- **Final answer:** a JSON schema `{entity_id: integer|null, match_type: enum D27, evidence: [{entity_id, quote}], reason: string}`. `entity_id` must be one returned by a tool or one in the top k. Otherwise the answer is stored with `evidence.invalid_entity = true` and treated as `none`.
- **Cap:** `STD_TIER3_MAX_TOOL_CALLS` (default 10, a starting value measured in P2-S09). When reached, the model gets one final call with `tool_choice: "none"`.
- **Output:** one `work.suggestion(tier=3)` per value, with the full tool-call transcript (calls and results as IDs) in `evidence`.

After tier 2 and tier 3, **every value stays `needs_review`** (or `ambiguous`/`unresolved`). Only the suggestions change (#59).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M (gpu) | Tier 2 on 50 values: every value has k suggestion rows with 5 option probabilities each, summing to 1 ± 1e-3. The value's mapping state is unchanged. |
| T02 | M (gpu) | Tier 3 on 20 values: every suggestion has a transcript. Every tool call in it was executed by our code: the test cross-checks each call against `std`'s tool log, which lists the calls. Every `entity_id` in the answer exists in `stdref`. |
| T03 | — | The family rule: tier 2 and tier 3 models registered with the same family → refused. |
| T04 | gpu | The tier-3 prompt never contains tier 2's answer: the test captures the prompts from `std`'s request log (it records prompt texts in a debug mode enabled by `STD_LOG_PROMPTS=1`) and asserts that no tier-2 probability or answer string appears. |
| T05 | — | Tools: a `search_reference` with `entity_type='organization'` calls no embedder (request log). `get_children` caps at 50. A tool call with an unknown tool name is answered with an error message, not an exception. |
| T06 | — | No network from tools: the tool functions are run in a subprocess inside a container with `--network none` against a local `refdb` socket and give the same results. |

---

## P2-S07: Review queue, bulk confirm, alias growth, new entities, relation suggestions (D29, #8, #15, #70, #114, #120, #129)

**File `review/queue.py`** (core). `std review push --type T` / `std review pull --type T`.

### Push

Values in `needs_review`, `ambiguous` or `unresolved` with no open review item are pushed to `std_review_<type>` (P1-S13 schema):

- `candidates` = the tier-1 top k (or the tier-0 candidates for ambiguous values)
- `ai_opinions` = the tier-2 and tier-3 suggestions, as text
- Argilla suggestions pre-fill `choice` and `match_type` with the tier-3 answer if present, else tier 2, else tier 1 rank 1, attributed to the model key.
- **Ordering:** metadata `priority`. Priority 1 when the tier-2 and tier-3 answers agree on entity and match type, with the agreeing probability descending, so bulk confirm is fast (matching-architecture.md §4, risk 6). Priority 2 for one AI opinion only, priority 3 for none.
- Job-title datasets (#114) carry three extra questions: `occupation` (LabelQuestion over the occupation candidates `o1…o20`, from the tier-1 search of the value as an occupation), `seniority` and `job_function` (LabelQuestions over the approved vocabulary, P0-S12, plus `none`).
- Table `work.review_item(value_id, dataset, record_id, pushed_event, status open|done, response_event)` is added by migration `stdwork/0008_review.sql`.

### Pull: per submitted response, one event per item

Every response comes with the reviewer as actor, actor type `human`, and the Argilla timestamps. Each response becomes exactly one event, even when bulk-submitted (D29).

| Response | Effect |
|---|---|
| `choice = c<n>` or `other_entity` (with an ID that exists, resolved by `public_api.resolve`) + `match_type` | `review.approve`. The mapping becomes `resolved`, method `review`, with the entity and the match type. If the match type is `exact`: `alias.add` of the value's `norm_value` as a trusted alias of the entity with `scope_binding_id` = the binding, or global when `alias_scope = global` **and** the name is unique among the current trusted names of the type. If it isn't unique, the alias is stored as scoped and the item's result says "global blocked: name not unique" (#120). |
| `none` | `review.approve` with `match_type='none'`. The mapping becomes `needs_review`, reason `no_entity`, and the value is not pushed again until the reference data changes. |
| `invalid` | Mapping state `invalid` (#121; a human decided). |
| `ambiguous` | Mapping state `ambiguous`, with the candidates the reviewer selected stored. |
| A candidate the reviewer explicitly marks wrong (the TextQuestion `note` with prefix `reject:c<n>` is parsed; the format is documented in the dataset guidelines text) | `candidate.reject` → `work.candidate_rejection` with the scope binding and the context hash (#13). |
| `new_entity` | `entity.propose` and then `entity.approve` by the same reviewer (single approver, #15). The new entity is `active`, with the value's display name as a trusted `common` name with lang NULL. The mapping becomes `resolved`. For job titles (#114): the type is `job_title`, with relations `title_occupation` (to the chosen occupation, match type `value_narrower` unless the reviewer chose `exact`), `title_seniority` and `title_function` when chosen. |

All `stdref` changes go through the outbox (`events.apply_pending`).

Relation suggestions (#129 CIP → ISCED-F parents, D7 skill ↔ technology) and merge suggestions (#112) get their own datasets: `std_relation_suggest` (accept/reject) and `std_merge_suggest` (accept/reject). Accepting a relation suggestion adds the `entity_relation` (`relation.add`). Accepting a merge suggestion is handled in P3-S05; until Phase 3 exists, the accept is stored as the review decision and the merge is executed when P3-S05 lands.

**Bulk confirm** is the Argilla bulk view (P1-S13 T05). Each record still produces its own response, so it produces its own event.

### Contract tests

| ID | review | Given / When / Then |
|---|---|---|
| T01 | review | Push 30 needs-review values. Submit responses through the Argilla REST API as the test reviewer: 10 exact with binding scope, 5 exact with global scope (3 of them unique, 2 not), 5 none, 5 invalid, 5 new_entity (job titles with occupation, seniority and function), and accept 2 relation suggestions (1 `skill_technology`, 1 CIP → ISCED-F `parent`). Pull. The states, entities, aliases and relations equal the expected outcome per response. The 2 non-unique globals are stored as scoped with the message. The 2 relations exist in `ref.entity_relation`. There are exactly 32 review events, plus the alias, entity and relation events. |
| T02 | review | Alias growth: after T01, `std run --phase tier0` on the same binding resolves values equal to the 10 approved aliases by tier 0. That means 0 values go to tier 1 for them (`matcher_calls`). |
| T03 | review | Bulk: 25 records submitted in one bulk action (Playwright, P1-S13 T05 method) → 25 `review.approve` events with the reviewer's name. |
| T04 | — | Priority: values whose tier-2 and tier-3 answers agree get priority 1, ordered by probability descending. |
| T05 | review | Candidate rejection through the note syntax creates the rejection row, and that candidate no longer appears in the next tier-1 output for that value. |
| T06 | review | `review.approve` for an entity that was merged in the meantime is stored against the survivor. |

---

## P2-S08: Phase commands and orchestration (#130)

`std run --binding ID --phase P`, where P is `tier0`, `tier1`, `rerank`, `tier2` or `tier3`. `--db NAME` runs every confirmed binding of that database.

| Phase | Needs endpoint | Processes |
|---|---|---|
| tier0 | none | streaming + tier 0 (P1-S06) |
| tier1 | the embedder, only for vector types | values that are `unresolved`/`needs_review`/`ambiguous` and have no `candidate_set(retrieved)` for the current fingerprint |
| rerank | the reranker | values with `retrieved` and no `reranked` |
| tier2 | the decision model (policy `tier2_model` must equal `STD_DECISION_MODEL`) | values with `reranked` and no tier-2 suggestion for the current fingerprint |
| tier3 | the LLM (policy `tier3_model`) | the band (P2-S06) |

- Each phase records `phase.start` and `phase.end` events with counts.
- When a phase's endpoint isn't up at the start, the phase exits with code 5 and the message: "start <model> on the GPU (90-owner-actions.md §5), then re-run".
- Values that can't be processed are queued (P2-S02).
- When the policy doesn't enable a tier for the type, that phase skips the type and says so in its summary.
- After the last enabled tier, the values are ready for `std review push`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | gpu | The full sequence tier0 → tier1 → rerank → tier2 → tier3 on a 300-value fixture, with the endpoints the owner started for the test session. Every value ends with suggestions from every enabled tier, the mapping states are unchanged by the AI phases, and the phase events are paired. |
| T02 | — | A phase whose endpoint is down exits 5 with the message, without changing any state. |
| T03 | — | Re-running a completed phase makes 0 model calls (request log). |

---

## P2-S09: Benchmark harness (D30, #75–#87; ground-truth-guide.md §8)

**Files `bench/harness.py`, `bench/metrics.py`, `bench/report.py`.**

`std bench run --config FILE [--final]`. The config is YAML:

- `name`
- `entity_types`
- `split: calibration|test`
- `tier1: {embedders: […], rerankers: […], pool: 50}`
- `tier2: {models: […]}`
- `tier3: {models: […], max_tool_calls}`
- `k_values: [1, 5, 10, 20, 50]`

Every model listed must be registered (P2-S01). Before each model phase, the harness checks that the model is running and otherwise prints the owner's start instruction and exits 5, as in P2-S08. A long benchmark is therefore a sequence of `bench run` invocations, which the harness resumes from its output folder.

1. **Input.**
   - Labels: `STD_GROUND_TRUTH_DIR/labels/*.parquet` (ground-truth-guide §5).
   - Splits: `splits/` (§4.3).
   - The authority versions in `run.json` must equal the active releases. Otherwise stop: "ground truth was labelled against <version>; active is <version>".
   - The 20% blind items' agent suggestions are never used (§8.3).
2. **Mapping labels to entities.** The label's `(authority, authority_id)` resolves to a concept, then to its current exact `entity_external_map` entity.
   - A value is **correct** if the predicted entity equals the entity of any of its label rows **and** the predicted match type equals that row's match type.
   - `ambiguous` labels count as correct only when the system says `ambiguous`, with a candidate set that includes every labelled candidate.
   - `invalid` labels count as correct only for `invalid`.
3. **Runs.** Every system is run on the same items with the same candidate lists (§8.3):
   - tier 0
   - tier 1 per embedder × reranker
   - tier 2 per model on the best tier-1 configuration's lists
   - tier 3 per model on the same lists

   Each Choice model runs twice with shuffled option order (models.md §8 rule 3). Tier 2 and tier 3 also run on all items, not only the band, so the band can be fitted.
4. **Metrics** (§8.2, per entity type, language group (lingua on the value) and database):
   - tier-0 precision and coverage
   - recall@k for k in `k_values`, and the smallest k with recall ≥ 0.99 (X2.2). If none reaches it, the k with the highest recall is reported as "cap", with its recall (matching-architecture.md §4 risk 3).
   - entity accuracy and the match-type confusion matrix per judge
   - calibration: isotonic regression (scikit-learn) of `p(correct)` fitted on the calibration split; ECE with 10 equal-width bins; reliability-plot data
   - per threshold: the error rate, with the Clopper-Pearson upper bound (P1-S14 functions)
   - the error correlation per model pair: P(both wrong) / (P(A wrong) × P(B wrong)), and Cohen's κ on correctness
   - flips: the share of items whose answer changes under shuffling
   - speed: values/s per tier, model load time (the owner records it in the config, since the app doesn't load models), peak GPU memory (from the owner's `nvidia-smi` snapshot file, if provided in the config; otherwise "not measured"), and the client's RAM and wall clock
5. **Recommendation per type:** the smallest k; tier 2 on or off (on only if it raises accuracy on calibration items at equal review load, or narrows the tier-3 band); the tier-2 and tier-3 models (the best accuracy, with different families); the band `[low, high)` (the calibrated range where the tier-2 error is above the type's error target); and the calibration parameters.
6. **Output** (§8.4): `STD_GROUND_TRUTH_DIR/benchmark/<YYYYMMDD-HHMM>-<name>/`, containing:
   - `run.json`: models and their served names, prompt hashes and texts, reference-data versions, serving engines (from `/v1/models`), seeds, and the app's git commit
   - `predictions.parquet`
   - `metrics.json`
   - `report.md`
   - `recommendation.json`

   Record the event `benchmark.run`.
7. **`--final`** uses the test split, once per configuration hash. A second `--final` with the same hash is refused (§8.3, "used once"). Record the event `benchmark.final`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | Metrics on synthetic predictions with known answers: recall@k, smallest k, ECE, the κ and error-correlation formulas, and flips all equal hand-computed values. The test builds 3 tiny prediction tables in code with expected numbers written as literals, derived by hand in comments. |
| T02 | — | A label version mismatch → stop with the message. |
| T03 | — | Blind items: the harness never reads `suggested_answer` of rows with `blind = true` (the test plants a sentinel in those fields and asserts that it is absent from all outputs and logs). |
| T04 | — | A second `--final` with the same config hash → refused. |
| T05 | gpu | G-GT. A tier-0 + tier-1 baseline on the real calibration split produces all files. Every number in `metrics.json` for tier 0 is recomputed by the test from `predictions.parquet` and is equal. |
| T06 | — | `run.json` contains the git commit, which equals `git rev-parse HEAD`, and the prompt texts whose SHA-256 equal the recorded hashes. |

---

## P2-S10: Owner approval → policy (D30a, #86)

`std policy approve --report DIR --type T` (owner-only):

- shows the recommendation and the metrics summary for T
- requires typing `approve policy T <report sha8>`
- writes a new `match_policy_version` with:
  - `k`, `enabled_tiers`, `tier2_model`, `tier3_model`, `embedder_model`, `reranker_model`
  - `tier3_band_low` and `tier3_band_high`
  - `calibration`
  - `error_target` and `audit_rate` unchanged unless the owner passes `--error-target X` (D5, #68: adjustable per type, by the owner only)
- records the events `benchmark.approve` (with the report's SHA-256 of `metrics.json` and `recommendation.json`) and `policy.change`

No code path other than this command writes a `match_policy_version` with changed models, k or band. The audit pause and resume (P1-S14) change only `tier0_paused`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Without a TTY → exit 3. With a pseudo-TTY and a wrong confirmation text → no change. With the right text → a new version equal to `recommendation.json`, and both events exist. |
| T02 | — | A report whose files changed after the run (SHA-256 mismatch with `run.json`) → refused. |
| T03 | — | A grep guard over `src/` finds `INSERT INTO work.match_policy_version` only in `match/policy.py` and `audit/pause.py`. |

---

## P2-S11: Phase-2 exit (X2.1, X2.2)

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | G-GT. For every entity type with ground truth, `report.md` and `metrics.json` exist from a `--final` run, and each type has a chosen k (or a reported cap). X2.1, X2.2. |
| T02 | — | The owner approved the policy for at least one type: the `benchmark.approve` event exists. The other types are listed as "awaiting owner approval". This is not a failure, because approval is the owner's decision. |
| T03 | — | The AI-only-suggests guard: (a) a grep over `src/` shows that the only code that writes `value_mapping` with `state='resolved'` is in `match/tier0.py`, `review/queue.py` and `writeback/propagate.py`/`entities/*` (Phase 3). (b) A database test: after the full AI phase sequence on a fixture, the number of `resolved` mappings whose `method` is not `tier0.*`, `review` or `propagation` is 0. |
| T04 | — | A full `verify.sh`, including GPU tests, passes with 0 skips. |
