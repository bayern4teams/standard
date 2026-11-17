-- P3-S02 (40-phase-3.md): the diff of a staged release against the active one (D23, #17). One row
-- per concept that was added, removed or changed; `same` is the absence of a row. `detail` is
-- `{"release_id": N}` for an added or removed concept, and the field-level diff of a changed one
-- (release/diff.py::compare). The plan names this file 0007_release_diff.sql; 0007 to 0009 were
-- taken by later steps, so it is the next free number. std_app writes it and never deletes a row
-- (a diff run again clears its rows with the admin role).
CREATE TABLE ref.release_diff (
  release_id  int  NOT NULL REFERENCES ref.authority_release,
  external_id text NOT NULL,
  change      text NOT NULL CHECK (change IN ('added','removed','changed','same')),
  detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
  PRIMARY KEY (release_id, external_id)
);
GRANT SELECT, INSERT, UPDATE ON ref.release_diff TO std_app;
