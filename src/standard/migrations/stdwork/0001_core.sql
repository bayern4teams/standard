CREATE SCHEMA work;

CREATE TABLE work.action_type (code text PRIMARY KEY, applies_to_ref boolean NOT NULL);
-- Seeded with every action in design.md D35 and the actions the plan lists for P0-S04.
INSERT INTO work.action_type VALUES
 ('binding.suggest',false),
 ('binding.confirm',false),
 ('binding.reject',false),
 ('action.confirm',false),
 ('writemode.confirm',false),
 ('mapping.auto_approve',false),
 ('suggestion.record',false),
 ('review.approve',false),
 ('review.reject',false),
 ('review.edit',false),
 ('candidate.reject',false),
 ('alias.add',true),
 ('alias.retire',true),
 ('entity.propose',true),
 ('entity.approve',true),
 ('entity.reject',true),
 ('entity.merge',true),
 ('entity.split',true),
 ('entity.seed',true),
 ('relation.add',true),
 ('writeback.apply',false),
 ('writeback.undo',false),
 ('audit.sample',false),
 ('audit.result',false),
 ('audit.pause',false),
 ('audit.resume',false),
 ('release.stage',false),
 ('release.validate',false),
 ('release.activate',true),
 ('release.reject',false),
 ('release.impact',false),
 ('policy.change',false),
 ('benchmark.approve',false),
 ('gpu.retry',false),
 ('gpu.queue',false),
 ('merge.suggest',false),
 ('vocab.approve',true);
-- Later steps add their own action types in their own migrations (each step names them); an event with an unknown action fails (FK).

CREATE TABLE work.decision_event (
  event_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at           timestamptz NOT NULL DEFAULT clock_timestamp(),
  actor        text NOT NULL,
  actor_type   text NOT NULL CHECK (actor_type IN ('human','agent','rule','system')),
  action       text NOT NULL REFERENCES work.action_type,
  subject_kind text NOT NULL,      -- 'binding','value','entity','release','policy','writeback','audit','run',…
  subject_id   text NOT NULL,
  reason       text,
  evidence     jsonb NOT NULL DEFAULT '{}'::jsonb,
  payload      jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX decision_event_subject ON work.decision_event (subject_kind, subject_id, at);

CREATE FUNCTION work.forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'append-only table %: % is not allowed (design.md D35)', TG_TABLE_NAME, TG_OP; END $$;
CREATE TRIGGER decision_event_no_update BEFORE UPDATE OR DELETE ON work.decision_event
  FOR EACH ROW EXECUTE FUNCTION work.forbid_change();
CREATE TRIGGER decision_event_no_truncate BEFORE TRUNCATE ON work.decision_event
  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();

CREATE TABLE work.outbox_state (
  event_id    bigint PRIMARY KEY REFERENCES work.decision_event,
  applied_at  timestamptz,
  attempts    int NOT NULL DEFAULT 0,
  last_error  text
);

CREATE TABLE work.source_db (
  db_id        smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name         text NOT NULL UNIQUE,
  kind         text NOT NULL CHECK (kind IN ('postgres','clickhouse')),
  env_prefix   text NOT NULL,
  write_mode_detected char(1) CHECK (write_mode_detected IN ('D','W','R')),
  write_mode   char(1) CHECK (write_mode IN ('D','W','R')),
  write_mode_event_id bigint REFERENCES work.decision_event
);

CREATE TABLE work.profile_run (
  run_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  db_id       smallint NOT NULL REFERENCES work.source_db,
  started_at  timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  status      text NOT NULL CHECK (status IN ('running','done','failed')),
  error       text
);

CREATE TABLE work.profile_column (
  run_id         bigint NOT NULL REFERENCES work.profile_run,
  schema_name    text NOT NULL,
  table_name     text NOT NULL,
  column_name    text NOT NULL,
  data_type      text NOT NULL,
  row_count      bigint,            -- exact for PG via count(*) only if the table is below 10M rows, else reltuples estimate flagged
  row_count_exact boolean NOT NULL,
  distinct_count bigint NOT NULL,
  null_count     bigint NOT NULL,
  blank_count    bigint NOT NULL,
  json_array_share numeric NOT NULL,     -- share of distinct non-null values that parse as a JSON array
  delimiter_candidates jsonb NOT NULL,   -- {",": share, ";": share, "|": share}
  languages      jsonb NOT NULL,         -- lingua ISO 639-1 → count over a sample (P0-S16)
  suspect_invalid_share numeric NOT NULL,
  length_p50 int, length_p95 int, length_max int,
  PRIMARY KEY (run_id, schema_name, table_name, column_name)
);

GRANT USAGE ON SCHEMA work TO std_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA work TO std_app;
REVOKE UPDATE, DELETE, TRUNCATE ON work.decision_event FROM std_app;
REVOKE DELETE, TRUNCATE ON ALL TABLES IN SCHEMA work FROM std_app;
