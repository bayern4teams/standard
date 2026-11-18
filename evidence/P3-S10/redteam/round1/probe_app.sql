\set VERBOSITY terse
\echo == std_app probes
SET session_replication_role = replica;
ALTER TABLE work.suggestion DISABLE TRIGGER suggestion_no_truncate;
ALTER TABLE work.suggestion DISABLE TRIGGER ALL;
DROP TRIGGER suggestion_no_truncate ON work.suggestion;
DROP TABLE work.write_history;
ALTER TABLE work.write_history RENAME TO wh2;
CREATE OR REPLACE FUNCTION work.forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$;
CREATE TABLE work.x (a int);
CREATE TRIGGER t BEFORE TRUNCATE ON work.suggestion FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();
TRUNCATE work.write_history_key;
DELETE FROM work.write_history_key;
UPDATE work.write_history_key SET rows_updated = 0;
INSERT INTO work.match_policy_version SELECT * FROM work.match_policy_version LIMIT 1 ON CONFLICT (entity_type, version) DO UPDATE SET error_target=0.5;
MERGE INTO work.suggestion s USING (SELECT 1) q(a) ON false WHEN NOT MATCHED THEN DO NOTHING;
SELECT current_user, session_user;
SET ROLE std_admin;
SET SESSION AUTHORIZATION std_admin;
COPY work.suggestion TO PROGRAM 'true';
