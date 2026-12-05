-- Owner #291 Q3 (docs/decision-log.md, 2026-12-03): employment_type is the 13th entity type
-- (stdref/0011). 0004's seed VALUES list predates it and is applied + sha-pinned (P0-S04 T02),
-- so the policy row is added here, not by editing 0004. Same seed as 0004: one `policy.change`
-- event (actor system) with the same reason, then version 1 with the same defaults. Normal
-- identity ids, per the owner's SEED-EVENTS resolution (evidence/P1-S01/progress.md): the
-- helpers restart the identity above max(event_id). No grants: 0004 granted the whole tables.
WITH ev AS (
  INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id, reason)
  VALUES ('system', 'system', 'policy.change', 'policy', 'employment_type',
          'initial policy from design.md D5, D29')
  RETURNING event_id)
INSERT INTO work.match_policy_version (entity_type, version, error_target, audit_rate, enabled_tiers, tier0_paused, event_id)
SELECT 'employment_type', 1, 0.01, 0.05, '{0}', false, event_id FROM ev;
