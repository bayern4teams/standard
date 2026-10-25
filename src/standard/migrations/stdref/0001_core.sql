CREATE SCHEMA ref;

CREATE TABLE ref.authority (
  authority_id   smallint PRIMARY KEY,
  code           text NOT NULL UNIQUE,
  name           text NOT NULL,
  license        text NOT NULL,
  attribution    text NOT NULL
);

CREATE TYPE ref.release_status AS ENUM ('staged','validated','active','superseded','rejected');

CREATE TABLE ref.authority_release (
  release_id     int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  authority_id   smallint NOT NULL REFERENCES ref.authority,
  version        text NOT NULL,
  published_on   date,
  retrieved_at   timestamptz NOT NULL,
  local_path     text NOT NULL,
  sha256         text NOT NULL,            -- sha256 of the release's SHA256SUMS file
  status         ref.release_status NOT NULL,
  counts         jsonb NOT NULL DEFAULT '{}'::jsonb,
  UNIQUE (authority_id, version)
);
CREATE UNIQUE INDEX authority_release_one_active ON ref.authority_release (authority_id) WHERE status = 'active';

CREATE TABLE ref.external_concept (
  concept_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  authority_id   smallint NOT NULL REFERENCES ref.authority,
  external_id    text NOT NULL,
  concept_type   text NOT NULL,
  status         text NOT NULL CHECK (status IN ('active','deprecated','removed')),
  replaced_by    bigint REFERENCES ref.external_concept,
  UNIQUE (authority_id, external_id)
);

CREATE TABLE ref.external_concept_version (
  concept_id     bigint NOT NULL REFERENCES ref.external_concept,
  release_id     int NOT NULL REFERENCES ref.authority_release,
  content        jsonb NOT NULL,           -- ConceptRecord (P0-S07)
  content_hash   text NOT NULL,            -- sha256 of canonical JSON (sorted keys, no spaces)
  PRIMARY KEY (concept_id, release_id)
);

CREATE TABLE ref.concept_crosswalk (
  crosswalk_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_code      text NOT NULL,          -- e.g. esco_onet, isic4_isic5, nace2_isic4, naics2022_naics2017, naics2017_isic4, cip2020_soc2018
  from_concept     bigint NOT NULL REFERENCES ref.external_concept,
  to_concept       bigint NOT NULL REFERENCES ref.external_concept,
  match_type       text CHECK (match_type IN ('exact','value_narrower','value_broader','related')),  -- NULL when the source states no type
  source_release_id int NOT NULL REFERENCES ref.authority_release,
  UNIQUE (source_code, from_concept, to_concept, source_release_id)
);

CREATE TABLE ref.entity_type (
  code           text PRIMARY KEY,
  uses_vectors   boolean NOT NULL           -- D32 / #89
);
INSERT INTO ref.entity_type VALUES
 ('skill',true),('occupation',true),('job_title',true),('field_of_study',true),('industry',true),
 ('technology',true),('organization',false),('location',false),('country',false),('language',false),
 ('seniority',false),('job_function',false);

CREATE SEQUENCE ref.entity_id_seq AS bigint START 1 NO CYCLE;   -- never reset, never reused (D33)

CREATE TABLE ref.entity (
  entity_id        bigint PRIMARY KEY,                -- from ref.entity_id_seq, allocated by the outbox writer (P0-S05)
  entity_type      text NOT NULL REFERENCES ref.entity_type,
  subtype          text,
  status           text NOT NULL CHECK (status IN ('proposed','active','rejected','merged','split','deprecated')),
  version          int NOT NULL DEFAULT 1,
  seed_concept_id  bigint UNIQUE REFERENCES ref.external_concept,
  created_event_id bigint NOT NULL,                   -- stdwork.work.decision_event (no cross-DB FK, D20a)
  created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ref.entity_name (
  name_id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  entity_id         bigint NOT NULL REFERENCES ref.entity,
  entity_type       text NOT NULL,                    -- copy of entity.entity_type (never changes) for the tier-0 index
  name              text NOT NULL,
  norm_name         text NOT NULL,
  lang              text,                             -- BCP-47 / ISO 639 code as given by the source; NULL if unknown
  name_type         text NOT NULL CHECK (name_type IN ('legal','common','short','full','former','alias','abbreviation','code')),
  source_kind       text NOT NULL,                    -- source-specific kind, e.g. esco_alt, gleif_TRADING_OR_OPERATING_NAME
  trusted           boolean NOT NULL,                 -- #115 / #125
  scope_binding_id  bigint,                           -- NULL = global (#12, #120)
  scope_context     jsonb,
  source_concept_id bigint REFERENCES ref.external_concept,
  source_release_id int REFERENCES ref.authority_release,
  event_id          bigint,
  valid_from        timestamptz NOT NULL DEFAULT now(),
  valid_to          timestamptz,
  CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE INDEX entity_name_tier0 ON ref.entity_name (entity_type, norm_name) WHERE valid_to IS NULL;
CREATE INDEX entity_name_entity ON ref.entity_name (entity_id);
CREATE INDEX entity_name_trgm ON ref.entity_name USING gin (norm_name gin_trgm_ops) WHERE valid_to IS NULL;

CREATE TABLE ref.entity_external_map (
  entity_id      bigint NOT NULL REFERENCES ref.entity,
  concept_id     bigint NOT NULL REFERENCES ref.external_concept,
  match_type     text NOT NULL CHECK (match_type IN ('exact','value_narrower','value_broader','related')),
  via            text NOT NULL,          -- 'seed' | 'crosswalk:<source_code>' | 'chain:<a>+<b>…' | 'review'
  event_id       bigint NOT NULL,
  valid_from     timestamptz NOT NULL DEFAULT now(),
  valid_to       timestamptz
);
CREATE UNIQUE INDEX entity_external_map_current ON ref.entity_external_map (concept_id) WHERE valid_to IS NULL AND match_type = 'exact';

CREATE TABLE ref.entity_relation (
  relation_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  subject_id        bigint NOT NULL REFERENCES ref.entity,
  relation_type     text NOT NULL CHECK (relation_type IN
                     ('parent','crosswalk','skill_technology','title_occupation','title_seniority','title_function','major_occupation')),
  object_id         bigint NOT NULL REFERENCES ref.entity,
  match_type        text CHECK (match_type IN ('exact','value_narrower','value_broader','related')),
  source_code       text,                -- crosswalk or hierarchy source
  source_release_id int REFERENCES ref.authority_release,
  event_id          bigint NOT NULL,
  valid_from        timestamptz NOT NULL DEFAULT now(),
  valid_to          timestamptz,
  CHECK (subject_id <> object_id)
);
CREATE INDEX entity_relation_subject ON ref.entity_relation (subject_id) WHERE valid_to IS NULL;
CREATE INDEX entity_relation_object ON ref.entity_relation (object_id) WHERE valid_to IS NULL;

CREATE TABLE ref.entity_attribute (           -- facts used by tier-0 rules: country, domain, identifiers
  entity_id   bigint NOT NULL REFERENCES ref.entity,
  key         text NOT NULL CHECK (key IN ('country','domain','lei','ror','geonames_id','admin1','feature_code','iso_alpha2','iso_alpha3','iso639_3')),
  value       text NOT NULL,
  source_concept_id bigint REFERENCES ref.external_concept,
  valid_from  timestamptz NOT NULL DEFAULT now(),
  valid_to    timestamptz
);
CREATE INDEX entity_attribute_lookup ON ref.entity_attribute (key, value) WHERE valid_to IS NULL;
CREATE INDEX entity_attribute_entity ON ref.entity_attribute (entity_id) WHERE valid_to IS NULL;

CREATE TABLE ref.entity_redirect (
  old_entity_id  bigint PRIMARY KEY REFERENCES ref.entity,
  new_entity_id  bigint NOT NULL REFERENCES ref.entity,
  event_id       bigint NOT NULL,
  at             timestamptz NOT NULL DEFAULT now(),
  CHECK (old_entity_id <> new_entity_id)
);

CREATE TABLE ref.entity_split (
  old_entity_id  bigint NOT NULL REFERENCES ref.entity,
  new_entity_id  bigint NOT NULL REFERENCES ref.entity,
  event_id       bigint NOT NULL,
  PRIMARY KEY (old_entity_id, new_entity_id)
);

CREATE TABLE ref.applied_event (              -- outbox idempotency (D20a)
  event_id    bigint PRIMARY KEY,
  applied_at  timestamptz NOT NULL DEFAULT now(),
  result      jsonb NOT NULL DEFAULT '{}'::jsonb
);

GRANT USAGE ON SCHEMA ref TO std_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA ref TO std_app;
GRANT USAGE ON SEQUENCE ref.entity_id_seq TO std_app;
REVOKE DELETE, TRUNCATE ON ALL TABLES IN SCHEMA ref FROM std_app;
