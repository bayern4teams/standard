-- The lookup tables get their rows only from migrations (decision #179, red team RT-PRIV-02):
-- app code reads them but cannot add or change a row. Applied migrations are checksummed, so this
-- is a new file and 0001_core.sql stays as it was.
REVOKE INSERT, UPDATE ON ref.entity_type, ref.authority FROM std_app;
