-- P0-S15-Q (3), lead default (HANDOFF): P0-S15 gave `public_api` to stdref_reader only. Phase 1
-- reads its views and calls public_api.resolve as std_app, so std_app gets USAGE on the schema,
-- SELECT on its views and EXECUTE on resolve (0005 revoked EXECUTE from PUBLIC). Views added by a
-- later public_api version grant their own SELECT, as 0005 does for the reader.
GRANT USAGE ON SCHEMA public_api TO std_app;
GRANT SELECT ON ALL TABLES IN SCHEMA public_api TO std_app;
GRANT EXECUTE ON FUNCTION public_api.resolve(bigint) TO std_app;
