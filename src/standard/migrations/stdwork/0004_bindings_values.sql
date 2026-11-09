-- P1-S01 (20-phase-1.md): bindings, observed values, mappings, runs, policy. The plan names this file
-- `0003_bindings_values.sql`; 0003 is taken, so the next free number is used (MIGRATION-NUM (a)).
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
-- Seed rows: every entity type of ref.entity_type (stdref/0001_core.sql; no cross-DB FK, D20a), version 1.
-- One 'policy.change' event per type (actor system), so each policy row has its own audit event.
-- The seed events take the IDs -1..-12 (OVERRIDING SYSTEM VALUE), never an ID of the identity
-- sequence: that sequence still starts at 1 in a new stdwork, as the tests of P0-S05 and the unit tests of
-- events.py expect (they restart it at 1 and count events).
WITH ev AS (
  INSERT INTO work.decision_event (event_id, actor, actor_type, action, subject_kind, subject_id, reason)
  OVERRIDING SYSTEM VALUE
  SELECT -row_number() OVER (ORDER BY t.code), 'system', 'system', 'policy.change', 'policy', t.code,
         'initial policy from design.md D5, D29'
  FROM (VALUES ('skill'),('occupation'),('job_title'),('field_of_study'),('industry'),('technology'),
               ('organization'),('location'),('country'),('language'),('seniority'),('job_function')) AS t(code)
  RETURNING event_id, subject_id)
INSERT INTO work.match_policy_version (entity_type, version, error_target, audit_rate, enabled_tiers, tier0_paused, event_id)
SELECT subject_id, 1, 0.01, 0.05, '{0}', false, event_id FROM ev;

CREATE TRIGGER value_mapping_no_delete BEFORE DELETE OR TRUNCATE ON work.value_mapping
  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();
CREATE TRIGGER match_policy_version_no_change BEFORE UPDATE OR DELETE ON work.match_policy_version
  FOR EACH ROW EXECUTE FUNCTION work.forbid_change();

CREATE FUNCTION work.value_mapping_only_close() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.valid_to IS NULL AND NEW.valid_to IS NOT NULL
     AND (to_jsonb(NEW) - 'valid_to') = (to_jsonb(OLD) - 'valid_to') THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'value_mapping: only closing the current row (valid_to) is allowed';
END $$;
CREATE TRIGGER value_mapping_close_only BEFORE UPDATE ON work.value_mapping
  FOR EACH ROW EXECUTE FUNCTION work.value_mapping_only_close();

-- 0001_core.sql grants only on the tables that existed then (as 0003_merge_suggestion.sql does). The
-- append-only tables get no UPDATE; value_mapping needs it to close a row (the trigger limits it).
GRANT SELECT, INSERT, UPDATE ON work.source_binding, work.column_action, work.observed_value,
  work.raw_variant, work.raw_cell, work.value_mapping, work.run TO std_app;
GRANT SELECT, INSERT ON work.candidate_rejection, work.match_policy_version TO std_app;
GRANT SELECT ON work.match_policy TO std_app;
