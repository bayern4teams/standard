# Handoff 04 (DBA): User-facing search on the reference database

For the DBA. The standardization app does **not** build user-facing search (decision-log #90).

## Read first
`docs/search-architecture.md` (task S5 = §1–§11), `docs/design.md` D13–D15, D20–D20b, D32, `docs/reference-data-setup.md` §2.1.

## Facts the design already fixes
- Source rows carry `<col>_std_id` / `<col>_std_status`: physical columns in PostgreSQL, ALIAS columns in ClickHouse; arrays for multi-value cells.
- Names, languages, hierarchy and redirects live in the `stdref` database. Other projects read `stdref` only through a read-only role and stable public views.
- Recommended v1 engine: PostgreSQL `pg_trgm` + `unaccent` + FTS. No separate search engine until measurements require one.

## Open questions for the DBA (answer before implementing)
1. Query rate and latency targets for typeahead and for search?
2. Which source tables/columns must be searchable first?
3. ClickHouse: is the "reverse lookup" (filter the raw column) acceptable, or must ID columns be physically stored for search?
4. Who owns the read-only role and the public-view contract for `stdref`?
