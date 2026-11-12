-- P1-S04 (20-phase-1.md), lead decision of 2026-11-12: `std actions suggest` records the action
-- `action.suggest`; a suggested `work.column_action` row points at that event (event_id is NOT
-- NULL and the plan names no other event for a suggestion). A new file with the next free number:
-- applied migrations are checksummed and stay as they were (decision #179).
INSERT INTO work.action_type VALUES ('action.suggest', false);
