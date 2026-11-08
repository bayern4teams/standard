-- ISO 20275 entity legal forms (GLEIF ELF code list, 10-phase-0.md P0-S09). Reference data for
-- organization-name normalization, not entities. One row per data row of the release file (the
-- list repeats an ELF code per language). std_app inserts at release activation and never changes
-- a row; a source column that is empty is NULL.
CREATE TABLE ref.legal_form (
    release_id    int  NOT NULL REFERENCES ref.authority_release,
    row_no        int  NOT NULL,           -- position in the release file
    elf_code      text NOT NULL,
    country       text,                    -- ISO 3166-1 code
    lang          text,                    -- ISO 639-1 code
    local_name    text,
    translit_name text,
    abbreviations text[],                  -- local and transliterated abbreviations, merged
    status        text NOT NULL CHECK (status IN ('active', 'inactive')),
    PRIMARY KEY (release_id, row_no)
);
GRANT SELECT, INSERT ON ref.legal_form TO std_app;
