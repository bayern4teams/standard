-- P2-S01 (30-phase-2.md): the AI tables, the actions of phase 2 and the policy columns of tiers 2
-- and 3. The plan names this file `0007_ai.sql`; 0001 to 0010 are taken (decision #179), so the
-- next free number is used. No `stdref/0005_embedding.sql`: it creates no table, and the owner
-- skipped P2-S04 (the per-model embedding tables).
INSERT INTO work.action_type VALUES
 ('model.register', false),
 ('index.build', false),
 ('phase.start', false),
 ('phase.end', false),
 ('benchmark.run', false),
 ('benchmark.final', false);

CREATE TABLE work.model (
  model_key    text PRIMARY KEY,               -- e.g. 'bge-m3', 'qwen3-reranker-4b', 'vela-2.0-9b', 'gpt-oss-120b'
  role         text NOT NULL CHECK (role IN ('embedder','reranker','decision','llm')),
  family       text NOT NULL,                  -- base family, for the "different families" rule (D26, #62): 'qwen','gemma','gpt-oss','xlm-r','bge', …
  served_name  text NOT NULL,                  -- the id returned by /v1/models
  dims         int,                            -- embedders only
  licence      text NOT NULL,
  event_id     bigint NOT NULL REFERENCES work.decision_event
);

CREATE TABLE work.suggestion (                 -- design.md §3; every AI suggestion of every tier (D35)
  suggestion_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  value_id       bigint NOT NULL REFERENCES work.observed_value,
  run_id         bigint REFERENCES work.run,
  tier           smallint NOT NULL CHECK (tier IN (1,2,3)),
  model_key      text NOT NULL REFERENCES work.model,
  prompt_sha256  text,
  entity_id      bigint,                       -- NULL = 'none'
  match_type     text CHECK (match_type IN ('exact','value_narrower','value_broader','related','none')),
  probability    double precision,
  rank           int,                          -- tier 1: position after rerank
  evidence       jsonb NOT NULL DEFAULT '{}'::jsonb,   -- tier 3: tool calls + reasons; tier 2: all option probabilities
  ref_fingerprint text NOT NULL,
  event_id       bigint NOT NULL REFERENCES work.decision_event,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX suggestion_value ON work.suggestion (value_id, tier);
CREATE TRIGGER suggestion_append_only BEFORE UPDATE OR DELETE ON work.suggestion
  FOR EACH ROW EXECUTE FUNCTION work.forbid_change();

CREATE TABLE work.candidate_set (               -- tier-1 output per value (input for tiers 2 and 3)
  value_id       bigint NOT NULL REFERENCES work.observed_value,
  ref_fingerprint text NOT NULL,
  stage          text NOT NULL CHECK (stage IN ('retrieved','reranked')),
  candidates     jsonb NOT NULL,              -- [{entity_id, name_id, lexical, vector, rerank}], ordered
  created_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (value_id, ref_fingerprint, stage)
);

CREATE TABLE work.work_queue (                  -- D28
  value_id     bigint NOT NULL REFERENCES work.observed_value,
  phase        text NOT NULL CHECK (phase IN ('tier1','rerank','tier2','tier3')),
  reason       text NOT NULL CHECK (reason IN ('waiting_phase','gpu_unavailable')),
  attempts     int NOT NULL DEFAULT 0,
  next_try_at  timestamptz NOT NULL DEFAULT now(),
  enqueued_event bigint REFERENCES work.decision_event,
  PRIMARY KEY (value_id, phase)
);

ALTER TABLE work.match_policy_version
  ADD COLUMN tier3_band_low  double precision,     -- tier 3 runs when the calibrated tier-2 top probability is in [low, high)
  ADD COLUMN tier3_band_high double precision,
  ADD COLUMN embedder_model  text,
  ADD COLUMN reranker_model  text,
  ADD COLUMN calibration     jsonb,                -- fitted calibration per tier (isotonic thresholds), from the approved benchmark
  ADD COLUMN trgm_threshold  double precision;     -- pg_trgm.similarity_threshold for tier 1; NULL = pg_trgm default 0.3

GRANT SELECT, INSERT ON work.model, work.suggestion TO std_app;
GRANT SELECT, INSERT, UPDATE ON work.candidate_set, work.work_queue TO std_app;
