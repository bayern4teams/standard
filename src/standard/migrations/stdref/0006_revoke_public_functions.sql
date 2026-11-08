-- Red team F2 and F3 (P0-S15): any role could create large objects (fills the disk) and take
-- advisory locks (blocks `std db migrate`, which holds pg_advisory_lock(hashtext('std.migrate'))
-- on this database). Both are open to PUBLIC by default. They are closed here for everyone but
-- the superuser std_admin, which runs migrations and loads. No other std role uses them in stdref:
-- the events applier takes its advisory lock in stdwork. A role that needs one later gets an
-- explicit GRANT EXECUTE in its own migration.
DO $$
DECLARE f regprocedure;
BEGIN
  FOR f IN SELECT p.oid::regprocedure FROM pg_proc p
    WHERE p.pronamespace = 'pg_catalog'::regnamespace
      AND (p.proname IN ('lo_create', 'lo_creat', 'lo_from_bytea', 'lo_import', 'lo_put', 'lowrite',
                         'lo_open', 'lo_unlink', 'lo_truncate', 'lo_truncate64')
           OR p.proname ~ '^pg_(try_)?advisory_')
  LOOP
    EXECUTE format('REVOKE EXECUTE ON FUNCTION %s FROM PUBLIC', f);
  END LOOP;
END $$;
