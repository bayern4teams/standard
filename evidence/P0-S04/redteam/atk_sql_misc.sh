#!/bin/bash
C=$1
adm() { docker exec -i "$C" psql -U std_admin -d "$1" -X -v ON_ERROR_STOP=0 -P pager=off; }
app() { docker exec -i -e PGPASSWORD=rtapp "$C" psql -h 127.0.0.1 -U std_app -d "$1" -X -v ON_ERROR_STOP=0 -P pager=off; }
echo "### one active release per authority (as std_app, rolled back)"
app stdref <<'SQL'
BEGIN;
INSERT INTO ref.authority VALUES (900,'rt_a','A','l','a'),(901,'rt_b','B','l','b');
INSERT INTO ref.authority_release (authority_id,version,retrieved_at,local_path,sha256,status) VALUES (900,'v1',now(),'p','h','active');
SAVEPOINT s1;
INSERT INTO ref.authority_release (authority_id,version,retrieved_at,local_path,sha256,status) VALUES (900,'v2',now(),'p','h','active');
ROLLBACK TO s1;
-- other authority may have its own active release
INSERT INTO ref.authority_release (authority_id,version,retrieved_at,local_path,sha256,status) VALUES (901,'v1',now(),'p','h','active');
-- superseded and staged rows coexist with an active one
INSERT INTO ref.authority_release (authority_id,version,retrieved_at,local_path,sha256,status) VALUES (900,'v0',now(),'p','h','superseded'),(900,'v3',now(),'p','h','staged'),(900,'v4',now(),'p','h','staged');
-- promoting a staged one to active while another is active
SAVEPOINT s2;
UPDATE ref.authority_release SET status='active' WHERE authority_id=900 AND version='v3';
ROLLBACK TO s2;
-- atomic swap: supersede old, activate new in one statement
UPDATE ref.authority_release SET status = CASE version WHEN 'v1' THEN 'superseded'::ref.release_status ELSE 'active'::ref.release_status END WHERE authority_id=900 AND version IN ('v1','v3');
SELECT authority_id, version, status FROM ref.authority_release ORDER BY 1,2;
ROLLBACK;
SQL
echo "### duplicate (authority_id,version) is a different constraint"
app stdref <<'SQL'
BEGIN;
INSERT INTO ref.authority VALUES (902,'rt_c','C','l','c');
INSERT INTO ref.authority_release (authority_id,version,retrieved_at,local_path,sha256,status) VALUES (902,'v1',now(),'p','h','staged');
INSERT INTO ref.authority_release (authority_id,version,retrieved_at,local_path,sha256,status) VALUES (902,'v1',now(),'p','h','staged');
ROLLBACK;
SQL
echo "### concurrent activation of two staged releases of one authority (two sessions)"
adm stdref <<'SQL'
INSERT INTO ref.authority VALUES (903,'rt_d','D','l','d');
INSERT INTO ref.authority_release (authority_id,version,retrieved_at,local_path,sha256,status) VALUES (903,'v1',now(),'p','h','staged'),(903,'v2',now(),'p','h','staged');
SQL
( echo "BEGIN; UPDATE ref.authority_release SET status='active' WHERE authority_id=903 AND version='v1'; SELECT pg_sleep(3); COMMIT;" | adm stdref > /tmp/rt_c1.txt 2>&1 ) &
sleep 1
echo "UPDATE ref.authority_release SET status='active' WHERE authority_id=903 AND version='v2';" | adm stdref > /tmp/rt_c2.txt 2>&1
wait
cat /tmp/rt_c1.txt /tmp/rt_c2.txt
adm stdref <<'SQL'
SELECT version,status FROM ref.authority_release WHERE authority_id=903 ORDER BY 1;
DELETE FROM ref.authority_release WHERE authority_id=903; DELETE FROM ref.authority WHERE authority_id=903;
SQL
echo "### std_app INSERT into identity tables without sequence privilege (rolled back)"
app stdref <<'SQL'
BEGIN;
INSERT INTO ref.entity_type VALUES ('rt_t',false);
INSERT INTO ref.entity (entity_id, entity_type, status, created_event_id) VALUES (nextval('ref.entity_id_seq'),'rt_t','active',1);
INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, source_kind, trusted) SELECT entity_id,'rt_t','n','n','legal','k',true FROM ref.entity;
SELECT name_id FROM ref.entity_name;
SELECT currval('ref.entity_id_seq');
ROLLBACK;
SQL
echo "### vocabulary tables writable by std_app (rolled back)"
app stdwork <<'SQL'
BEGIN;
INSERT INTO work.action_type VALUES ('rt.new_action', false);
INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) VALUES ('rt','agent','rt.new_action','x','y');
UPDATE work.action_type SET applies_to_ref = NOT applies_to_ref WHERE code='alias.add';
SELECT code, applies_to_ref FROM work.action_type WHERE code IN ('alias.add','rt.new_action');
ROLLBACK;
SQL
echo "### superuser bypass of the trigger (LIMIT: deliberately hostile), rolled back"
adm stdwork <<'SQL'
BEGIN;
SET LOCAL session_replication_role = replica;
UPDATE work.decision_event SET reason='tampered';
SELECT reason FROM work.decision_event;
ROLLBACK;
BEGIN;
ALTER TABLE work.decision_event DISABLE TRIGGER decision_event_no_update;
DELETE FROM work.decision_event;
SELECT count(*) FROM work.decision_event;
ROLLBACK;
SELECT count(*) AS events_after FROM work.decision_event;
SQL
