-- P3-S10 T03 (40-phase-3.md, D35 #92): records are kept forever. write_history (0009), suggestion (0011)
-- and match_policy_version (0004) block UPDATE and DELETE but not TRUNCATE, so a superuser could empty
-- them. Same mechanism as decision_event_no_truncate (0001): a statement trigger on work.forbid_change().
CREATE TRIGGER write_history_no_truncate BEFORE TRUNCATE ON work.write_history
  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();
CREATE TRIGGER suggestion_no_truncate BEFORE TRUNCATE ON work.suggestion
  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();
CREATE TRIGGER match_policy_version_no_truncate BEFORE TRUNCATE ON work.match_policy_version
  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();
