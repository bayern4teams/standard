-- P3-S05 (40-phase-3.md, owner decision 14 of 2026-11-18, #286): loading a GLEIF `MERGED`
-- record with a successor suggests a merge for review instead of merging. The suggestion carries
-- a new reason value, so the CHECK of `work.merge_suggestion` (0003) gains it; the suggestion
-- path otherwise is unchanged. 0020 is taken by the vocabulary step of the same batch.
ALTER TABLE work.merge_suggestion DROP CONSTRAINT merge_suggestion_reason_check;
ALTER TABLE work.merge_suggestion ADD CONSTRAINT merge_suggestion_reason_check
  CHECK (reason IN ('wikidata_shared_item','identical_trusted_name','gleif_merged_successor'));
