-- work.action_type defines which actions D35 records; its rows come only from migrations
-- (decision #179, red team RT-PRIV-02). A new file: 0001_core.sql is checksummed and stays as it was.
REVOKE INSERT, UPDATE ON work.action_type FROM std_app;
