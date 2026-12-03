-- Owner decisions #284 (items 2-3) and #285 (items 8 and 11), batched into one migration as
-- #285 (11) directs ("as few migrations as the numbering rules allow"). Closes red-team findings
-- F1/F2 of evidence/P1-S01/REDTEAM.md and F1 of evidence/P3-S10/REDTEAM.md. No production data
-- exists yet (tests use throwaway databases), so the DDL validates nothing it could trip over.

-- #284 (2) / P1-S01 F1: a closed mapping can never end before it starts (time-travel reads would
-- match zero or two rows). NULL valid_to = the current row, equal = the boundary >= allows.
ALTER TABLE work.value_mapping
  ADD CONSTRAINT value_mapping_valid_to_check CHECK (valid_to IS NULL OR valid_to >= valid_from);

-- #284 (3) / P1-S01 F2 (mechanism from REDTEAM.md F2's Fix line): UNIQUE (value_id, binding_id)
-- on observed_value (value_id alone is already the PK, so this adds no new restriction) plus a
-- composite FK, so a raw_variant must point at a value of its OWN binding.
ALTER TABLE work.observed_value
  ADD CONSTRAINT observed_value_id_binding_unique UNIQUE (value_id, binding_id);
ALTER TABLE work.raw_variant
  ADD CONSTRAINT raw_variant_value_binding_fkey
  FOREIGN KEY (value_id, binding_id) REFERENCES work.observed_value (value_id, binding_id);

-- #284 (3) / P1-S01 F2: raw_cell.part_value_ids (a bigint[], so no FK is possible) may only hold
-- real observed_value ids; the empty array on an unclear split (0003 text) stays accepted.
CREATE FUNCTION work.raw_cell_parts_exist() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  part_id bigint;
BEGIN
  FOREACH part_id IN ARRAY NEW.part_value_ids LOOP
    IF NOT EXISTS (SELECT 1 FROM work.observed_value WHERE value_id = part_id) THEN
      RAISE EXCEPTION 'raw_cell: part_value_ids contains nonexistent observed_value %', part_id;
    END IF;
  END LOOP;
  RETURN NEW;
END $$;
CREATE TRIGGER raw_cell_parts_exist BEFORE INSERT OR UPDATE ON work.raw_cell
  FOR EACH ROW EXECUTE FUNCTION work.raw_cell_parts_exist();

-- #285 (8) / P3-S10 F1: write_history_key was the record table 0017 left out of the
-- TRUNCATE-blocking trigger; same mechanism as the 0017 record tables.
CREATE TRIGGER write_history_key_no_truncate BEFORE TRUNCATE ON work.write_history_key
  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();

-- #285 (11) / P2-S01: trgm_threshold feeds pg_trgm.similarity_threshold, defined on 0..1
-- (BETWEEN is inclusive); NULL = the pg_trgm default, as the 0011 column comment says.
ALTER TABLE work.match_policy_version
  ADD CONSTRAINT match_policy_version_trgm_threshold_check CHECK (trgm_threshold BETWEEN 0 AND 1);
