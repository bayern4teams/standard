-- P0-S14 (10-phase-0.md): merge and relation suggestions. The plan names this file
-- `0002_merge_suggestion.sql`; 0002 is taken by `0002_lookup_read_only.sql` (decision #179), so the
-- next free number is used, as P0-S09 did for `stdref/0004_legal_form.sql` (decision #258).
CREATE TABLE work.merge_suggestion (
  suggestion_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  entity_a bigint NOT NULL, entity_b bigint NOT NULL,           -- a < b
  reason text NOT NULL CHECK (reason IN ('wikidata_shared_item','identical_trusted_name')),
  evidence jsonb NOT NULL,
  status text NOT NULL CHECK (status IN ('open','accepted','rejected')) DEFAULT 'open',
  event_id bigint NOT NULL REFERENCES work.decision_event,
  UNIQUE (entity_a, entity_b, reason),
  CHECK (entity_a < entity_b)
);
CREATE TABLE work.relation_suggestion (
  suggestion_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  subject_id bigint NOT NULL, object_id bigint NOT NULL,
  relation_type text NOT NULL CHECK (relation_type IN ('parent','skill_technology')),
  reason text NOT NULL CHECK (reason IN ('statcan_cip_iscedf','name_similarity','skill_technology_name')),
  score numeric,
  evidence jsonb NOT NULL,
  status text NOT NULL CHECK (status IN ('open','accepted','rejected')) DEFAULT 'open',
  event_id bigint NOT NULL REFERENCES work.decision_event,
  UNIQUE (subject_id, object_id, relation_type, reason)
);

-- 0001_core.sql grants on the tables that existed then; a reviewer changes `status` (P2-S07).
GRANT SELECT, INSERT, UPDATE ON work.merge_suggestion, work.relation_suggestion TO std_app;
