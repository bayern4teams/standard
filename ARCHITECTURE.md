# ARCHITECTURE.md

Audience: DevOps, CTO, data scientists, DBAs and integration teams (AGENTS.md J1). This file
states what the platform **is** today. Decision numbers are rows of
[docs/decision-log.md](docs/decision-log.md); the deep designs stay in
[docs/design.md](docs/design.md) and the `docs/implementation/` docs, which this file does not
replace. Status of the build: [docs/implementation/cloud/STATUS_REPORT.md](docs/implementation/cloud/STATUS_REPORT.md).
Written 2026-12-06; current through decisions #291–#295.

## 1. What the platform does

The platform maps free-text values from any number of PostgreSQL and ClickHouse databases to
platform-owned canonical entity IDs in authoritative reference data. Only deterministic rules
approve automatically; every AI tier only suggests, and people review the rest (D1, D5). The
result is written back to the source databases and can be undone from `stdwork.write_history`.

## 2. Components

| Component | What it is | Notes |
|---|---|---|
| `std` CLI | one argparse program, all commands | the only entry point; one-line summary per run, fix-yourself error messages |
| PostgreSQL 17 + pgvector (docker/refdb) | two databases on one server: `stdref` (authorities, entities, names, relations, redirects) and `stdwork` (bindings, values, mappings, decisions, history, queue) | D20; numbered SQL migrations, sha-pinned |
| Release folder | plain folder `$STD_DATA_DIR/releases/<source>/<version>/` with checksums | no object storage (MinIO dropped); no Spark, no Redis, no separate search engine (D32) |
| GPU host (owner-managed) | OpenAI-compatible endpoints: embedder, reranker, decision model, reasoning LLM | the owner starts them; the app only calls them (#107). Since #294 the app uses them straight from `.env` — see §5 |
| Argilla (docker/argilla) | human review queue and ground truth | pinned image, credentials in `.env` |
| libpostal (docker/libpostal) | address parsing for recovery suggestions | pinned local-only image; ID `46bd74b69bcd` since #295 (config digest `673d476e6c91` unchanged, LIBPOSTAL-2) |
| GitHub CI + local guards | commit-subject, contract-untouched, evidence and other guards | GitHub is the only CI push target by owner decision #289; `scripts/guards/`, lock-pinned contract |

## 3. Reference data and vocabulary

- **13 entity types** in `ref.entity_type`: skill, occupation, job_title, field_of_study,
  industry, technology, organization, location, country, language, seniority, job_function and —
  since stdref migration `0011` — **employment_type** (decision #291, Q3: employment type became
  the third vocabulary axis).
- **The owner-approved vocabulary has three kinds, 36 items** (decision #291, gate G-VOCAB):
  13 `seniority` items (all `authority=none`, the honesty rule), 18 `job_function` items
  (ISCO-08 group codes only, no per-function ESCO URIs) and 5 `employment_type` items
  (full-time, part-time, contract, temporary, seasonal). It lands as
  `docs/vocab/seniority-function.yaml`; `std vocab approve` (sha-256 pinned) stays owner-run and
  `std vocab load` validates. Non-English aliases were pre-filled from the local ESCO 1.2.1
  files, no ESCO API key (Q2/Q6).
- Employment type also got its own match-policy seed row (stdwork migration `0020`, same defaults
  as every other type), because migration `0004` is sha-pinned and may not be edited.
- Wikidata is parked by owner decision #292: no Wikidata fetches run; the WDQS-v2 migration is a
  backlog item. NACE Rev.2/2.1 land as official SKOS-RDF releases with an lxml loader (#287).

## 4. Data flow

Discovery and profiling (mode R, read-only) → column-type suggestion + human confirmation →
distinct-value streaming and multi-value splitting → tier 0 rules (the only auto-approval) →
tiers 1–3 suggestions (retrieval, decision model, reasoning with tools) → review queue (Argilla,
bulk confirm, alias growth) → mappings → write-back (mode D scripts / mode W own tables /
ClickHouse map tables) → undo, correction and propagation from append-only
`stdwork.decision_event` history. A value or cell that a source database cannot store fails only
itself: `work.raw_cell.split_status` gains `'failed'` beside `'ok'`/`'unclear'` and
`work.raw_variant.save_status` marks `ok`/`failed` (stdwork migration `0019`, decisions #284 and
#288) — the rest of the column still loads.

## 5. AI models: registry kept, enforcement inert

The model-registry tables and the `std model register` command still exist, and every model call
still goes through `models/client.py` with the GPU queue (retries → `work_queue`). But per owner
decision **#294** (2026-12-03) **all three registry enforcement points are commented out in
place** — the tier-3 served-name lookup, the match-policy `model_key` registration check and the
typed confirmation inside `std model register` — each with a one-line note naming the decision.
Until the owner lifts #294, **models run straight from `.env`** (URL + model name keys); the
registry is inert storage, not a gate. Do not delete the commented blocks.

## 6. Merges, redirects and point-in-time

- Canonical IDs are bigint and never reused; a merge leaves a redirect, and the public_api views
  always resolve to the survivor (D33, D20b).
- **One merge path.** `std entity merge --from A --into B` is the owner-only CLI path;
  `std entity merge --accepted` performs every accepted `std_merge_suggest` review item through
  the same code (decision #286: no second implementation). **The survivor is the suggestion's
  target** — the reviewer's `into` — so the reviewer chose the direction when accepting.
- **Nothing merges automatically.** A GLEIF `MERGED` record with a successor creates a merge
  *suggestion* for review, never a merge (decision #286, stdwork migration `0021` adds the
  `gleif_merged_successor` reason).
- `std entity at --date` answers as-of queries and **rejects a naive date**: an explicit UTC
  offset or `Z` is required, with a one-line error (decision #285 item 10).

## 7. Access, safety and audit

- `stdref` is exposed to other projects only through the read-only role `stdref_reader` and the
  versioned `public_api` views (D20b); internal tables may change.
- `decision_event` is append-only (no UPDATE/DELETE grants for the app role); record-like tables
  carry TRUNCATE-blocking triggers; every unbounded lock wait goes through one shared 60-second
  helper that names the lock holder (decision #285 items 8–9).
- Secrets are pydantic `SecretStr`, never logged or written to evidence; a guard greps the whole
  test-run log for them. The app refuses to start on a world-readable `.env`.
- Determinism guards: identifiers become SQL in exactly one module (`db/ident.py`); evidence
  files carry counts and hashes, never data values; repo commits carry no credentials (the repo
  is public — network facts of the owner's infrastructure stay out of it).

## 8. Build state (one line, details in STATUS_REPORT.md)

Phases 0–3 are built end to end on branch `impl/phases-0-3` and green except owner gates; the
2026-12-05/06 batch (#291–#295) added the third vocabulary axis, the GLEIF merge-suggestion
path, the accepted-merge executor, the naive-date rejection, the per-value failure markers and
the libpostal image-ID supersession. `main` is empty of this work until the owner merges.
