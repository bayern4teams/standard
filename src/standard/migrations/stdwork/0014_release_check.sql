-- P3-S01 (40-phase-3.md): the daily check history and the actions of phase 3. The plan names this
-- file `0009_release_check.sql`; 0001 to 0013 are taken (decision #179), so the next free number
-- is used.
INSERT INTO work.action_type VALUES
 ('release.manual_needed', false),
 ('ops.orphan_check', false),
 ('ops.backup', false),
 ('ops.backup_prune', false),
 ('ops.restore_test', false);

-- One row per check of one source: the newest checked_at of a source is its last_check.
CREATE TABLE work.release_check (
  source         text NOT NULL,
  checked_at     timestamptz NOT NULL DEFAULT now(),
  remote_version text NOT NULL,
  changed        boolean NOT NULL,
  event_id       bigint REFERENCES work.decision_event  -- the release.manual_needed event, if any
);
CREATE INDEX release_check_source ON work.release_check (source, checked_at DESC);

GRANT SELECT, INSERT ON work.release_check TO std_app;
