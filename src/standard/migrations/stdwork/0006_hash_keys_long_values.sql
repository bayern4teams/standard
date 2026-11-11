-- P1-S02 defect (owner decision of 2026-11-11): a value longer than a btree key (2,704 bytes) made
-- the unique keys of 0004 fail, so one long cell stopped a whole run. The keys now hold the
-- SHA-256 of the long column, not the column. A new file with the next free number: applied
-- migrations are checksummed and stay as they were (decision #179). No row is changed.

-- sha256() takes bytea, and convert_to() is only STABLE (a default conversion can be replaced), so
-- an index cannot use it directly. To UTF8 with a fixed name it is the same bytes for the same
-- text in this database, which is what IMMUTABLE promises here.
CREATE FUNCTION work.text_sha256(v text) RETURNS bytea
  LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
  AS $$ SELECT pg_catalog.sha256(pg_catalog.convert_to(v, 'UTF8')) $$;

ALTER TABLE work.observed_value DROP CONSTRAINT observed_value_binding_id_norm_value_context_hash_key;
CREATE UNIQUE INDEX observed_value_key
  ON work.observed_value (binding_id, work.text_sha256(norm_value), context_hash);

-- A primary key cannot hold an expression: the unique index replaces it (the columns stay NOT NULL).
ALTER TABLE work.raw_variant DROP CONSTRAINT raw_variant_pkey;
CREATE UNIQUE INDEX raw_variant_key
  ON work.raw_variant (binding_id, work.text_sha256(raw_value), context_hash);

ALTER TABLE work.raw_cell DROP CONSTRAINT raw_cell_pkey;
CREATE UNIQUE INDEX raw_cell_key
  ON work.raw_cell (binding_id, work.text_sha256(raw_cell), context_hash);

-- Not unique, so a hash index is enough: it has no row size limit and `norm_value = ...` still uses it.
DROP INDEX work.candidate_rejection_lookup;
CREATE INDEX candidate_rejection_lookup ON work.candidate_rejection USING hash (norm_value);
