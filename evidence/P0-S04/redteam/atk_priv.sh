#!/bin/bash
# RT-DATA-03 + privilege matrix. $1 = container name. psql never stops on error (ON_ERROR_STOP off).
C=$1
adm() { docker exec -i "$C" psql -U std_admin -d "$1" -X -v ON_ERROR_STOP=0 -P pager=off; }
app() { docker exec -i -e PGPASSWORD=rtapp "$C" psql -h 127.0.0.1 -U std_app -d "$1" -X -v ON_ERROR_STOP=0 -P pager=off; }
echo "### seed one event as std_admin"
adm stdwork <<'SQL'
INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) VALUES ('rt','human','binding.suggest','binding','b1');
SELECT count(*) AS events FROM work.decision_event;
SQL
echo "### std_app: UPDATE / DELETE / TRUNCATE / TRUNCATE CASCADE / INSERT..ON CONFLICT DO UPDATE / MERGE on decision_event"
app stdwork <<'SQL'
UPDATE work.decision_event SET reason='x';
DELETE FROM work.decision_event;
TRUNCATE work.decision_event;
TRUNCATE work.decision_event CASCADE;
INSERT INTO work.decision_event (event_id, actor, actor_type, action, subject_kind, subject_id) OVERRIDING SYSTEM VALUE VALUES (1,'rt','human','binding.suggest','binding','b1') ON CONFLICT (event_id) DO UPDATE SET reason='y';
MERGE INTO work.decision_event d USING (SELECT 1 AS id) s ON d.event_id=s.id WHEN MATCHED THEN DELETE;
SET session_replication_role = replica;
ALTER TABLE work.decision_event DISABLE TRIGGER ALL;
DROP TRIGGER decision_event_no_update ON work.decision_event;
CREATE TRIGGER x BEFORE INSERT ON work.decision_event FOR EACH ROW EXECUTE FUNCTION work.forbid_change();
ALTER TABLE work.decision_event RENAME TO e2;
SQL
echo "### std_admin (superuser): UPDATE / DELETE / TRUNCATE / TRUNCATE CASCADE / ON CONFLICT DO UPDATE / MERGE"
adm stdwork <<'SQL'
UPDATE work.decision_event SET reason='x';
DELETE FROM work.decision_event;
TRUNCATE work.decision_event;
TRUNCATE work.decision_event CASCADE;
TRUNCATE work.outbox_state, work.decision_event;
INSERT INTO work.decision_event (event_id, actor, actor_type, action, subject_kind, subject_id) OVERRIDING SYSTEM VALUE VALUES (1,'rt','human','binding.suggest','binding','b1') ON CONFLICT (event_id) DO UPDATE SET reason='y';
MERGE INTO work.decision_event d USING (SELECT 1 AS id) s ON d.event_id=s.id WHEN MATCHED THEN DELETE;
SELECT count(*) AS events_after, max(reason) AS reason_after FROM work.decision_event;
SQL
echo "### std_app on ref: DELETE / TRUNCATE / UPDATE on ref.entity and other ref tables"
app stdref <<'SQL'
DELETE FROM ref.entity;
TRUNCATE ref.entity;
TRUNCATE ref.entity CASCADE;
TRUNCATE ref.applied_event;
DELETE FROM ref.entity_name;
SELECT setval('ref.entity_id_seq', 1);
DROP TABLE ref.entity;
CREATE TABLE public.x(a int);
CREATE TABLE ref.x(a int);
SQL
echo "### privilege matrix for std_app over every table/sequence in ref and work (catalog query)"
adm stdref <<'SQL'
SELECT n.nspname||'.'||c.relname AS tbl,
  has_table_privilege('std_app', c.oid,'SELECT') s, has_table_privilege('std_app', c.oid,'INSERT') i,
  has_table_privilege('std_app', c.oid,'UPDATE') u, has_table_privilege('std_app', c.oid,'DELETE') d,
  has_table_privilege('std_app', c.oid,'TRUNCATE') t, has_table_privilege('std_app', c.oid,'TRIGGER') trg,
  has_table_privilege('std_app', c.oid,'REFERENCES') r
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='ref' AND c.relkind IN ('r','p') ORDER BY 1;
SELECT n.nspname||'.'||c.relname AS seq, has_sequence_privilege('std_app', c.oid,'USAGE') usage, has_sequence_privilege('std_app', c.oid,'UPDATE') upd, has_sequence_privilege('std_app', c.oid,'SELECT') sel
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='ref' AND c.relkind='S' ORDER BY 1;
SELECT 'stdref_reader' AS role, count(*) FILTER (WHERE has_table_privilege('stdref_reader', c.oid,'SELECT')) sel_tables_in_ref FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='ref' AND c.relkind='r';
SELECT has_schema_privilege('std_app','public','CREATE') app_create_public, has_schema_privilege('std_app','ref','CREATE') app_create_ref;
SQL
adm stdwork <<'SQL'
SELECT n.nspname||'.'||c.relname AS tbl,
  has_table_privilege('std_app', c.oid,'SELECT') s, has_table_privilege('std_app', c.oid,'INSERT') i,
  has_table_privilege('std_app', c.oid,'UPDATE') u, has_table_privilege('std_app', c.oid,'DELETE') d,
  has_table_privilege('std_app', c.oid,'TRUNCATE') t, has_table_privilege('std_app', c.oid,'TRIGGER') trg,
  has_table_privilege('std_app', c.oid,'REFERENCES') r
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname IN ('work','public') AND c.relkind IN ('r','p') ORDER BY 1;
SELECT a.attname, has_column_privilege('std_app','work.decision_event',a.attname,'UPDATE') col_update FROM pg_attribute a WHERE a.attrelid='work.decision_event'::regclass AND a.attnum>0 AND NOT a.attisdropped;
SELECT tgname, tgenabled, pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid='work.decision_event'::regclass AND NOT tgisinternal;
SELECT relname, relrowsecurity FROM pg_class WHERE relname='decision_event';
SQL
