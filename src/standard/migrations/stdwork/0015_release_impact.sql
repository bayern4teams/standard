-- P3-S03 (40-phase-3.md): the touching items of a release's impact analysis (D23, #17). One row
-- per diff row (release_id, external_id) that can change a mapping; a safe diff row has none.
-- `status` is `open` until P3-S04 pushes the item to review and records the decision. The plan
-- names this file 0010_release_impact.sql; 0001 to 0014 are taken, so it is the next free number.
-- `change` is the diff's change (added, removed, changed); `entity_id` is the concept's entity
-- (NULL for an added concept, which has none before P3-S04). std_app never deletes a row.
CREATE TABLE work.release_impact_item (
  release_id        int    NOT NULL,                       -- ref.authority_release (another database)
  external_id       text   NOT NULL,
  change            text   NOT NULL,
  entity_id         bigint,
  affected_value_ids bigint[] NOT NULL DEFAULT '{}',
  status            text   NOT NULL DEFAULT 'open' CHECK (status IN ('open','accepted','rejected')),
  event_id          bigint NOT NULL REFERENCES work.decision_event,  -- the release.impact event
  PRIMARY KEY (release_id, external_id)
);

GRANT SELECT, INSERT, UPDATE ON work.release_impact_item TO std_app;
