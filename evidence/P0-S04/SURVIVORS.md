# P0-S04 surviving mutants in core modules (03 §6)

Module `src/standard/db/migrate.py`. Each survivor below changes the text of the code, not its behaviour (an equivalent mutant), so no test can tell it from the original.

| Mutant | Change | Why it is equivalent |
|---|---|---|
| standard.db.migrate.x_applied__mutmut_3 | `SELECT to_regclass(...)` becomes lower case | SQL keywords are case-insensitive |
| standard.db.migrate.x_applied__mutmut_4 | the same query in upper case, including the quoted name | `to_regclass` folds an unquoted name to lower case, so `PUBLIC.SCHEMA_MIGRATIONS` names the same table |
| standard.db.migrate.x_applied__mutmut_9 | `SELECT version, sha256 FROM ...` becomes lower case | SQL keywords are case-insensitive |
| standard.db.migrate.x_applied__mutmut_10 | the same query in upper case | unquoted names fold to lower case |
| standard.db.migrate.x_migrate__mutmut_27 | `split("\n", 1)[0]` becomes `split("\n")[0]` | the first element is the same for any limit |
| standard.db.migrate.x_migrate__mutmut_30 | `split("\n", 1)[0]` becomes `split("\n", 2)[0]` | the first element is the same for any limit above 0 |
| standard.db.migrate.x_status__mutmut_7 | `autocommit=True` becomes `None` | `status` runs one read query and closes the connection; with or without a transaction block it returns the same rows |
| standard.db.migrate.x_status__mutmut_9 | the `autocommit` argument is removed | same as above |
| standard.db.migrate.x_status__mutmut_10 | `autocommit=True` becomes `False` | same as above |
