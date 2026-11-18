\pset pager off
\echo == tables: owner, std_app privileges, trigger events
SELECT c.relname, pg_get_userbyid(c.relowner) AS owner,
  has_table_privilege('std_app', c.oid, 'UPDATE') AS app_upd,
  has_table_privilege('std_app', c.oid, 'DELETE') AS app_del,
  has_table_privilege('std_app', c.oid, 'TRUNCATE') AS app_trunc,
  (SELECT string_agg(DISTINCT CASE WHEN t.tgtype & 32 = 32 THEN 'TRUNC' END
     || CASE WHEN t.tgtype & 8 = 8 THEN ' DEL' ELSE '' END || CASE WHEN t.tgtype & 16 = 16 THEN ' UPD' ELSE '' END, ',')
   FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal) AS trig_summary
FROM pg_class c WHERE c.relnamespace='work'::regnamespace AND c.relkind='r' ORDER BY 1;
\echo == trigger list
SELECT tgrelid::regclass, tgname, pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal AND tgfoid='work.forbid_change'::regproc ORDER BY 1,2;
\echo == roles
SELECT rolname, rolsuper, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname IN ('std_app','std_admin');
SELECT m.roleid::regrole, m.member::regrole FROM pg_auth_members m;
\echo == function owner/security
SELECT proname, pg_get_userbyid(proowner), prosecdef, proacl FROM pg_proc WHERE pronamespace='work'::regnamespace;
\echo == schema privs
SELECT has_schema_privilege('std_app','work','CREATE') AS create_in_work, has_database_privilege('std_app','stdwork','CREATE') AS db_create;
