-- P3-S07 (40-phase-3.md): the bindings whose write-back after a mapping change failed (D18, #41).
-- The plan names this file 0011_writeback_pending.sql; 0001 to 0015 are taken, so it is the next
-- free number. One row per binding: `since` is the first failure (a later failure keeps it and
-- replaces `reason`); `std writeback apply --pending` retries the binding and deletes the row.
CREATE TABLE work.writeback_pending (
  binding_id bigint PRIMARY KEY REFERENCES work.source_binding,
  since      timestamptz NOT NULL DEFAULT now(),
  reason     text NOT NULL
);

GRANT SELECT, INSERT, UPDATE, DELETE ON work.writeback_pending TO std_app;
