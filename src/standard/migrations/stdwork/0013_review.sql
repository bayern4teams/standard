-- P2-S07 (30-phase-2.md): the review queue. The plan names this file `0008_review.sql`; 0001 to
-- 0012 are taken (decision #179), so the next free number is used.
-- `queue.push` is the event of one `std review push` (its ID is the `batch` of the pushed records
-- and the `pushed_event` of the items); it must not start with `review.`, which the plan counts
-- as one event per reviewer response.
INSERT INTO work.action_type VALUES ('queue.push', false);

CREATE TABLE work.review_item (
  value_id       bigint NOT NULL REFERENCES work.observed_value,
  dataset        text NOT NULL,
  record_id      text NOT NULL,                  -- the Argilla server ID of the record
  pushed_event   bigint NOT NULL REFERENCES work.decision_event,
  status         text NOT NULL CHECK (status IN ('open','done')) DEFAULT 'open',
  response_event bigint REFERENCES work.decision_event,
  candidates     jsonb NOT NULL,                 -- the labels the record showed: {"c1": entity_id, ..., "o1": entity_id}
  PRIMARY KEY (dataset, record_id)
);
CREATE UNIQUE INDEX review_item_open ON work.review_item (value_id, dataset) WHERE status = 'open';

-- The suggestion datasets: a suggestion is pushed once (`record_id`), and answered through its status.
ALTER TABLE work.relation_suggestion
  ADD COLUMN record_id text, ADD COLUMN pushed_event bigint REFERENCES work.decision_event;
ALTER TABLE work.merge_suggestion
  ADD COLUMN record_id text, ADD COLUMN pushed_event bigint REFERENCES work.decision_event;

GRANT SELECT, INSERT, UPDATE ON work.review_item TO std_app;
