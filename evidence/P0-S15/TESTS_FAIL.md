# P0-S15 tests fail before the implementation (L3)

Run on the server clone, before any `public_api` SQL exists: `pytest tests/contract/p0_s15`, 4 failed.
The generated world and the outbox part of T02 ran without error; each test stops at the first read
of the missing schema.

| Test | Failure |
|---|---|
| T01 | `psycopg.errors.UndefinedTable: relation "public_api.entity" does not exist` |
| T02 | `psycopg.errors.UndefinedTable: relation "public_api.redirect" does not exist` (after both merge events applied) |
| T03 | `psycopg.errors.UndefinedTable: relation "public_api.redirect" does not exist` |
| T04 | `psycopg.errors.UndefinedTable: relation "public_api.contract_version" does not exist` |
