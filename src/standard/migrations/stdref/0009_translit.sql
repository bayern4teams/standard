-- P2-S03: the ASCII key of every name (`standard.norm.translit_key`), so that tier 1 can find a
-- Latin spelling of a name stored in another script. anyascii exists only in Python, so the column
-- is filled by seeding (`standard.refdata.seed.write_names`) and, for names seeded before this
-- migration, by `std refdata seed --backfill-translit`. std_app already has SELECT, INSERT and
-- UPDATE on the table (0001), which covers the new column.
ALTER TABLE ref.entity_name ADD COLUMN translit_name text;
CREATE INDEX entity_name_translit_trgm ON ref.entity_name USING gin (translit_name gin_trgm_ops) WHERE valid_to IS NULL;
