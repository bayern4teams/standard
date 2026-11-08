# Phase 1 open questions

Checked against the decision log, design.md, 02, 03 and the Phase 0 code on 2026-11-08. Only questions that no source settles are listed. BLOCK means the implementer cannot choose alone. TEST means the test writer cannot write the test without an answer. Line refs are to `docs/implementation/20-phase-1.md`.

## Open questions

| ID | Step | Location | Question | Options | Recommendation | Type |
|---|---|---|---|---|---|---|
| P1-Q1 | S02 | Split, `json_array` (T03) | The plan splits a list of "strings or numbers". What is the text of a number, and what happens with `null`, `true`/`false` and floats inside the array? | (a) integers and floats as `str(json value)`; `null` and bool make the cell `unclear`. (b) Only strings and integers split; any float, `null` or bool makes the cell `unclear`. (c) `null` parts are dropped like empty parts, the rest as (a). | (b). D9 splits only clearly-list formats and flags the rest. A float such as `1.0` has no safe text form, and a wrong split is worse than a flagged cell. | TEST |
| P1-Q2 | S02, S08 | Stream query for ClickHouse (S02) vs map key `'' for NULL` (S08) | S02 keeps NULL context as JSON null, so NULL and `''` are two decision units. The ClickHouse map table and ALIAS use `''` for NULL, so both units get the same map key. If they resolve differently, the dictionary has a duplicate key. How is this avoided? | (a) The ClickHouse stream query wraps each context expression in `ifNull(toString(x), '')`, so NULL and `''` are one unit there. (b) Keep two units and fail the apply with a message when two units share a map key. (c) Keep two units and let the later unit win. | (a). S08 already defines `''` as the ClickHouse form of NULL, and the lookup cannot tell them apart. PostgreSQL stays as planned: `jsonb` keeps JSON null distinct (checked: the S09 `jsonb_build_object` gives JSON null for SQL NULL, so S02 and S09 agree). | BLOCK |
| P1-Q3 | S04 | Write-mode detection, T01 | Which bindings define "the bound tables", and how does ClickHouse prove the ALTER right? Detection runs per database and may run before any binding is confirmed. | Bound tables: (a) tables of confirmed bindings only. (b) tables of all non-rejected bindings. (c) every table found by the last profile run. Method for ClickHouse: (x) parse `SHOW GRANTS` (misses role grants and wildcards). (y) `CHECK GRANT` per table and right (not checked on 26.8.2.7). (z) `system.grants` joined to the user's roles. | (a) with an error "no confirmed binding" if none exist, and (y) if a spike on 26.8.2.7 shows it works, else (z). Only confirmed bindings are ever written (D8), and the check must follow roles. | TEST |
| P1-Q4 | S06 | `std run`, steps 4 to 7 | What happens when the stream or a database call fails in the middle of a run? The plan names no transaction scope. | (a) One transaction per batch of 5,000 values. Earlier batches stay. The run row becomes `failed` with the error, and the advisory lock is released. (b) One transaction for the whole run. A failure leaves nothing. (c) As (a), and the next run first marks any `running` run row of that binding as `failed`. | (c). Step 5 re-evaluates only values without a current mapping or with a changed fingerprint, so kept batches are safe, and a crash that never wrote `failed` must not hide the state. A single transaction would hold locks for millions of values. | BLOCK |
| P1-Q5 | S13 | T01: "a second test user" | Who creates the second Argilla user, with which role and workspace, and how is it removed? | (a) The test fixture creates it through the Argilla REST API with the admin key of the test stack, role `annotator`, in `STD_ARGILLA_WORKSPACE`, and deletes it at the end. (b) The owner creates it once and puts it in `.env`. | (a). The test stack is local and throwaway, and T04 of S14 and T02 of S13 also need a reviewer login. No new owner step and no password in the repo. | TEST |
| P1-Q6 | S13 | Dataset `std_review_<type>`: `c1` to `c20` | Tier 0 may give an `ambiguous` value more than 20 candidates. What does the adapter do with the rest? | (a) Show the first 20 by `entity_id` order, record the total as metadata `candidates_total`, and let the reviewer pick `other_entity`. (b) Refuse to push the value and report it. (c) Raise the cap. | (a). The choice list is fixed at 20 by the plan, `other_entity` already exists for a missing candidate, and the total in metadata keeps the cut visible (rule C3). | BLOCK |
| P1-Q7 | S14 | `std audit pull`, `audit_item.verdict` | A reviewer may change a submitted response after a first pull. Does a later pull overwrite the verdict? The table allows one verdict per item and `audit.result` is one event per item. | (a) The first pulled verdict is final. Later changes are ignored and counted in the report. (b) The latest submitted response wins. Each change adds an `audit.result` event, and stats use the last one. | (b). D35 keeps every event, so history stays, and the owner wants the reviewer's final word. Stats use `verdict`, not the event list. | TEST |

Counts: 7 open (3 BLOCK: Q2, Q4, Q6; 4 TEST: Q1, Q3, Q5, Q7).

## Settled by sources

- S01 12 entity types: P0 migration `stdref/0001_core.sql` seeds exactly 12 `ref.entity_type` rows. The S03 table lists name patterns for 9 types only; `seniority` and `job_function` have none.
- S01 `work.forbid_change`, `work.decision_event`, `work.source_db`: all in `stdwork/0001_core.sql`.
- S01 migration numbers 0003 to 0006: `stdwork` has only 0001 and 0002; 10-phase-0.md §P0-S04 says numbers follow step order; P2 starts at 0007.
- S01 method `tier0.saved`: no CHECK on `method`, and S06 reuses saved mappings without writing a row, so it is never written. The implementer does not emit it. The S14 `LIKE 'tier0.%'` filter is unaffected.
- S02 normalizer: `standard.norm.norm_value` (P0-S03, same definition as ground-truth-guide §3.5; `is_blank` for blanks).
- S03 match rate sample: the plan says "first 1,000 distinct non-blank values ordered by `md5(value)`": distinct, each counted once, raw value. No weighting.
- S03 minimum rate floor: none. Only "all rates 0 and no signal" gives `none`; a human confirms every binding (D8).
- S03 `job_title` as a separate type: it is its own `ref.entity_type` row and shares the occupation patterns. Its entities come only from review (#114), so its match rate is 0 until then and ties go to the name heuristic.
- S03 "text-like column": `profile/discover.py` (PG: text, varchar, char, json, jsonb and their arrays; ClickHouse: String, FixedString, Array(String)).
- S03 T04 confirmation text: 02 §4: typed exactly as the command prints it; no TTY gives exit 3. The test reads the prompt text.
- S03 LLM model id: `STD_LLM_MODEL` in `.env` (02 §3). The seed number is a small local choice (use 0, record it in `detection`).
- S03 T06 `gpu` and "0 skips": 03 §5 runs gpu tests in `verify.sh` and an unreachable endpoint fails them. T06 asserts the recorded error, so nothing is skipped. `check_skips.py` (03) allows no skip without a C5 comment.
- S05 `Cand` and `policy` types: `Cand` = `{entity_id, name_id, reason}` from S01 `candidates`; `policy` = one `work.match_policy` row. Local types, no owner effect.
- S05 `suspect_invalid` thresholds: `bindings/heuristics.py` already has 120 characters, 12 tokens and the exemptions; P0-S16 and S05 use the same function.
- S05 `reason` on candidates: not tested; a small local choice (use `trusted_name`, or the context key that matched).
- S06 fingerprint action names: `work.action_type` rows with `applies_to_ref`: `alias.add`, `alias.retire` and `entity.*` (merge and split included). `ref.applied_event` has no action column and the databases are separate (D20a), so the app reads the event IDs from `stdwork` and checks them against `applied_event`.
- S06 `mapping.auto_approve` event columns: `work.decision_event` (0001_core). `subject_kind='value'`, `subject_id=value_id`. Actor name and type are a small local choice (use `std run` and `rule`, as D35 and S14 do).
- S07 libpostal: P0-S02 T06 fixes `POST /parse` with `{"addresses":[...]}`, the response shape, and `/health.model_sha256`. The URL key is `STD_LIBPOSTAL_URL` (02 §3).
- S07 `recovery_suggestion` columns: listed in the plan; column types are a local choice.
- S08 `<chunk_rows>` in `plan`: S09 sets the default 10,000; `plan` uses it.
- S08 ClickHouse DDL details: S08 says the spikes T01 to T03 decide, and a failed spike stops the step and asks the owner.
- S09 NULL context: see Q2. PostgreSQL is consistent between S02 and S09 (JSON null on both sides).
- S10 ClickHouse map column order: undo rebuilds with the same generated statement from `writeback/ddl.py` (S12 step 3), so order is whatever the generator produces. Use sorted context keys.
- S10 owner-only undo: 02 §4 (`--actor-type human`, typed confirmation, exit 3 without a TTY); 90-owner-actions §4 lists `std writeback undo`.
- S11 replacement name kinds: `gleif_legal`, `ror_display`, `linguist_name`, `onet_software_name` all exist in `refdata/seed.py` and the loaders as trusted kinds.
- S13 truncation note: small local choice (use a metadata field `full_length`).
- S14 report date: small local choice (UTC date, `YYYY-MM-DD`).
- scipy as test dependency: `scipy==1.18.1` is already a runtime dependency in `pyproject.toml`.

Settled: 28 items.

## Data and services for Phase 1

| What | Where or version | Who provides | Status |
|---|---|---|---|
| Reference releases (read-only mount) | `/home/bayern/mnt/std-refdata/releases`: cip2020 2020, cpe 2026-11-04, esco 1.2.1, geonames 2026-11-05, gleif 2026-11-08, gleif_elf 1.6, isced2011 2011, iscedf2013 2013-v2.3, isco08 08-2021, isic4 4, isic5 5, iso639_3 2026-07-22, linguist 2026-11-04, naics2022 2022, onet 31.0, psl 2026-11-04, ror 2.14 | present | Seen on 2026-11-08. Content and checksums not re-checked here. |
| Reference DB `stdref` + `stdwork` | `pgvector/pgvector:0.8.7-pg17-trixie` | image pinned in 02 §1.2 | Phase 0 built it |
| Fixture PostgreSQL source | `postgres:16.15-trixie` | image pinned in 02 §1.2 | tests start it |
| Fixture ClickHouse source | `clickhouse/clickhouse-server:26.8.2.7` | image pinned in 02 §1.2 | tests start it |
| Argilla | `argilla/argilla-server:v2.8.0`, `elasticsearch:8.17.0`, `postgres:14`, `redis:7.4.6` | pinned in 02 §1.2 | Elasticsearch and `postgres:14` digests were resolved in P0-S02 (HANDOFF_ARCHIVE); not re-checked |
| Argilla admin account and API key | `docker/argilla/.env` | owner | needed by S13, S14 `review` and `review_browser` tests |
| Second Argilla test user | created by the test fixture | test code | see Q5 |
| libpostal | local image `normalization-libpostal`, ID `99103e2b82da`, port 8090 | normalization project, local only | needed by S07 T01 and T03; the fixture stops if the ID changed (03 fixtures table) |
| Playwright Chromium | `playwright==1.64.0` | dev dependency | needed by S13 T02 and T05 |
| GPU endpoint `STD_LLM_URL` / `STD_LLM_MODEL` | `.env` | owner starts the model (90 §5) | needed only by S03 T06; unreachable fails the test unless that test's own rule applies |
| G-SRC input databases | `SRC_<NAME>_*` blocks in `.env`, read-only users | owner (90 §3) | needed only by S15 T05 (acceptance). A ClickHouse user also needs `GRANT SELECT ON system.parts`. |
| Owner-only commands in S15 T05 | `std bindings confirm/set-context`, `std writemode confirm` | owner, in a terminal | agents must not run them |
