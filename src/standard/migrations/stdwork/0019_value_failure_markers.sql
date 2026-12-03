-- P1-S02 round 2 (owner decision #284 of 2026-12-03; RT-1/RT-2 of evidence/P1-S02/REDTEAM.md):
-- a value or cell that PostgreSQL or ClickHouse cannot store (a real NUL, a lone surrogate, an
-- untranslatable context) fails ONLY itself. The marker mechanism is the one recommended in the
-- OPEN ITEM of evidence/P1-S02/progress.md. No production data exists yet (tests use throwaway
-- databases), so the DDL validates nothing it could trip over. Applied once, checksummed like
-- every other file (db/migrate.py); like 0018 it needs no re-run guard of its own.

-- Whole-cell failures (an unstorable JSON part poisons the cell, RT-1): 'failed' beside
-- 'ok'/'unclear'. A 'failed' cell row has no parts, so the 0018 raw_cell_parts_exist trigger
-- keeps holding. The 0004 CHECK keeps its auto-name through DROP+ADD.
ALTER TABLE work.raw_cell DROP CONSTRAINT raw_cell_split_status_check;
ALTER TABLE work.raw_cell ADD CONSTRAINT raw_cell_split_status_check
  CHECK (split_status IN ('ok','unclear','failed'));

-- Value- and context-level failures (the RT-2 NUL value and NUL context): the raw_variant of a
-- spelling that could not become a decision unit is marked, not dropped. value_id stays NOT NULL
-- and keeps the 0018 composite FK: a failed row points at a placeholder observed_value whose
-- columns hold the JSON spelling of the unstorable text (the alternative, a nullable value_id,
-- fails the tests' "every raw_variant points at a value of its own binding" LEFT JOIN; the
-- placeholder keeps the 0018 rule exact — progress.md, round-2 choice 2).
ALTER TABLE work.raw_variant
  ADD COLUMN save_status text NOT NULL DEFAULT 'ok' CHECK (save_status IN ('ok','failed'));
