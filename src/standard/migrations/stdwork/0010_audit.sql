-- P1-S14 (20-phase-1.md): the items of the 5% audit. The plan names this file `0006_audit.sql`;
-- 0006 to 0009 are taken (decision #179), so the next free number is used.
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

GRANT SELECT, INSERT, UPDATE ON work.audit_item TO std_app;
