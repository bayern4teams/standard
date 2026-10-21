# Phase 1: tier 0, column detection, write-back, history, audit

Goal (design.md §4): tier 0, column detection and confirmation, write-back (D modes, PostgreSQL and ClickHouse), history, and audit sampling.

Exit criteria (design.md §4):

- **X1.1** Re-running unchanged input makes 0 matcher calls.
- **X1.2** Write-back can be reversed from `write_history`.
- **X1.3** 0 table clones.

Binding decisions for this phase:

- D8–D19, D26, D29, D33, D35
- #2, #8, #9, #11, #12, #13, #31–#45, #47
- #114–#121 (incl. #115/#125 trust), #126–#128

## Step overview

| Step | Title | Depends on |
|---|---|---|
| P1-S01 | Schema: bindings, values, mappings, runs, policy | P0 complete |
| P1-S02 | Distinct-value streaming and multi-value splitting | S01 |
| P1-S03 | Column-type detection and human confirmation | S02 |
| P1-S04 | Write modes and column actions | S03 |
| P1-S05 | Tier-0 matcher | S01 |
| P1-S06 | `std run` with tier 0, mapping history, re-run without matcher calls | S02, S05 |
| P1-S07 | Invalid values and recovery suggestions (libpostal) | S06 |
| P1-S08 | DDL scripts (mode D) and own DDL (mode W) | S04 |
| P1-S09 | PostgreSQL chunked write-back | S06, S08 |
| P1-S10 | Undo from write history | S09, S12 |
| P1-S11 | In-place correction | S09 |
| P1-S12 | ClickHouse map tables, dictionaries, ALIAS columns | S06, S08 |
| P1-S13 | Argilla adapter, hardening, XSS attack | S01 |
| P1-S14 | 5% audit, Clopper-Pearson, pause and resume | S06, S13 |
| P1-S15 | Phase-1 exit and read-only acceptance | all |

---

## P1-S01: Schema (migration `stdwork/0003_bindings_values.sql`)

```sql
CREATE TABLE work.source_binding (
  binding_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  db_id          smallint NOT NULL REFERENCES work.source_db,
  schema_name    text NOT NULL,                 -- ClickHouse: the database
  table_name     text NOT NULL,
  column_name    text NOT NULL,
  data_type      text NOT NULL,
  entity_type    text,                          -- one of ref.entity_type.code; checked by the app (no cross-DB FK, D20a)
  value_format   text CHECK (value_format IN ('atomic','json_array','delimited','native_array')),
  delimiter      text,                          -- only for 'delimited'
  context        jsonb NOT NULL DEFAULT '{}'::jsonb,   -- see "Binding context" below
  row_key        text[],                        -- PK / unique NOT NULL columns (PostgreSQL); NULL if none (#128)
  detection      jsonb,                         -- signals and scores from P1-S03
  status         text NOT NULL CHECK (status IN ('suggested','confirmed','rejected')),
  event_id       bigint NOT NULL REFERENCES work.decision_event,
  UNIQUE (db_id, schema_name, table_name, column_name),
  CHECK (value_format <> 'delimited' OR delimiter IS NOT NULL)
);

CREATE TABLE work.column_action (
  binding_id          bigint PRIMARY KEY REFERENCES work.source_binding,
  add_id_columns      boolean NOT NULL,
  in_place_correction boolean NOT NULL,
  id_column_name      text NOT NULL,
  status_column_name  text NOT NULL,
  status              text NOT NULL CHECK (status IN ('suggested','confirmed')),
  event_id            bigint NOT NULL REFERENCES work.decision_event
);

CREATE TABLE work.observed_value (              -- the decision unit (design.md §3)
  value_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  binding_id    bigint NOT NULL REFERENCES work.source_binding,
  norm_value    text NOT NULL,
  context       jsonb NOT NULL DEFAULT '{}'::jsonb,
  context_hash  text NOT NULL,                   -- sha256 of canonical JSON of context
  display_value text NOT NULL,                   -- the first raw spelling seen (for reviewers)
  occurrences   bigint NOT NULL,
  flags         text[] NOT NULL DEFAULT '{}',    -- e.g. 'suspected_invalid', 'split_unclear'
  first_seen    timestamptz NOT NULL DEFAULT now(),
  last_seen     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (binding_id, norm_value, context_hash)
);

CREATE TABLE work.raw_variant (                 -- raw spelling → decision unit, needed for write-back joins
  binding_id    bigint NOT NULL REFERENCES work.source_binding,
  raw_value     text NOT NULL,
  context_hash  text NOT NULL,
  value_id      bigint NOT NULL REFERENCES work.observed_value,
  occurrences   bigint NOT NULL,
  PRIMARY KEY (binding_id, raw_value, context_hash)
);

CREATE TABLE work.raw_cell (                    -- multi-value cells (D9, D15)
  binding_id      bigint NOT NULL REFERENCES work.source_binding,
  raw_cell        text NOT NULL,
  context_hash    text NOT NULL,
  part_value_ids  bigint[] NOT NULL,             -- in cell order; empty when split_status = 'unclear'
  split_status    text NOT NULL CHECK (split_status IN ('ok','unclear')),
  occurrences     bigint NOT NULL,
  PRIMARY KEY (binding_id, raw_cell, context_hash)
);

CREATE TABLE work.value_mapping (               -- append-only history; one current row per value
  mapping_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  value_id        bigint NOT NULL REFERENCES work.observed_value,
  state           text NOT NULL CHECK (state IN ('resolved','needs_review','ambiguous','invalid','unresolved')),
  entity_id       bigint,
  match_type      text CHECK (match_type IN ('exact','value_narrower','value_broader','related','none')),
  method          text NOT NULL,               -- tier0.saved | tier0.alias | tier0.code | tier0.org_rule | tier0.loc_rule | tier0.blank | review | propagation | …
  tier            smallint,
  candidates      jsonb,                       -- for ambiguous / needs_review: [{entity_id, name_id, reason}]
  reason          text,                        -- e.g. 'tier0_paused', 'org_context_missing', 'suspected_invalid'
  ref_fingerprint text NOT NULL,               -- see P1-S06
  event_id        bigint NOT NULL REFERENCES work.decision_event,
  valid_from      timestamptz NOT NULL DEFAULT now(),
  valid_to        timestamptz,
  CHECK ((state = 'resolved') = (entity_id IS NOT NULL))
);
CREATE UNIQUE INDEX value_mapping_current ON work.value_mapping (value_id) WHERE valid_to IS NULL;

CREATE TABLE work.candidate_rejection (         -- #13
  norm_value          text NOT NULL,
  entity_type         text NOT NULL,
  scope_binding_id    bigint,                  -- NULL = global
  scope_context_hash  text,                    -- NULL = any context
  entity_id           bigint NOT NULL,
  entity_version      int NOT NULL,
  event_id            bigint NOT NULL REFERENCES work.decision_event
);
CREATE INDEX candidate_rejection_lookup ON work.candidate_rejection (entity_type, norm_value);

CREATE TABLE work.run (
  run_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  binding_id      bigint NOT NULL REFERENCES work.source_binding,
  started_at      timestamptz NOT NULL DEFAULT now(),
  finished_at     timestamptz,
  status          text NOT NULL CHECK (status IN ('running','done','failed')),
  tiers           smallint[] NOT NULL,
  counts          jsonb NOT NULL DEFAULT '{}'::jsonb,   -- distinct values, new values, per state
  matcher_calls   jsonb NOT NULL DEFAULT '{}'::jsonb,   -- per tier: number of values the tier evaluated (X1.1)
  ref_fingerprint text NOT NULL,
  error           text
);

CREATE TABLE work.match_policy_version (        -- append-only; the current policy = the highest version per type
  entity_type    text NOT NULL,
  version        int NOT NULL,
  error_target   numeric NOT NULL CHECK (error_target > 0 AND error_target < 1),
  audit_rate     numeric NOT NULL CHECK (audit_rate > 0 AND audit_rate <= 1),
  k              int,
  tier2_model    text,
  tier3_model    text,
  enabled_tiers  smallint[] NOT NULL,
  tier0_paused   boolean NOT NULL,
  event_id       bigint NOT NULL REFERENCES work.decision_event,
  PRIMARY KEY (entity_type, version)
);
CREATE VIEW work.match_policy AS
  SELECT DISTINCT ON (entity_type) * FROM work.match_policy_version ORDER BY entity_type, version DESC;
-- Seed rows (event 'policy.change', actor system, reason 'initial policy from design.md D5, D29'):
-- every entity type: version 1, error_target 0.01, audit_rate 0.05, enabled_tiers '{0}', tier0_paused false.

CREATE TRIGGER value_mapping_no_delete BEFORE DELETE OR TRUNCATE ON work.value_mapping
  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();
CREATE TRIGGER match_policy_version_no_change BEFORE UPDATE OR DELETE ON work.match_policy_version
  FOR EACH ROW EXECUTE FUNCTION work.forbid_change();
```

`value_mapping` rows are closed by setting `valid_to`. That is the only allowed UPDATE, and it is enforced by a trigger:

```sql
CREATE FUNCTION work.value_mapping_only_close() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.valid_to IS NULL AND NEW.valid_to IS NOT NULL
     AND (to_jsonb(NEW) - 'valid_to') = (to_jsonb(OLD) - 'valid_to') THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'value_mapping: only closing the current row (valid_to) is allowed';
END $$;
CREATE TRIGGER value_mapping_close_only BEFORE UPDATE ON work.value_mapping
  FOR EACH ROW EXECUTE FUNCTION work.value_mapping_only_close();
```

### Binding context (D11, #3, #126)

`source_binding.context` holds:

```json
{ "columns": { "country": "s.\"country_code\"", "domain": "j.\"website\"" },
  "join": "LEFT JOIN \"public\".\"company\" j ON j.\"id\" = s.\"company_id\"",
  "ch_context_dicts": [ { "name": "country", "table": "db.company", "key": "id", "attr": "country", "source_key": "company_id" } ] }
```

- `columns` maps a fixed **context key** to an SQL expression over the source row alias `s` and the optional join alias `j`. The allowed keys are `country`, `domain`, `lei`, `ror`, `admin1`, `city` and `full_address`. `full_address` is for recovery only (P1-S07).
- The text is written by the owner and confirmed by the owner through `std bindings set-context` (owner-only). It is never generated from data. Before it is stored, two checks run:
  1. Any text containing a `;` character is refused, so no second statement can be added.
  2. The full stream query is executed with `LIMIT 0` inside a read-only transaction (`SET TRANSACTION READ ONLY`; ClickHouse `readonly=1`). An error means refused, with the database's message.
- When the binding is confirmed, the app validates:
  - the join gives **at most one row per source row**: `count(*)` of the joined select equals `count(*)` of the table
  - every expression is cast to `text` and stays valid

  If either fails, the context is rejected with the measured counts.
- ClickHouse bindings can't use `join` in ALIAS columns. When the context comes from another ClickHouse table, `ch_context_dicts` describes the chained dictionary (#126). Its validation requires `count() = uniqExact(key)` on that table. If it fails, the context for ALIAS is dropped and context-dependent values show `ambiguous` in ClickHouse. The full mapping stays in stdwork.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Migration applies. Inserting a `value_mapping` row with `state='resolved'` and a NULL `entity_id` fails (CHECK). |
| T02 | — | Updating any column other than `valid_to` fails. Updating `valid_to` on a current row works. Updating an already closed row fails. Deleting fails. |
| T03 | — | A second current mapping for the same `value_id` fails (unique partial index). |
| T04 | — | `work.match_policy` shows one row per entity type (12) with `error_target = 0.01` and `audit_rate = 0.05`, and the seed event exists. |

---

## P1-S02: Distinct-value streaming and multi-value splitting (D9, D12, D15)

**Files `values/stream.py` and `values/split.py`.**

- **Stream query.** Identifiers come only through `db/ident.py`.

  PostgreSQL:

  ```sql
  SELECT s.<col>::text AS v, <ctx expr 1>::text AS c_country, …, count(*) AS n
  FROM <schema>.<table> s <join>
  WHERE s.<col> IS NOT NULL
  GROUP BY 1, 2, …
  ```

  It runs in a read-only transaction through a named server-side cursor, with `itersize` 10,000.

  ClickHouse: the same, with `toString(...)`, run through `query_row_block_stream` with the setting `readonly=1`.

  For `native_array` columns, the query first expands the array with `unnest` (PostgreSQL) or `arrayJoin` (ClickHouse), so each element becomes a row.
- **Context.** A context dict is built from the `c_*` columns. NULLs are kept as JSON null. `context_hash = sha256(json.dumps(ctx, sort_keys=True, separators=(',',':'), ensure_ascii=False))`. A binding without context uses `{}`.
- **Split** (`value_format`):
  - `atomic`: no split.
  - `json_array`: `json.loads`. The cell is split if the result is a list of strings or numbers. Any other result (invalid JSON, nested lists, objects) marks the cell `split_status='unclear'` (D9).
  - `delimited`: split on the confirmed delimiter, strip each part, drop empty parts.
  - `native_array`: already expanded by the query.
- **Upsert.** For each streamed row:
  1. Compute `norm_value`.
  2. Upsert `observed_value` on `(binding_id, norm_value, context_hash)`, adding occurrences and updating `last_seen`.
  3. Upsert `raw_variant`.
  4. For multi-value bindings, also upsert `raw_cell` with the part `value_id`s in order.

  Writes are batched (5,000 rows per `executemany` or COPY into a temp table followed by `INSERT … ON CONFLICT`).
- **Occurrence counts are replaced, not summed, per run.** Each run first writes its counts into a run-scoped temp table `pg_temp.run_values` in stdwork. At the end, one statement sets `occurrences` to the new counts, updates `last_seen` and inserts new values. A value no longer present in the source keeps its row with `occurrences = 0`; rows are never deleted.
- **Memory.** No full set is held in Python: one block at a time.

### Contract tests

Fixtures are generated tables in `src_pg` and `src_ch`: random value sets with duplicates differing only in case and spacing, contexts, NULLs, blanks, JSON arrays (valid, invalid, nested), delimited cells and native arrays.

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | After streaming, the number of `observed_value` rows per binding equals the test's own count of distinct `(norm_value, context_hash)`, computed in Python from a full `SELECT` of the fixture table (the fixture is small, ≤ 50,000 rows). |
| T02 | — | `raw_variant` occurrences equal the test's `GROUP BY` counts per raw value and context. |
| T03 | M | A JSON array `["Python"," SQL "]` becomes 2 parts in order. `[1,2]` becomes 2 parts "1" and "2". `[["a"]]`, `{"a":1}` and `[Python` are marked `unclear` with no parts. |
| T04 | — | A second stream of an unchanged table changes no `occurrences`, and `last_seen` moves. A deleted row reduces the occurrences exactly. |
| T05 | — | A 2,000,000-row PostgreSQL table with 500,000 distinct values: peak RSS < 500 MB, and the source DB sees only SELECT (03 §10 method). |
| T06 | M | Property: `context_hash` is independent of dict insertion order and equal for equal dicts. |

---

## P1-S03: Column-type detection and confirmation (D8, #27)

**Files `bindings/detect.py` and `bindings/heuristics.py`** (the latter created in P0-S16).

`std bindings suggest --db NAME` works over the latest profile run. For every text-like column it computes three signals and stores them in `detection`:

1. **Name heuristic.** For each entity type, a case-insensitive regex list over the column and table names:

   | entity_type | patterns |
   |---|---|
   | skill | `skill` |
   | occupation, job_title | `title`, `job`, `position`, `occupation`, `role` |
   | organization | `company`, `employer`, `organi[sz]ation`, `org`, `institution`, `university`, `school` |
   | location | `city`, `location`, `place`, `address`, `region`, `state`, `province` |
   | country | `country` |
   | language | `lang`, `language` |
   | industry | `industry`, `sector`, `naics`, `nace`, `isic` |
   | field_of_study | `major`, `field_of_study`, `discipline`, `degree`, `study` |
   | technology | `tech`, `tool`, `software`, `stack`, `framework` |

   Score 1 for a match, else 0. These patterns only order the suggestions; a human confirms every binding.
2. **Reference match rate.** Take a deterministic sample: the first 1,000 distinct non-blank values ordered by `md5(value)`. For each entity type, compute the share of sample values whose `norm_value` equals a current trusted name of that type (any number of entities). This is one SQL query per type against `ref.entity_name` using the tier-0 index.
3. **Model vote.** This runs only if `STD_LLM_URL` is set; otherwise it is recorded as `"not configured"`.
   - The request is a chat completion with temperature 0, a fixed seed and `response_format` JSON schema `{entity_type: enum[types + "none"], confidence: number 0..1}`.
   - The prompt contains the column name, the table name and 20 sample values (`md5` order), with HTML-escaped values.
   - The prompt text is stored once in `src/standard/bindings/prompts/column_type_v1.txt`, and its SHA-256 is recorded with the vote.
   - A model failure is recorded and never blocks the suggestion.

The suggested type is the type with the highest reference match rate. Ties are broken by the name heuristic, then by the model vote. If every match rate is 0 and no signal points anywhere, the suggestion is `none` and is listed as "no type found".

- The suggested `value_format` is `native_array` for array columns, `json_array` when the profile's `json_array_share` ≥ 0.9, and otherwise `atomic`. `delimited` is **never** suggested (D9: only clearly-list formats); the owner may confirm it explicitly with a delimiter.
- **Row key.** For PostgreSQL, the primary key, else the first unique index whose columns are all NOT NULL; NULL if none (#128). ClickHouse tables get no row key (in-place correction on ClickHouse is not available, because writes go through ALIAS columns, D14).
- Every suggestion records a `binding.suggest` event with actor `system`. Confirm and reject are owner-only CLI commands and record `binding.confirm` / `binding.reject` with actor type `human`. Nothing runs on a binding that is not confirmed (D8).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | A fixture table whose column `skills` holds 1,000 values drawn from real ESCO skill names (taken by the test from `stdref`) plus 10% noise: the suggestion is `skill`, the match rate is within ±0.02 of the test's own computation, and the format is `atomic`. |
| T02 | — | A column of JSON arrays of ESCO skill names → `skill`, `json_array`. |
| T03 | — | `std run --binding <suggested id>` exits non-zero: "binding not confirmed". |
| T04 | — | Owner-only: `std bindings confirm` without a TTY exits 3. With a pseudo-TTY (the test uses `pty`) and the exact confirmation text, it records `binding.confirm` with `actor_type='human'`. |
| T05 | — | A context with a join that duplicates rows (one-to-many) is rejected, with both counts in the message. |
| T06 | gpu | With `STD_LLM_URL` set, the detection JSON contains the model ID, the prompt SHA-256 and a vote whose `entity_type` is in the enum. With the endpoint unreachable, the suggestion still completes and records the error. (This is the one place where an unreachable GPU is not a test failure: the test asserts the recorded error. That proves the "never blocks" rule.) |
| T07 | — | Row key: a table with a PK → the PK columns; with only a unique index on a nullable column → NULL; with a unique NOT NULL index → those columns. |

---

## P1-S04: Write modes and column actions (D16, D19, #47, #128)

**File `bindings/actions.py`.**

**Write-mode detection** (`std writemode detect --db NAME`), per database:

- PostgreSQL:
  - If the app user owns every bound table, or is a member of the owner role (`pg_has_role(current_user, tableowner, 'MEMBER')`) → `W`.
  - Otherwise `D`.
- ClickHouse: `SHOW GRANTS` / `system.grants` for the app user:
  - `ALTER ADD COLUMN` on the bound tables plus `CREATE DICTIONARY` and `CREATE TABLE` on database `std` → `W`.
  - Otherwise `D`.
- `R` is never detected; only the owner sets it.

The result is stored in `write_mode_detected`. `std writemode confirm --mode X` (owner-only) sets `write_mode` and records `writemode.confirm`.

**Mode R guard.** `writeback/*` functions call `require_write_mode(db, {'D','W'})` before opening any connection with write intent. In R mode it raises `WriteModeError("database <name> is read-only (mode R); results stay in stdwork")`.

**Column actions** (`std actions suggest --binding ID`):

- `add_id_columns = true`
- `in_place_correction = true` only if all of these hold:
  - the binding is `atomic`
  - the database is PostgreSQL
  - `row_key` is not NULL (#128)
  - the column type is text-like
  - otherwise `false`, with the reason
- The column names come from `ident.std_column_names(col)` (#37).

`std actions confirm` (owner-only) records `action.confirm`. Confirming `--in-place` on a table without a row key fails with: "in-place correction needs a primary key or unique NOT NULL key (#128); ask the DBA to add one".

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | PostgreSQL: the table owner → `W`; a user with only SELECT and column UPDATE → `D`. ClickHouse: a user with full grants → `W`; a read-only user → `D`. |
| T02 | — | Mode R: `std writeback apply` exits non-zero with the R message, and the PostgreSQL `pg_stat_activity` / ClickHouse `system.query_log` show no session of the app user that ran anything but SELECT during the test window. |
| T03 | — | `actions suggest` on a table without a key → `in_place_correction=false`, reason `no_row_key`. Confirming `--in-place` fails with the #128 message. |
| T04 | M | A column name that makes `<col>_std_status` longer than 63 bytes → the suggestion fails with the 63-byte message (P0-S03). |

---

## P1-S05: Tier-0 matcher (D25, D26, D11, #8, #9, #11, #12, #13, #115, #120, #121)

**File `match/tier0.py`** (core). It is a pure decision function over database lookups. It holds no state.

```python
@dataclass
class Tier0Result:
    state: Literal['resolved','needs_review','ambiguous','invalid','unresolved']
    entity_id: int | None; method: str; candidates: list[Cand]; reason: str | None

def decide(ref, work, *, binding, norm_value, display_value, context, policy) -> Tier0Result
```

The rules apply **in this order** and stop at the first one that decides:

1. **Blank.** If `is_blank(display_value)` → `invalid`, method `tier0.blank` (#121).
2. **Saved decision.** This is handled by P1-S06 before `decide` is called. `decide` is never called for values that have a valid saved decision.
3. **Candidates.**

   ```sql
   SELECT DISTINCT public_api.resolve(n.entity_id) AS eid, n.name_id, n.name_type
   FROM ref.entity_name n JOIN ref.entity e ON e.entity_id = n.entity_id
   WHERE n.entity_type = :type AND n.norm_name = :v AND n.valid_to IS NULL AND n.trusted
     AND (n.scope_binding_id IS NULL OR n.scope_binding_id = :binding)
     AND e.status IN ('active','merged')
   ```

   Then drop:
   - entities whose resolved survivor is not `active`
   - entities rejected for this value: a `candidate_rejection` row with the same `norm_value` and `entity_type`, the same scope binding or none, the same `context_hash` or none, and `entity_version` = the entity's current version (#13)

   The result is C, the set of distinct resolved entity IDs.
4. **No candidates.** `|C| = 0` → `unresolved` (later tiers, or review if tiers 1–3 are off).
5. **Type rules:**
   - **organization** (D11, #10): auto-approval needs context agreement. C' = the entities in C with at least one of:
     - `entity_attribute.country` = upper(context.country)
     - `domain` = `registered_domain(context.domain)`
     - `lei` = context.lei
     - `ror` = context.ror

     If there is no context key at all → `needs_review`, reason `org_context_missing`. If `|C'| = 1` → approve. If `|C'| = 0` → `needs_review`, reason `org_context_disagrees`. If `|C'| > 1` → `ambiguous`.
   - **location** (D11, #9): if `|C| = 1` → approve. Otherwise C' = C filtered by `country` (and by `admin1` when given). `|C'| = 1` → approve; else `ambiguous` with all of C' (or C) as candidates. **Population is never used.**
   - **all other types**: `|C| = 1` → approve; `|C| > 1` → `ambiguous` (e.g. "Software Engineer" in ESCO and O*NET, #123).
6. **Pause** (#118, #127). If the policy for the type has `tier0_paused = true`, a would-be approval becomes `needs_review`, reason `tier0_paused`. The candidate is stored in `candidates`.
7. **Approve.** `resolved`, `match_type='exact'`, and the method:
   - `tier0.code` if the matched name has `name_type = 'code'`
   - `tier0.org_rule` / `tier0.loc_rule` when a type rule decided
   - `tier0.alias` otherwise

Suspicious values (#121): `bindings/heuristics.py::suspect_invalid(value, entity_type)` flags values longer than 120 characters or with more than 12 tokens, in all types except `field_of_study` and `skill`. The thresholds are the ones defined for the profile in P0-S16. Flagged values that tier 0 does not resolve get the flag `suspected_invalid` and the state `needs_review`. A flagged value that tier 0 resolves exactly is still resolved, because an exact trusted name is not invalid.

### Contract tests

All tests use the full `refdb_loaded` and assert against an oracle the test writes itself, in SQL.

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Occupation binding, value "software developer" (no other entity of type occupation has this trusted name; the test checks that first) → resolved to the entity of ESCO `f2b15a0e…`, method `tier0.alias`. |
| T02 | — | Value "Software Engineer" (occupation) → `ambiguous`, with candidates containing the ESCO software-developer entity **and** the O*NET 15-1252.00 entity (#123). The test asserts exactly the set computed by its oracle query. |
| T03 | — | Location "Paris" with no context → `ambiguous`, and the candidates include GeoNames `2988507` and `4717560`. With context `country=FR` → resolved to `2988507` only if the oracle finds exactly one FR candidate. Otherwise the test expects `ambiguous` with exactly the oracle's FR set. (The test never assumes the count; the oracle decides.) |
| T04 | — | Organization "MICROSOFT CORPORATION" with no context → `needs_review` (`org_context_missing`). With `country=US` → resolved to the LEI `INR2EJN1ERAN0W5ZP974` entity, if the oracle's US set has exactly one. With `country=DE` → `needs_review` (`org_context_disagrees`). |
| T05 | — | Untrusted only: a value equal to an `esco_hidden` label that matches no trusted name → `unresolved`. |
| T06 | — | Scoped alias: an alias added with `scope_binding_id = B1` resolves in B1 and is `unresolved` in B2 (#120). |
| T07 | — | Candidate rejection: after rejecting entity E for value v in B1, v in B1 no longer resolves to E (state `unresolved`/`ambiguous` per the oracle). In B2 it still resolves. After E's `version` increases, the rejection no longer applies. |
| T08 | — | Merged entity: a name on entity A, with A merged into B (via redirect), resolves to B. |
| T09 | M | Blank: `""`, `"   "` and `"​"` → `invalid`, `tier0.blank`, with no DB query (the test counts queries with `pg_stat_statements` enabled in the test container; delta = 0). |
| T10 | M | Paused policy: a would-be approval → `needs_review`, `tier0_paused`, with the candidate stored. |
| T11 | — | Code match: industry value "621" → resolved to the ISIC Rev.5 621 entity, method `tier0.code`, if the oracle shows the code is unique among trusted industry names. Otherwise `ambiguous` with the oracle set. |
| T12 | — | Property over 2,000 random trusted names sampled from `stdref` (the test's SQL): for each, `decide` gives `resolved` iff the oracle count of distinct resolved active entities with that trusted name in the type is 1 (non-org, non-location types). This is the key correctness test of tier 0. |

---

## P1-S06: `std run` with tier 0 and mapping history (X1.1)

**File `match/pipeline.py`.** `std run --binding ID [--tiers 0]`. In Phase 1, only tier 0 exists. Tiers 1–3 are added in Phase 2, and asking for them before then fails with "tier N arrives in Phase 2".

1. Check that the binding is confirmed and its database is registered.
2. Take the advisory lock `pg_try_advisory_lock(hashtext('std.run'), binding_id)`. If it is already held → exit with "run already active for binding".
3. Compute the `ref_fingerprint` = sha256 of:
   - the active release IDs (sorted)
   - `max(event_id)` over `ref.applied_event` for alias, entity and merge actions
   - the policy versions of the binding's type
   - the pipeline code version (`standard.__version__`)
4. Stream (P1-S02).
5. **Select values to evaluate.**
   - Values with no current mapping are evaluated.
   - Values whose current mapping state is `resolved` or `invalid` are **reused** and are never re-evaluated by a run. Changes to them come only from review, merges or propagation (D18, Phase 3).
   - Values in `needs_review`, `ambiguous` or `unresolved` are re-evaluated **only if** their mapping's `ref_fingerprint` differs from the current one.
6. For each selected value: `tier0.decide`. If the new decision differs from the current one (state, entity, method or candidates), close the current mapping and insert the new one with a `mapping.auto_approve` event for `resolved`, or `suggestion.record` for the other states. Events are batched with one event per value, because D35 records per value. The inserts go through COPY into a temp table, then `INSERT … SELECT`.
7. `run.matcher_calls = {"tier0": <number of decide calls>}`. Counts per state go to `run.counts`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | X1.1: first run on a fixture → `matcher_calls.tier0 = N` (the number of distinct values). A second run with no change → `matcher_calls.tier0 = 0`, no new `value_mapping` rows and no new events. |
| T02 | — | Adding 7 new distinct values to the source → the next run has `matcher_calls.tier0 = 7`. |
| T03 | — | Adding a trusted alias that makes an `unresolved` value resolvable (through the alias handler, which changes the fingerprint) → the next run evaluates only the values in `needs_review`/`ambiguous`/`unresolved`, and that value becomes `resolved`. Resolved values aren't evaluated (the count equals the number of non-final values). |
| T04 | — | Two concurrent `std run` for the same binding → one exits "already active", and the other completes. |
| T05 | — | Every current `value_mapping` row has an `event_id` whose action matches its state, and the number of events equals the number of mapping rows written by the run. |
| T06 | — | Point in time: after two runs that change a value's state, the mapping as of time t1 (`valid_from <= t1 AND (valid_to IS NULL OR valid_to > t1)`) equals the first decision (D33). |

---

## P1-S07: Invalid values and recovery suggestions (D10, #28, #121)

- Blank values are `invalid` (P1-S05).
- `suspected_invalid` values go to review (P1-S05).
- **Recovery.** For bindings of type `location` or `country` whose context defines `full_address`:
  1. For every value that is `needs_review` with `suspected_invalid`, or `unresolved`, call libpostal `POST /parse` in batches of 500 with the `full_address` context value.
  2. The `country` or `city` component becomes a **recovery suggestion**: a `suggestion` row (the table is introduced in P2-S01; in Phase 1, migration `stdwork/0004_recovery.sql` creates `work.recovery_suggestion(value_id, source 'libpostal', component, recovered_value, tier0_result jsonb, event_id)`).
  3. Tier 0 is run on the recovered value only to **show** the reviewer its result. The value is never resolved by it (#121).
- The libpostal model checksum (`/health.model_sha256`) is stored in the event evidence.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | libpostal | A location binding whose value is `"Country located primarily in North America"` (the real example, ground-truth-guide §6.2) and whose context `full_address` = `"1 Main St, Toronto, ON, Canada"` → state `needs_review`, flag `suspected_invalid`, and a recovery suggestion with component `country` = `canada`. The mapping state is **not** `resolved`. |
| T02 | — | With the libpostal container stopped: the run completes, recovery is recorded as failed in the event, and the mapping states are the same as without recovery. |
| T03 | M | Batching: 1,201 values produce exactly 3 HTTP calls. Counted from `std`'s request log lines, not by patching. |

---

## P1-S08: DDL scripts and own DDL (D14, D15, D19, #37, #117, #119, #126)

**File `writeback/ddl.py`** (core). `std writeback plan --binding ID` prints, and writes to `evidence`-style output `./writeback-plans/<db>/<binding>.sql` (git-ignored), the exact SQL for the mode.

**PostgreSQL** (atomic → `bigint` / `text`; multi-value → `bigint[]` / `text[]`):

```sql
-- Mode D: for the DBA. Mode W: executed by the app.
ALTER TABLE "<schema>"."<table>" ADD COLUMN IF NOT EXISTS "<col>_std_id" bigint,
                                 ADD COLUMN IF NOT EXISTS "<col>_std_status" text;
-- mode D only:
GRANT SELECT ON "<schema>"."<table>" TO "<app_user>";
GRANT UPDATE ("<col>_std_id", "<col>_std_status") ON "<schema>"."<table>" TO "<app_user>";
GRANT UPDATE ("<col>") ON "<schema>"."<table>" TO "<app_user>";          -- only if in-place confirmed
GRANT TEMPORARY ON DATABASE "<db>" TO "<app_user>";
-- optional, recommended (#119): lets autovacuum keep up between chunks
ALTER TABLE "<schema>"."<table>" SET (autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = <chunk_rows>);
```

Adding nullable columns without a default is metadata-only (research.md §2), so there is no rewrite.

**ClickHouse** (#117, #126):

```sql
CREATE DATABASE IF NOT EXISTS std;
CREATE TABLE IF NOT EXISTS std.map_<binding_id> (
  raw_value String, <ctx_key> String, …,             -- one column per context key, '' for NULL (see below)
  entity_id UInt64, status LowCardinality(String),
  entity_ids Array(UInt64), statuses Array(String)    -- multi-value bindings (D15)
) ENGINE = MergeTree ORDER BY (raw_value, <ctx_key>, …);
CREATE DICTIONARY IF NOT EXISTS std.dict_<binding_id> (
  raw_value String, <ctx_key> String, …,
  entity_id UInt64 DEFAULT 0, status String DEFAULT '', entity_ids Array(UInt64) DEFAULT [], statuses Array(String) DEFAULT []
) PRIMARY KEY raw_value, <ctx_key>, …
SOURCE(CLICKHOUSE(DB 'std' TABLE 'map_<binding_id>' USER 'std_dict' PASSWORD '<set by DBA>'))
LAYOUT(COMPLEX_KEY_HASHED()) LIFETIME(0);
-- chained context dictionary per ch_context_dicts entry (#126):
CREATE DICTIONARY IF NOT EXISTS std.ctx_<binding_id>_<name> (<key> <KeyType>, <attr> String DEFAULT '')
PRIMARY KEY <key> SOURCE(CLICKHOUSE(DB '<db>' TABLE '<table>' USER 'std_dict' PASSWORD '<set by DBA>'))
LAYOUT(HASHED()) LIFETIME(MIN 3600 MAX 7200);
ALTER TABLE `<db>`.`<table>`
  ADD COLUMN IF NOT EXISTS `<col>_std_id` Nullable(UInt64) ALIAS
    if(`<col>` IS NULL, NULL, nullIf(dictGetOrDefault('std.dict_<b>', 'entity_id', tuple(toString(`<col>`), <ctx exprs>), toUInt64(0)), 0)),
  ADD COLUMN IF NOT EXISTS `<col>_std_status` Nullable(String) ALIAS
    if(`<col>` IS NULL, NULL, nullIf(dictGetOrDefault('std.dict_<b>', 'status', tuple(toString(`<col>`), <ctx exprs>), ''), ''));
-- multi-value, JSON-array cell: entity_ids / statuses keyed by the raw cell
-- native Array(String): arrayMap(x -> dictGetOrDefault('std.dict_<b>','entity_id', tuple(x, <ctx exprs>), toUInt64(0)), `<col>`)
-- mode D only:
CREATE USER IF NOT EXISTS std_dict IDENTIFIED BY '<DBA sets>' HOST LOCAL;   -- reads std.* and the context tables only
GRANT SELECT ON std.* TO std_dict;
GRANT SELECT ON `<db>`.`<context table>` TO std_dict;
GRANT SELECT, INSERT, CREATE TABLE, DROP TABLE ON std.* TO <app_user>;
GRANT SYSTEM RELOAD DICTIONARY ON std.* TO <app_user>;
```

- `<ctx exprs>` is `ifNull(toString(<expr>), '')` for same-table context, or `dictGetOrDefault('std.ctx_<b>_<name>', '<attr>', <source_key>, '')` for chained context.
- Unseen values (not yet in the map) get NULL ID and NULL status. That means "not processed yet", the same as PostgreSQL rows that a run has not reached.
- **Array ID representation (D15):** ClickHouse `Array(UInt64)` uses `0` for elements with no ID. The status array says why. PostgreSQL `bigint[]` uses `NULL` for those elements.
- In mode W the app executes these statements itself. The `std_dict` password comes from `.env` key `SRC_<NAME>_DICT_PASSWORD` (added to `.env.example` in this step).

**Spike tests first.** T01–T03 prove on ClickHouse 26.8.2.7 that the planned ALIAS expressions work. If any of them fails, the step stops and the owner is asked. No different design is chosen alone.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Spike: a ClickHouse table with an ALIAS column calling `dictGetOrDefault` over a `COMPLEX_KEY_HASHED` dictionary with a CLICKHOUSE source returns the mapped IDs and NULL for unmapped values. `SELECT *` doesn't include ALIAS columns; selecting them by name does. |
| T02 | — | Spike: `arrayMap` with `dictGetOrDefault` inside an ALIAS over an `Array(String)` column returns the mapped array. |
| T03 | — | Spike: a chained context dictionary inside the key tuple returns context-dependent IDs: the value "Paris" with company → country FR versus US gives two different IDs. |
| T04 | — | `plan` for PostgreSQL mode D prints exactly the statements above, with identifiers quoted. Running them as superuser on the fixture and then running `apply` as the restricted app user works. Running `apply` before the DBA script fails with an error naming the missing column and the plan command. |
| T05 | — | Hostile identifiers (P0-S03 generator) for the schema, table and column survive the generated DDL on PostgreSQL 16 and ClickHouse 26.8. |
| T06 | — | `ALTER TABLE ADD COLUMN` doesn't rewrite: `pg_class.relfilenode` of the table is unchanged afterwards. In ClickHouse, `system.parts` bytes on disk are unchanged after adding the ALIAS columns. |

---

## P1-S09: PostgreSQL chunked write-back (D14, D15, D18 basis, #31, #119)

**Files `writeback/pg.py` and migration `stdwork/0005_write_history.sql`** (core):

```sql
CREATE TABLE work.write_batch (
  batch_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  binding_id   bigint NOT NULL REFERENCES work.source_binding,
  kind         text NOT NULL CHECK (kind IN ('id_status','in_place','undo')),
  event_id     bigint NOT NULL REFERENCES work.decision_event,
  chunk_rows   int NOT NULL,
  chunks_total int, chunks_done int NOT NULL DEFAULT 0,
  status       text NOT NULL CHECK (status IN ('running','waiting_vacuum','done','failed','undone')),
  started_at   timestamptz NOT NULL DEFAULT now(), finished_at timestamptz
);
CREATE TABLE work.write_history_key (           -- ID/status write-back: per mapping key (row-independent)
  batch_id       bigint NOT NULL REFERENCES work.write_batch,
  raw_value      text NOT NULL,
  context        jsonb NOT NULL,
  old_entity     jsonb,                        -- previous {entity_id|entity_ids, status|statuses} written for this key; NULL if none
  new_entity     jsonb NOT NULL,
  rows_updated   bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (batch_id, raw_value, context)
);
CREATE TABLE work.write_history (               -- in-place correction: per row (#128, D17)
  batch_id     bigint NOT NULL REFERENCES work.write_batch,
  row_key      jsonb NOT NULL,                  -- {pk_col: value, …}
  column_name  text NOT NULL,
  old_value    text,
  new_value    text,
  at           timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (batch_id, row_key, column_name)
);
CREATE TRIGGER write_history_append_only BEFORE UPDATE OR DELETE ON work.write_history
  FOR EACH ROW EXECUTE FUNCTION work.forbid_change();
CREATE TRIGGER write_history_key_append_only BEFORE DELETE ON work.write_history_key
  FOR EACH ROW EXECUTE FUNCTION work.forbid_change();
```

`write_history_key.rows_updated` is the only column that is updated, once per chunk. A trigger allows only increases of `rows_updated`, using the same pattern as `value_mapping_only_close`.

**`std writeback apply --binding ID [--chunk-rows N]`** (default N = 10,000, a starting value; T07 measures it):

1. Run `require_write_mode`, then check that the action is confirmed and the columns exist. If they don't, print the `plan` hint.
2. Build the target mapping from stdwork:
   - for every `raw_variant` (atomic) or `raw_cell` (multi-value) of the binding: the current state and entity of its value(s)
   - status text = `resolved` | `needs_review` (for `needs_review` and `unresolved`) | `ambiguous` | `invalid` (#38)
   - the ID is set only for `resolved` (D13); a `merged` entity ID is written as its survivor (`public_api.resolve`)
3. Insert a `write_batch` row and record the event `writeback.apply` (payload: binding, batch, counts).
4. `CREATE TEMP TABLE std_map (raw_value text, context jsonb, entity_id bigint, status text, entity_ids bigint[], statuses text[])` in the **source** DB, COPY the target mapping into it, then `ANALYZE std_map`.
5. Compute the old values per key for `write_history_key`. This is the mapping from the previous `done` batch for this binding (stored in stdwork), not read from the table. Insert the `write_history_key` rows **before** any UPDATE.
6. **Chunks by physical block range.** `relpages` from `pg_class` (after `ANALYZE`) gives B blocks. The blocks per chunk = `max(1, round(N * relpages / max(reltuples, 1)))`. For each `[b0, b1)`:

   ```sql
   UPDATE "<s>"."<t>" AS t SET "<col>_std_id" = m.entity_id, "<col>_std_status" = m.status
   FROM pg_temp.std_map m <, context subquery when join is used>
   WHERE t.ctid >= '(b0,0)'::tid AND t.ctid < '(b1,0)'::tid
     AND m.raw_value = t."<col>"::text
     AND m.context = jsonb_build_object('<k1>', (<expr1>)::text, …)      -- '{}'::jsonb when no context
     AND (t."<col>_std_id", t."<col>_std_status") IS DISTINCT FROM (m.entity_id, m.status);
   ```

   Commit each chunk. Then update `rows_updated` and `chunks_done`. The last chunk ends at `b1 = B + 1000` to include pages added by concurrent inserts during the run. Rows added after the run are written by the next apply.
7. **Between chunks** (#119):
   - Mode W: `VACUUM "<s>"."<t>"`, plain VACUUM in autocommit mode, never FULL.
   - Mode D: poll `pg_stat_user_tables` for the table every 5 s until `n_dead_tup < N` or `last_autovacuum` is newer than the chunk's commit. The wait is capped by `STD_AUTOVACUUM_MAX_WAIT_S` (default 1800, a starting value). On timeout, the batch status becomes `waiting_vacuum`, the command exits with code 4 and the message "autovacuum has not cleaned <t>; DBA can lower its autovacuum thresholds (see plan output) — re-run apply to resume", and the next `apply` resumes from `chunks_done`.
8. Status `done`, plus `finished_at`.

**Never used:** `CREATE TABLE AS`, `VACUUM FULL`, `CLUSTER`, `pg_repack`, `ALTER TABLE … SET DATA TYPE` and `TRUNCATE`. A guard greps `src/standard/writeback/` for these words and fails on a hit.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | After apply: for every source row, the test's own join of the row's value and context with stdwork gives the same `_std_id` and `_std_status`. Checked over all rows of a 200,000-row fixture with 3 context keys and a join. |
| T02 | — | X1.3: `relfilenode` is unchanged, and `pg_relation_size` after apply plus vacuum is ≤ 1.3 × the size before. The bound is generous for the two new columns and the in-chunk dead tuples; a clone would be ≥ 2×. |
| T03 | — | Crash resume: `apply` runs in a subprocess with `STD_TEST_CRASH_AFTER_CHUNK=3`. A second `apply` resumes with chunk 4, the final state equals T01, and `chunks_done = chunks_total`. |
| T04 | — | Mode D with autovacuum disabled on the fixture table (`autovacuum_enabled = false`) and `STD_AUTOVACUUM_MAX_WAIT_S=10`: the exit code is 4, the status `waiting_vacuum`, and the message names the DBA action. |
| T05 | — | Multi-value: a JSON-array column → `bigint[]` with `NULL` for unresolved parts and a status array of the same length. Unclear cells get an empty ID array and the status array `{needs_review}`. |
| T06 | — | Idempotent: a second `apply` with no mapping change updates 0 rows (`rows_updated` delta 0; `pg_stat_user_tables.n_tup_upd` delta 0). |
| T07 | — | Measurement (not a pass/fail on speed): a 1,000,000-row table, N=10,000; the evidence records time per chunk, dead tuples and the final size. Pass condition: T01's equality on this table. |
| T08 | — | Concurrent inserts during apply (a second process inserts 10,000 rows): no error. Those rows are either written or NULL, never wrong (each written row matches the oracle). |

---

## P1-S10: Undo (X1.2)

`std writeback undo --binding ID --batch BATCH_ID` (owner-only, because it changes source data):

- **id_status batch.** For each `write_history_key` row: the same chunked UPDATE, setting the columns back to `old_entity` (NULL if none), **only** where the current column values still equal `new_entity`. A newer batch has newer values; those rows are not touched, and the count is reported.
- **in_place batch.** For each `write_history` row: `UPDATE … SET "<col>" = old_value WHERE <row_key> AND "<col>" = new_value`. Rows changed by someone else since then are skipped and reported.
- **ClickHouse batch.** The previous map content is restored: `std.map_<b>` is rebuilt from the `write_history_key` `old_entity` values, then the dictionary is reloaded.
- A new `write_batch(kind='undo')` and the event `writeback.undo` are recorded. The original batch gets status `undone`. History rows are never deleted.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | X1.2: snapshot the full fixture table (all columns, as a SHA-256 of the sorted rows), apply, undo. The snapshot hash equals the one before apply, on PostgreSQL. ClickHouse: the result of `SELECT <col>_std_id, <col>_std_status` equals the state before apply. |
| T02 | — | Apply A, apply B (a different mapping), undo A → rows written by B are untouched, and the report counts them as skipped. |
| T03 | — | In-place: apply in-place, then change 5 rows manually, then undo → those 5 rows keep the manual values and are reported; all others are restored exactly. |
| T04 | — | `DELETE FROM work.write_history` fails (append-only). |

---

## P1-S11: In-place correction (D16, D17, #33, #35, #42–#45, #128)

Runs inside `apply` when the action has `in_place_correction = true`. In-place is applied **only** to rows whose value's mapping is `resolved` **and** `match_type = 'exact'` (#45). Values reached through review must also be exact.

**Replacement name** (`writeback/inplace_name.py`, core). It picks, in this order, and stops at the first rule that yields **exactly one** name:

| Entity type | Name chosen |
|---|---|
| organization | the current `legal` name of kind `gleif_legal`; else the ROR `ror_display` name. Official registered name, never translated (#43). |
| technology | the `linguist_name`, else the `onet_software_name`. CPE-only entities: none (all names untrusted). |
| all other types | a trusted `common` name with `lang` = `en-US`; else with `lang` = `en` |

- If no rule yields exactly one name (none, or more than one at the same rule), the original is kept (#44) and only the ID is written. This is counted as `inplace_skipped_no_unique_english`.
- English variants present per authority are listed in the evidence (e.g. ESCO `en`), so the owner can see which English a value gets. If an authority's English labels are tagged `en-GB` only, they are not used (#42 rejected en-GB). The value is kept, and this is reported.
- Internal ID columns are never touched (#33): the UPDATE sets only the bound column.

**Order per chunk:**

1. `INSERT` the `write_history` rows (row key, old value, new value), using `SELECT <row_key cols>, "<col>" FROM … WHERE ctid range AND value in the in-place set`, into stdwork.
2. Commit stdwork.
3. Run the UPDATE in the source DB.
4. Commit.

A crash between steps 2 and 4 leaves history rows for values that were not changed. That is safe, because undo compares the current value with `new_value`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Exact-resolved values change to the chosen name; `value_narrower` and `related` values are unchanged; all of them get IDs. |
| T02 | — | Organizations get the GLEIF legal name exactly as in GLEIF, even when it is not English. |
| T03 | — | No history row → no change: the test counts that for every changed row a history row with the same old value exists (an equality join), and that the history rows were committed before the UPDATE (`write_history.at` < the source row's change time, recorded with `clock_timestamp()` into a test-only trigger on the fixture table). |
| T04 | M | `inplace_name` on generated entity name sets: 0 or 2 candidates at the deciding rule → None. |
| T05 | — | A table without a row key and in-place requested → refused (P1-S04 T03), and the column is unchanged. |

---

## P1-S12: ClickHouse map refresh (D14, #40, #117, #126)

`apply` for ClickHouse bindings:

1. `require_write_mode`. Check that the dictionary and ALIAS columns exist; otherwise print the plan hint.
2. Record `write_history_key` with the old map content (read from `std.map_<b>`) and the new content.
3. Create `std.map_<b>_new` with the same `CREATE TABLE` statement that `writeback/ddl.py` generates for `std.map_<b>`. Only the name differs; the table is the app's own, never a copy of a source table. Insert the new mapping with Arrow, 100,000 rows per insert.
4. `EXCHANGE TABLES std.map_<b> AND std.map_<b>_new`, then `DROP TABLE std.map_<b>_new`.
5. `SYSTEM RELOAD DICTIONARY std.dict_<b>`. This returns OK even on failure (research), so the app then checks `system.dictionaries`: `status = 'LOADED'`, `element_count` = the rows inserted, and `last_exception = ''`. On a mismatch → error with the exception text, and the previous map is restored by exchanging back.
6. Reload the chained context dictionaries.
7. The source tables get **0 bytes** of new data (D14).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | After apply: for every source row, the ALIAS values equal the test's oracle (the same as P1-S09 T01). |
| T02 | — | The source table's `system.parts` `bytes_on_disk` and `rows` are unchanged by apply. `system.mutations` has 0 rows for the table. |
| T03 | — | A dictionary load failure is simulated by making the map table unreadable to `std_dict` (`REVOKE SELECT`): apply fails with the dictionary exception, the previous mapping is still served (ALIAS values as before), and the batch is `failed`. |
| T04 | — | Chained context: two companies with the same location value and different countries get different IDs (#126). A context table with duplicate keys → the context is dropped, and context-dependent values show `ambiguous`. |
| T05 | — | Native `Array(String)` and JSON-array `String` bindings → arrays equal the oracle, with `0` for elements without an ID and the matching statuses. |

---

## P1-S13: Argilla adapter, hardening, XSS attack (#70, #80, #105)

**File `review/argilla_adapter.py`**: the only module that imports `argilla` (a guard checks this).

- **Escaping.** Every text sent goes through `html.escape(text, quote=True)`. All `TextField`s have `use_markdown=False`. Values are truncated to 2,000 characters, with the full length noted.
- **Datasets** (one per purpose and entity type, in workspace `STD_ARGILLA_WORKSPACE`):
  - `std_audit_<type>`:
    - fields `value`, `context`, `approved_entity` (ID, names, authority IDs)
    - question `verdict` (LabelQuestion: `correct`, `wrong_entity`, `wrong_match_type`, `invalid_value`, `unsure`)
    - question `note` (TextQuestion, optional)
  - `std_review_<type>` (used in P2-S07, defined here so the adapter is complete):
    - fields `value`, `context`, `candidates` (numbered plain text `c1 … c20`), `ai_opinions`
    - questions `choice` (LabelQuestion: `c1`…`c20`, `other_entity`, `none`, `invalid`, `ambiguous`, `new_entity`), `match_type` (LabelQuestion: the 5 D27 types), `other_entity_id` (TextQuestion, optional), `alias_scope` (LabelQuestion: `binding`, `global`, #120), `note` (TextQuestion, optional)
- **Push** (`log` records with `metadata.value_id`, `metadata.batch`). Suggestions are attached as Argilla suggestions with agent attribution (P2).
- **Pull.** Responses come from the Argilla REST API with `user_id`, `status`, `inserted_at` and `updated_at`; the SDK `Response` lacks timestamps (research). User IDs map to usernames through `GET /api/v1/users/{id}`. Only `submitted` responses are used.

**Bulk-submit spike** (T05): prove that a reviewer can submit many pre-filled records at once in the Argilla UI's bulk view, and that each record then has its own response with the reviewer's user ID. If the UI has no bulk submit, stop and ask the owner (D29 requires bulk confirm).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | review | Push 50 audit records and pull them; the field contents equal the escaped originals. A response submitted through the REST API as a second test user comes back with that user's name and timestamps. |
| T02 | review_browser | **XSS attack** (Playwright, headless Chromium). Push records whose value, context and candidates contain `<img src=x onerror="window.__xss=1">`, `<script>window.__xss=2</script>`, `javascript:` links, `"><svg onload=…>`, markdown links and RTL overrides. Log in to the UI as the test reviewer, open each record (annotation view and bulk view), and wait 3 s. `window.__xss` is undefined on every page, no dialog fired (`page.on('dialog')` count 0), and the payload text is visible as literal text. **If this fails: stop and ask the owner (#105).** |
| T03 | review | The Argilla port is not reachable on the host's non-loopback address (P0-S02 T07 repeated here against the running stack). |
| T04 | — | Guard: `argilla` is imported only in `review/argilla_adapter.py`. |
| T05 | review_browser | Bulk-submit spike, as described above, in Playwright: 25 pre-filled records submitted in one bulk action → 25 responses, each with the reviewer's user ID. |

---

## P1-S14: 5% audit, Clopper-Pearson, pause and resume (D5, D29, #68, #69, #118, #127)

Migration `stdwork/0006_audit.sql`:

```sql
CREATE TABLE work.audit_item (
  audit_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  value_id    bigint NOT NULL REFERENCES work.observed_value,
  mapping_id  bigint NOT NULL REFERENCES work.value_mapping,
  entity_type text NOT NULL,
  draw_event  bigint NOT NULL REFERENCES work.decision_event,
  verdict     text CHECK (verdict IN ('correct','wrong_entity','wrong_match_type','invalid_value','unsure')),
  reviewer    text, verdict_event bigint REFERENCES work.decision_event,
  UNIQUE (mapping_id)
);
```

- **Draw** (`std audit draw --type T`). The population is every current tier-0 auto-approval of type T (`method LIKE 'tier0.%'` and state `resolved`, excluding `tier0.blank`) that has not been audited yet. Sample size = `ceil(audit_rate × population)`. Selection uses `random.Random(seed)` with `seed = int.from_bytes(os.urandom(8))`, recorded in the `audit.sample` event. The items are pushed to `std_audit_T`.
- **Pull** (`std audit pull`). Verdicts are written with `audit.result` events, one per item, with the reviewer as actor and actor type `human`.
- **Stats** (`audit/stats.py`, core), per type, over all audited items with a verdict other than `unsure`:
  - n = audited, x = errors (any verdict other than `correct`)
  - `upper = clopper_pearson_upper(x, n, 0.95)` = `beta.ppf(0.95, x+1, n-x)` (1 if x = n)
  - `lower = clopper_pearson_lower(x, n, 0.95)` = `beta.ppf(0.05, x, n-x+1)` (0 if x = 0)

  The one-sided 95% level matches matching-architecture.md §2: 0 errors in about 300 items gives an upper bound below 1%.
- **Status per type:**
  - `certified` if `upper ≤ target`
  - `paused` if `lower > target` (#127)
  - otherwise `not_yet_certified`

  `std audit report` prints n, x, lower, upper and the status per type.
- **Pause** (`audit/pause.py`, core). When the status is `paused`: insert a new `match_policy_version` with `tier0_paused = true` (event `audit.pause`, actor `rule`, evidence n, x, lower, target), and write `evidence`-style report `audit-reports/<type>-<date>.md` (git-ignored) listing the wrong approvals (value IDs and entity IDs).
- **Resume** (`std audit resume --type T`, owner-only): a new policy version with `tier0_paused = false` (event `audit.resume`, actor type human).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | `clopper_pearson_upper(0, 299, 0.95) < 0.01 < clopper_pearson_upper(0, 298, 0.95)`. Both bounds match `scipy.stats.binomtest(x, n).proportion_ci(confidence_level=0.90, method='exact')` (one-sided 95% = two-sided 90%) for 1,000 random (x, n) pairs. |
| T02 | M | Status: (x=5, n=100, target 0.01) → `paused` (the lower bound ≈ 0.0196 > 0.01). (0, 50) → `not_yet_certified`. (0, 300) → `certified`. |
| T03 | — | Draw on 1,000 tier-0 approvals with audit_rate 0.05 → 50 items, distinct, all with `method LIKE 'tier0.%'`. A second draw with no new approvals → 0 items. The seed is in the event. |
| T04 | review | End to end: verdicts submitted through the Argilla REST API by the test reviewer (5 wrong out of 100) → pull → the policy is paused → the next `std run` turns would-be approvals into `needs_review` (`tier0_paused`) → owner-only `resume` with a pseudo-TTY → approvals resume. |
| T05 | — | `unsure` verdicts are excluded from n and listed separately in the report. |

---

## P1-S15: Phase-1 exit and read-only acceptance

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | X1.1 on a fresh fixture with 3 bindings (PostgreSQL atomic, PostgreSQL JSON-array, ClickHouse with chained context): run twice; the second run has `matcher_calls` = 0 for every binding. |
| T02 | — | X1.2: apply and undo on all 3 bindings; the before/after snapshots are equal (P1-S10 T01 method). |
| T03 | — | X1.3: for all bindings, `relfilenode` is unchanged, ClickHouse parts are unchanged, and the writeback guard (no CTAS, VACUUM FULL, CLUSTER, pg_repack) passes. |
| T04 | full_verify | Full `verify.sh` passes with 0 skips. |
| T05 | acceptance | On every `SRC_*` database in mode R: confirm 1–3 bindings with the owner (owner-only commands, run by the owner), then `std run`. The evidence holds the state counts per binding and the no-write proof (03 §10). No write-back runs in acceptance (#101). |
