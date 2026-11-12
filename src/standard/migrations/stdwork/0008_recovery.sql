-- P1-S07 (20-phase-1.md): recovery suggestions for invalid and unresolved location and country
-- values. The plan names this file `0004_recovery.sql`; 0004 is taken (decision #179), so the next
-- free number is used. P2-S01 introduces the general `suggestion` table; until then this holds them.
CREATE TABLE work.recovery_suggestion (
  value_id        bigint NOT NULL REFERENCES work.observed_value,
  source          text NOT NULL CHECK (source IN ('libpostal')),
  component       text NOT NULL CHECK (component IN ('country','city')),
  recovered_value text NOT NULL,
  tier0_result    jsonb NOT NULL,   -- tier 0 on the recovered value, shown to the reviewer only (#121)
  event_id        bigint NOT NULL REFERENCES work.decision_event,
  PRIMARY KEY (value_id, source, component)
);

GRANT SELECT, INSERT, UPDATE ON work.recovery_suggestion TO std_app;
