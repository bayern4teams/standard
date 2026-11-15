-- 0004 made work.match_policy with `SELECT *`. PostgreSQL fixes a view's column list when it is
-- created, so the columns 0011 added to work.match_policy_version (trgm_threshold, the tier-3 band,
-- the model names, the calibration) never reached the view. Replace it: the old columns stay in
-- their place and the new ones are appended, so the grant to std_app stays.
CREATE OR REPLACE VIEW work.match_policy AS
  SELECT DISTINCT ON (entity_type) * FROM work.match_policy_version ORDER BY entity_type, version DESC;
