-- P1-S09 (20-phase-1.md): write-back batches and their history. The plan names this file
-- `0005_write_history.sql`; 0005 to 0008 are taken (decision #179), so the next free number is used.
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
  old_entity     jsonb,                        -- previous {entity_id|entity_ids, status|statuses} for this key; NULL if none
  new_entity     jsonb NOT NULL,
  rows_updated   bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (batch_id, raw_value, context)
);

CREATE TABLE work.write_history (               -- in-place correction: per row (#128, D17)
  batch_id     bigint NOT NULL REFERENCES work.write_batch,
  row_key      jsonb NOT NULL,                  -- {pk_col: value, ...}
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

-- The only column of write_history_key that changes is rows_updated, and it only grows.
CREATE FUNCTION work.write_history_key_only_grow() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.rows_updated >= OLD.rows_updated
     AND (to_jsonb(NEW) - 'rows_updated') = (to_jsonb(OLD) - 'rows_updated') THEN RETURN NEW; END IF;
  RAISE EXCEPTION 'write_history_key: only an increase of rows_updated is allowed';
END $$;
CREATE TRIGGER write_history_key_grow_only BEFORE UPDATE ON work.write_history_key
  FOR EACH ROW EXECUTE FUNCTION work.write_history_key_only_grow();

GRANT SELECT, INSERT ON work.write_batch, work.write_history_key, work.write_history TO std_app;
GRANT UPDATE ON work.write_batch, work.write_history_key TO std_app;
