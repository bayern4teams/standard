\set VERBOSITY terse
\echo A1 plain TRUNCATE work.write_history_key as std_admin
BEGIN;
TRUNCATE work.write_history_key;
ROLLBACK;
\echo A2 TRUNCATE work.write_batch CASCADE (cascades into write_history)
BEGIN;
TRUNCATE work.write_batch CASCADE;
ROLLBACK;
\echo A3 TRUNCATE work.source_binding CASCADE
BEGIN;
TRUNCATE work.source_binding CASCADE;
ROLLBACK;
\echo A4 TRUNCATE work.action_type CASCADE
BEGIN;
TRUNCATE work.action_type CASCADE;
ROLLBACK;
\echo A5 TRUNCATE sibling tables audit_item, review_item (not named append-only by the plan)
BEGIN;
TRUNCATE work.audit_item;
ROLLBACK;
BEGIN;
TRUNCATE work.review_item;
ROLLBACK;
\echo A6 superuser bypass: DISABLE TRIGGER, then TRUNCATE suggestion
BEGIN;
ALTER TABLE work.suggestion DISABLE TRIGGER suggestion_no_truncate;
TRUNCATE work.suggestion;
ROLLBACK;
\echo A7 superuser bypass: session_replication_role = replica, TRUNCATE decision_event CASCADE
BEGIN;
SET LOCAL session_replication_role = replica;
TRUNCATE work.decision_event CASCADE;
ROLLBACK;
\echo A8 re-run migration 0017 on a database that has the triggers
\i /dev/null
