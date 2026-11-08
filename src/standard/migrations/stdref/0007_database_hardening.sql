-- Red team round 2 and 3 (P0-S15): F5/N5, N4, N2, N3. Idempotent, so it can be run again.
-- F5/N5: PUBLIC may connect to every database by default; docker/refdb/init revokes it only on a
-- new data dir. Revoke it on every database of the server (`std`, postgres, template1, ...), so a
-- reader cannot create large objects, temp tables or advisory locks outside stdref. The roles that
-- need this database get an explicit grant. std_admin is a superuser and needs none.
DO $$
DECLARE d name;
BEGIN
  FOR d IN SELECT datname FROM pg_database LOOP
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', d);
  END LOOP;
  EXECUTE format('GRANT CONNECT, TEMPORARY ON DATABASE %I TO std_app', current_database());
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO stdref_reader', current_database());
END $$;

-- N4: 0005 creates std_api_owner only if it does not exist; a role made earlier with LOGIN would
-- be reused as it is. The function owner must never be able to log in.
ALTER ROLE std_api_owner NOLOGIN;

-- N2, N3: bound what the reader can do to the server. An open transaction holds ACCESS SHARE locks
-- that block `std db migrate`; a sort or a large query can fill the disk or the connection slots.
ALTER ROLE stdref_reader SET idle_in_transaction_session_timeout = '60s';
ALTER ROLE stdref_reader SET temp_file_limit = '1GB';
ALTER ROLE stdref_reader CONNECTION LIMIT 20;
