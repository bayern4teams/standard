-- Public contract v1 of stdref (design.md D20b, 10-phase-0.md P0-S15). Other projects read stdref
-- only through these views, as the role stdref_reader. Never edit this file after release: a
-- change is a new v2.sql. The migration stdref/0005_public_api_v1.sql is a byte-identical copy.
-- resolve is SECURITY DEFINER because stdref_reader has no right on schema ref: run as the caller,
-- its read of ref.entity_redirect is denied (measured on the plan's text, P0-S15 progress.md). Its
-- owner is the NOLOGIN role std_api_owner with SELECT on ref.entity_redirect only (red team F4), so
-- the function runs with no more power than its body needs. The search_path is fixed so a caller
-- cannot redirect the function's names; the body names only ref.entity_redirect and pg_catalog
-- operators. The three filtering views are security_barrier (red team F1): without it the reader's
-- qualifier runs below the view's filter, and a cast error prints rows the view hides.
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'std_api_owner') THEN
    CREATE ROLE std_api_owner NOLOGIN;
  END IF;
END $$;
GRANT USAGE ON SCHEMA ref TO std_api_owner;
GRANT SELECT ON ref.entity_redirect TO std_api_owner;
CREATE SCHEMA public_api;
CREATE FUNCTION public_api.resolve(id bigint) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
  WITH RECURSIVE r(eid, depth) AS (SELECT id, 0 UNION ALL
    SELECT d.new_entity_id, r.depth + 1 FROM r JOIN ref.entity_redirect d ON d.old_entity_id = r.eid WHERE r.depth < 100)
  SELECT eid FROM r ORDER BY depth DESC LIMIT 1 $$;
ALTER FUNCTION public_api.resolve(bigint) OWNER TO std_api_owner;
CREATE VIEW public_api.entity AS
  SELECT e.entity_id, public_api.resolve(e.entity_id) AS current_entity_id, e.entity_type, e.subtype, e.status, e.version
  FROM ref.entity e;
CREATE VIEW public_api.entity_name WITH (security_barrier) AS
  SELECT public_api.resolve(n.entity_id) AS entity_id, n.name, n.lang, n.name_type, n.trusted
  FROM ref.entity_name n WHERE n.valid_to IS NULL AND n.scope_binding_id IS NULL;
CREATE VIEW public_api.entity_relation WITH (security_barrier) AS
  SELECT public_api.resolve(subject_id) AS subject_id, relation_type, public_api.resolve(object_id) AS object_id, match_type
  FROM ref.entity_relation WHERE valid_to IS NULL;
CREATE VIEW public_api.external_id WITH (security_barrier) AS
  SELECT public_api.resolve(m.entity_id) AS entity_id, a.code AS authority, c.external_id, m.match_type
  FROM ref.entity_external_map m JOIN ref.external_concept c USING (concept_id) JOIN ref.authority a USING (authority_id)
  WHERE m.valid_to IS NULL;
CREATE VIEW public_api.redirect AS SELECT old_entity_id, public_api.resolve(old_entity_id) AS current_entity_id FROM ref.entity_redirect;
CREATE VIEW public_api.contract_version AS SELECT 1 AS major, 0 AS minor;
REVOKE ALL ON SCHEMA ref FROM stdref_reader;
GRANT USAGE ON SCHEMA public_api TO stdref_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public_api TO stdref_reader;
REVOKE ALL ON FUNCTION public_api.resolve(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public_api.resolve(bigint) TO stdref_reader;
