# Phase 0: foundations, reference data, profiling

Goal (design.md §4): Docker services, the `stdref` and `stdwork` schemas, release loaders for every source, canonical entities, and profiling of the input DBs.

Exit criteria (design.md §4, plus the profile measurements from handoff 05):

- **X0.1** All sources loaded with checksums.
- **X0.2** Profile per database: distinct counts, languages, invalid columns, multi-value columns.
- **X0.3** Name and vector-candidate counts per entity type, and the disk size of `stdref`.

Read first: [00-README.md](00-README.md), [02-stack-and-layout.md](02-stack-and-layout.md), [03-test-strategy.md](03-test-strategy.md).

## Step overview

| Step | Title | Depends on | Gate |
|---|---|---|---|
| P0-S01 | Repository bootstrap, test harness, guards, CI | — | — |
| P0-S02 | Docker services: refdb, argilla, libpostal | S01 | — |
| P0-S03 | Normalization and identifier quoting | S01 | — |
| P0-S04 | Migration runner and core schemas | S02 | — |
| P0-S05 | Decision events, append-only rules, outbox | S04 | — |
| P0-S06 | Source registry, fetch, manifest, manual registration | S04 | — |
| P0-S07 | Staging framework and classification loaders (ISCO, ISIC 4/5, NAICS, NACE, CIP, ISCED-F, ISCED 2011) | S05, S06 | NACE files (G-NACE) |
| P0-S08 | ESCO and O*NET loaders | S07 | ESCO download (G-ESCO) |
| P0-S09 | Organization loaders: GLEIF LEI and relationships, ELF, ROR | S07 | — |
| P0-S10 | GeoNames loader | S07 | — |
| P0-S11 | Technology, language and domain loaders: CPE, linguist, ISO 639-3, PSL | S07 | — |
| P0-S12 | Wikidata extract and vocabulary loader | S07 | vocabulary approved (G-VOCAB) for T05–T07 only |
| P0-S13 | Seeding: canonical entities, attach, links, trust | S08–S12 | — |
| P0-S14 | Merge suggestions (Wikidata, identical names) | S13 | — |
| P0-S15 | `public_api` views and the `stdref_reader` role | S13 | — |
| P0-S16 | Discovery and profiling of input databases | S04, S03 | — |
| P0-S17 | Phase-0 exit: full load, size report, read-only acceptance | all | input DB `.env` (G-SRC) |

Gates are described in [90-owner-actions.md](90-owner-actions.md).

---

## P0-S01: Repository bootstrap, test harness, guards, CI

**Branches:** `test/P0-S01`, `impl/P0-S01`.

This step is special: the test branch creates the locked test infrastructure itself. The impl branch creates the package skeleton.

### Test branch creates (all then locked)

- `tests/conftest.py`: the pending-step mechanism (03 §2), plus the markers `gpu`, `refdata`, `review`, `review_browser`, `libpostal`, `acceptance` and `full_verify` (#139). The fixtures start the pinned Ryuk (02 §1.2) bound to 127.0.0.1, with testcontainers' own reaper off (#142, #144).
- `tests/support/containers.py`: the fixtures in 03 §3. `refdb_loaded` is written here, but its first real use comes in P0-S13.
- `tests/support/evidence.py`: `save_sql(name, sql, rows)` and `save_json(name, obj)`, writing to `evidence/<step>/` (the step is taken from the test's folder).
- `tests/support/cli.py`: `run_std(args, env_file) -> CompletedProcess`. It runs `uv run std …` with a timeout of 3600 s and captures stdout and stderr; under mutmut it calls `standard.cli.main` in-process (03 §6, #143).
- `tests/support/gen.py`: seeded random generators.
  - `rand_name()` returns Unicode names in mixed scripts.
  - `hostile_identifier()` returns identifiers containing quotes, backticks, spaces, `;`, `--`, Unicode and 63/64-byte lengths.
  - `hostile_value()` returns values with quotes, NUL-free control characters, `<script>`, SQL fragments, 10 kB strings and RTL marks.
- `tests/pending.txt`: holds `P0-S01`.
- `scripts/guards/*` (03 §4, including the cloud mode and `check_cloud_deferred.py` of [60-cloud-run.md](60-cloud-run.md) §4–§5), `scripts/verify.sh` (03 §11, including `--cloud`), `scripts/mutation_gate.py` (03 §6).
- `.github/workflows/tests.yml` (03 §12).
- `tests/contract/p0_s01/` with the tests below.

### Impl branch creates

- `pyproject.toml`:
  - name `standard`, `requires-python = "==3.13.*"`
  - dependencies and the dev group exactly as in 02 §1.1, with the `review` extra for argilla
  - `[project.scripts] std = "standard.cli:main"`
  - `[tool.ruff]` with line length 100 and `select = ["E","F","I","B","UP","S","SIM"]`
  - `[tool.ruff.lint.per-file-ignores]` for `"tests/**"` and `"scripts/**"`: exactly `S101` (assert), `S603` and `S607` (subprocess), `S311` (seeded random), `S314` (parsing pytest's own JUnit XML). The line above carries `# C5: reason=test and script code, not shipped; approved=owner, 2026-10-21; review=2027-04-21` (#137)
  - `[tool.mypy]` with `strict = true`
  - `[tool.mutmut]` (03 §6)
- `uv.lock`: produced by `uv lock`.
- `src/standard/__init__.py`, `cli.py` with `main()` and argparse sub-command groups as in 02 §4. Unimplemented groups print "not implemented in this version" and exit 2. They are removed as steps implement them; this is the only allowed placeholder, and the C4 guard accepts it because it is a defined exit code, not a TODO.
- `config.py`: `Settings` (pydantic-settings) with every key in 02 §3.2.
  - It discovers `SRC_<NAME>_*` blocks.
  - It refuses a `.env` file with a mode other than 600.
  - Secrets are `SecretStr`.
- `.env.example`, matching 02 §3.2.
- `.gitignore` additions: `.env`, `docker/*/.env`, `.venv/`, `mutants/`, `.hypothesis/`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | **Given** a temporary `.env` with mode 644. **When** `std db status` runs. **Then** the exit code is not 0 and stderr contains `chmod 600`. |
| T02 | M | **Given** a `.env` with `SRC_A_KIND=postgres` and `SRC_B_KIND=clickhouse` blocks. **When** `Settings()` is loaded. **Then** `settings.sources` has keys `a` and `b` with the right kinds, and `repr(settings)` contains no password value. |
| T03 | M | **Given** a `.env` with `SRC_X_KIND=oracle`. **Then** loading fails with a message that lists `postgres, clickhouse`. |
| T04 | — | Guard self-test. **Given** a temporary git repo containing a file that imports `unittest.mock`. **When** `check_no_mocks.py` runs on it. **Then** the exit code is 1 and the output names the file and the line. Same for `monkeypatch` in a test file and for a `Fake*` class in `src/`. |
| T05 | — | Guard self-test: `check_sql_building.py` flags `cur.execute(f"select {x}")`, `cur.execute("…" + x)` and `cur.execute("…%s" % x)`, and accepts `cur.execute("select 1")` and `cur.execute(sql.SQL(…).format(…))`. |
| T06 | — | Guard self-test: `check_contract_untouched.sh` on a fake `impl/P9-S99` branch fails when a file under `tests/contract/` changes, and fails when `pending.txt` loses a line other than `P9-S99`. It passes when only `P9-S99` is removed and `src/` changes. |
| T07 | — | Guard self-test: `check_test_quality.py` flags a contract test without an assert, with `assert True`, and with `except: pass`. |
| T08 | — | Guard self-test: `check_skips.py` flags `@pytest.mark.skip` without a C5 comment and accepts one with a full C5 comment. |
| T09 | — | Mutation spike (03 §6). **Given** a tiny module `tests/support/mutation_probe.py` with `def add(a, b): return a + b`, and a test that opens a real PostgreSQL connection through the `src_pg` fixture (plain pinned PostgreSQL 16.15; `refdb` needs P0-S02 and P0-S04, #136) and asserts `add(2, 3) == 5`. **When** `mutation_gate.py --probe` runs. **Then** the mutants are killed and the run finishes without a hang (per-mutant timeout of 300 s). The `process_isolation` value that worked is recorded in `pyproject.toml`. If no documented value works, the step stops and the owner is asked. The test also asserts that `mutation_gate.py` clears earlier results in `mutants/` before a run, and that its reach check counts only the step's own contract tests (#147), and that the pytest run it starts has `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` and no registered plugin outside the list of 03 §11 (#148). |
| T10 | M | Secret leak test (#146). **Given** a `.env` with `SRC_A_PASSWORD=<random 24 chars>` and `STD_REF_URL=postgresql://u:<another random 24 chars>@127.0.0.1:<closed port>/db`. **When** `std db status` runs with `--verbose` and fails to connect. **Then** neither stdout nor stderr contains either password. The test also asserts that `tests/support/cli.py`'s child environment drops `BACKUP_DIR` and lower-case keys (#147). |
| T11 | full_verify | `scripts/verify.sh --no-gpu` exits 0 on this branch and writes `evidence/full/verify.json` with `skipped == 0`. |
| T12 | — | Guard self-test, cloud mode (#132). It also covers the #145 paths: an `IMPL` commit that adds a root `conftest.py`, a `sitecustomize.py`, or changes `[tool.pytest.ini_options]` fails; so does one that changes `[build-system]` or `[tool.uv]` in `pyproject.toml` (#148), `.githooks/post-commit` or `scripts/refresh_graphs.py` (#149). **Given** a temporary git repo with a base commit and then commits `TEST P9-S99:` (adds `tests/contract/p9_s99/test_x.py` and the `pending.txt` line), `IMPL P9-S99:` (changes `src/` and deletes that line), `REDTEAM P9-S99:` and `ACCEPT P9-S99:`. **When** `check_contract_untouched.sh --cloud <base>` runs. **Then** it exits 0. It exits 1, naming the commit, for each of these variants: an `IMPL` commit that changes `tests/contract/p9_s99/test_x.py`; a `TEST` commit that changes `src/`; a commit without an allowed prefix; a `LEAD:` commit that changes `src/`; any commit that changes `docs/implementation/10-phase-0.md` or `docs/decision-log.md`; a `WIP REDTEAM P9-S99:` commit that changes `src/` (#158); a `REDTEAM P9-S99:` commit that changes `evidence/P9-S99/verify.json` or `evidence/P9-S99/TESTS_FAIL.md` (#165). A `WIP REDTEAM P9-S99:` commit that changes only `evidence/P9-S99/REDTEAM.md` and `evidence/P9-S99/progress.md`, and a `TEST P9-S99:` commit that also changes `evidence/P9-S99/progress.md`, pass. `check_evidence.py --cloud <base>` exits 1 when the `ACCEPT P9-S99:` commit has no `evidence/P9-S99/REDTEAM.md`, and 0 when `TESTS_FAIL.md`, `verify.json` and a `REDTEAM.md` without a FAIL verdict exist, also when that report names `FAIL` in its legend, in prose and in an older round. It exits 1 when the latest round has a `FAIL` verdict cell, a `**Result:**` line with a FAIL count above 0, or no `**Result:**` line (#152). `check_contract_untouched.sh --cloud` with no `<base>` argument exits 2 within 10 s, with a message naming the missing base (#199). |
| T13 | — | Deferral check (#131). **Given** JUnit XML files written by the test: (a) one failure whose message contains `release esco/1.2.1 missing`; (b) one failure of test ID `P0-S12-T05`; (c) one failure with message `release isco/08 missing`; (d) one failure of `P0-S04-T01`. **When** `check_cloud_deferred.py` reads them. **Then** (a) and (b) alone exit 0 and are listed as deferred with their class; (c) and (d) each exit 1 and name the test. |
| T14 | — | Evidence redaction (#201). **Given** a run directory whose `secrets.txt` holds a random 24-character value, and a `pytest.log` and `junit.xml` that contain it. **When** `verify.sh` writes the evidence of a step. **Then** neither `evidence/<step>/logs/pytest.log` nor `junit.xml` contains the value, both contain `***` in its place, and `verify.sh` still reports the secret-scan failure and exits non-zero. |

The guard self-tests T04–T08, T12 and T13 pass on the TEST commit, because the guards land in that same commit; they show as XPASS(strict) while P0-S01 is pending. This is accepted for P0-S01 only (#138); RT-GUARD-06 replaces the "must fail first" proof.

### Red team

RT-GUARD-01 to RT-GUARD-04 and RT-GUARD-06 ([50-red-team-playbook.md](50-red-team-playbook.md)): try to slip a mock, an f-string in SQL, a skip, or a contract edit past the guards.

### Done evidence

- `evidence/P0-S01/verify.json`
- `mutation.json` for `config.py`
- the `process_isolation` value
- `REDTEAM.md`

---

## P0-S02: Docker services

**Files:**

`docker/refdb/compose.yml`, based on [reference-data-setup.md](../reference-data-setup.md) §2.1, with changes:

- the image pinned by digest (02 §1.2)
- `ports: ["127.0.0.1:${REFDB_PORT:-5433}:5432"]`
- `shm_size: 1g`
- `restart: unless-stopped`
- the volume `${REFDB_DATA_DIR}`; `docker/refdb/.env.example` sets the placeholder `REFDB_DATA_DIR=/path/with/enough/disk/refdb`, as reference-data-setup.md §2.1 does, so `docker compose config` works on a copy of it (#166)
- `./init:/docker-entrypoint-initdb.d:ro`

`docker/refdb/init/01-databases.sql` runs only on first init:

```sql
CREATE ROLE std_app LOGIN PASSWORD :'std_app_password';   -- psql variable; see note
CREATE ROLE stdref_reader LOGIN PASSWORD :'stdref_reader_password';
CREATE DATABASE stdref OWNER std_admin;
CREATE DATABASE stdwork OWNER std_admin;
REVOKE ALL ON DATABASE stdref, stdwork FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE stdref, stdwork TO std_app;
GRANT CONNECT ON DATABASE stdref TO stdref_reader;
\c stdref
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE EXTENSION IF NOT EXISTS btree_gist;
\c stdwork
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS btree_gist;
```

Note on passwords: the init script runs through a wrapper `init/00-vars.sh`, which calls `psql -v std_app_password="$STD_APP_PASSWORD" -v stdref_reader_password="$STDREF_READER_PASSWORD" -f /docker-entrypoint-initdb.d/01-databases.sql`. The `.sql` file is renamed `01-databases.sql.in` so that the entrypoint does not run it directly. `docker/refdb/.env.example` lists `POSTGRES_USER=std_admin`, `POSTGRES_PASSWORD=`, `POSTGRES_DB=std`, `STD_APP_PASSWORD=`, `STDREF_READER_PASSWORD=`, `REFDB_PORT=5433` and `REFDB_DATA_DIR=`.

`docker/argilla/compose.yml` is a copy of the official v2.8.0 compose (02 §1.2) with:

- every image pinned by digest; the Elasticsearch, `postgres:14` and redis digests are resolved in this step with `docker buildx imagetools inspect <image> --format '{{json .Manifest.Digest}}'` and written into the file
- `ports: ["127.0.0.1:6900:6900"]`
- `USERNAME`, `PASSWORD`, `API_KEY` and `WORKSPACE` taken from `docker/argilla/.env`; nothing is hard-coded
- `HF_HUB_DISABLE_TELEMETRY: 1` and `HF_HUB_OFFLINE: 1` (no data leaves the machine, D4)
- the internal postgres password moved to `.env`
- the `ulimits: memlock` block of the Elasticsearch service removed (#133). The official file sets it, but it does not set `bootstrap.memory_lock`, so the limit has no effect; the cloud does not allow raising it. A comment in the file names #133

`docker/libpostal/compose.yml`:

- the service `libpostal` with image `normalization-libpostal@<digest resolved from the local image>`, or `image: normalization-libpostal:latest` plus a start check that the image ID is `99103e2b82da`
- `ports: ["127.0.0.1:${LIBPOSTAL_PORT:-8090}:8081"]`
- `mem_limit: 3g`, and the image's health check

Never use `build:` here; the image belongs to the normalization project (#104). In the cloud neither the digest nor the image ID can be resolved: the ID `99103e2b82da` is named in a comment with `pull_policy: never`, and T06 plus `cloud/LOCAL_VERIFY.md` §1 step 3 check it locally (#171).

The refdb role passwords come from `docker/refdb/.env` through compose interpolation, so an exported shell variable of the same name overrides `.env`, as for `REFDB_PORT`; a comment in `docker/refdb/compose.yml` states this rule (#173).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | `docker compose -f docker/<x>/compose.yml config` succeeds for all three, with their `.env.example` copied to a temporary `.env`. |
| T02 | — | Every `image:` line in the three compose files contains `@sha256:` or is the libpostal line. A regex over the files finds no `:latest` without a digest except libpostal. |
| T03 | — | Every `ports:` entry starts with `127.0.0.1:`. |
| T04 | — | **Given** the refdb compose stack started with a temporary data directory. **Then** within 120 s: `stdref` and `stdwork` exist; `pg_available_extensions` lists `vector` (0.8.7), `pg_trgm`, `unaccent` and `btree_gist`; the extensions are installed in the right databases; `SELECT version()` starts with `PostgreSQL 17`. |
| T05 | — | Roles: `std_app` can connect to both databases. `stdref_reader` can connect to `stdref` and **cannot** connect to `stdwork` (error `permission denied for database`). PUBLIC cannot connect: a fresh role created by the test fails. |
| T06 | — | With the libpostal compose up, `GET /health` returns `status = ok` with a non-empty `model_sha256`. `POST /parse` on `{"addresses":["10 Downing Street, London SW1A 2AA, United Kingdom"]}` returns components with the labels `house_number`, `road`, `city`, `postcode` and `country`. The response is a JSON list with one object per address, `{"input": <address>, "components": [{"label": <str>, "value": <str>}, …]}` (normalization project, `services/libpostal/server.py`, #168); T06 accepts only this shape: `input` equals the address sent, and neither the object nor a component has other keys (#174). |
| T07 | — | With the Argilla compose up (marker `review`), `GET /api/v1/me` with the API key returns 200 within 300 s. Without the key it returns 401. The port is not reachable on the host's non-loopback IP: the test connects to the first non-127 address from `hostname -I` and expects a refusal. |
| T08 | — | Static compose check (#172). **Given** the three compose files parsed with `docker compose config --format json` on copies of their `.env.example`. **Then** refdb has `shm_size` 1 GiB, `restart: unless-stopped`, the `environment:` block that passes both role passwords, and `./init` mounted read-only at `/docker-entrypoint-initdb.d`; Argilla sets `HF_HUB_DISABLE_TELEMETRY=1` and `HF_HUB_OFFLINE=1` on every service whose image is an `argilla` image, and its Elasticsearch service has no `ulimits.memlock`; libpostal has `mem_limit` 3 GiB and `pull_policy: never`. Each removed setting fails the test, naming it. |

Red team: RT-NET-01 (exposed ports), RT-SEC-01 (credentials in compose or logs).

---

## P0-S03: Normalization and identifier quoting

**File `src/standard/norm.py`**, a core module:

```python
def norm_value(s: str) -> str:
    """NFKC → casefold → NFKC → replace every Unicode whitespace run (regex \s+, Unicode) with one space → strip."""
def is_blank(s: str | None) -> bool:        # None, '' or only whitespace / zero-width chars (U+200B..U+200D, U+FEFF)
def translit_key(s: str) -> str:            # anyascii(norm_value(s)), then norm_value again
def tokens(s: str) -> list[str]:            # regex r"\w+" (Unicode) over norm_value(s)
```

This is the same definition as [ground-truth-guide.md](../ground-truth-guide.md) §3.5 (`norm_name` = NFKC + casefold + NFKC + whitespace collapse). The ground truth and the app must agree. The second NFKC (as in Unicode's NFKC_Casefold) makes `norm_value` idempotent: without it, casefold can leave combining marks out of canonical order, e.g. `"İ̖"` (#175).

**File `src/standard/db/ident.py`**, a core module:

- `pg_ident(*parts) -> psycopg.sql.Composable` (`sql.Identifier`). It raises `IdentifierError` when a part is over 63 UTF-8 bytes, because PostgreSQL would cut it with only a NOTICE (#176), and when a part contains `%`, with a message to rename it (psycopg reads `%` as a placeholder when parameters are bound, #240).
- `ch_ident(name) -> str` returns the name in backticks, with every backslash and every backtick doubled (ClickHouse reads backslash escapes inside backticks, #178). It raises `IdentifierError` on an empty string, a NUL byte, or more than 255 UTF-8 bytes.
- `std_column_names(col) -> (id_col, status_col)` returns `f"{col}_std_id"` and `f"{col}_std_status"` (#37). If the PostgreSQL name would exceed 63 bytes, it raises `IdentifierError` with the message: "column name too long for PostgreSQL (63-byte limit): ask the owner how to name it". No truncation happens silently; the naming rule is fixed by #37.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | Property: `norm_value(norm_value(x)) == norm_value(x)` for any text, with `@example("İ̖")` pinned (#175). |
| T02 | M | Examples: `norm_value("  Software ENGINEER\t") == "software engineer"`; `norm_value("Straße") == "strasse"` (casefold); `norm_value("ﬁle") == "file"` (NFKC). |
| T03 | M | `is_blank` is true for `None`, `""`, `"  ​ "` and `"﻿"`, and false for `"0"`. |
| T04 | — | Property against real PostgreSQL 16 and ClickHouse 26.8: for 500 `hostile_identifier()` values, create a table and a column with that name through `ident.py`, insert a row, read it back, and drop the table. Each must succeed and the name read from `information_schema.columns` / `system.columns` must equal the input. Exceptions: in PostgreSQL a name over 63 bytes raises `IdentifierError` from `pg_ident` (#176). In ClickHouse the hostile name is always used for the column. It is used for the table only where its file-name-escaped form fits ClickHouse's 210-character table-name limit; otherwise the test expects ClickHouse's error naming that limit (#177). |
| T05 | M | `std_column_names` on a 60-byte column name raises `IdentifierError` mentioning 63. |
| T06 | M | `ch_ident("a`b")` returns `` `a``b` ``; `ch_ident` of the text `x\y` returns `` `x\\y` `` and of `t\` returns `` `t\\` `` (#178). Empty input, `"a\x00"` and a 256-byte name raise errors. |

Red team: RT-SQLI-01 (identifier injection).

---

## P0-S04: Migration runner and core schemas

**Runner:** as in 02 §5. Commands: `std db migrate` and `std db status`.

**`migrations/stdref/0001_core.sql`**

```sql
CREATE SCHEMA ref;

CREATE TABLE ref.authority (
  authority_id   smallint PRIMARY KEY,
  code           text NOT NULL UNIQUE,
  name           text NOT NULL,
  license        text NOT NULL,
  attribution    text NOT NULL
);

CREATE TYPE ref.release_status AS ENUM ('staged','validated','active','superseded','rejected');

CREATE TABLE ref.authority_release (
  release_id     int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  authority_id   smallint NOT NULL REFERENCES ref.authority,
  version        text NOT NULL,
  published_on   date,
  retrieved_at   timestamptz NOT NULL,
  local_path     text NOT NULL,
  sha256         text NOT NULL,            -- sha256 of the release's SHA256SUMS file
  status         ref.release_status NOT NULL,
  counts         jsonb NOT NULL DEFAULT '{}'::jsonb,
  UNIQUE (authority_id, version)
);
CREATE UNIQUE INDEX authority_release_one_active ON ref.authority_release (authority_id) WHERE status = 'active';

CREATE TABLE ref.external_concept (
  concept_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  authority_id   smallint NOT NULL REFERENCES ref.authority,
  external_id    text NOT NULL,
  concept_type   text NOT NULL,
  status         text NOT NULL CHECK (status IN ('active','deprecated','removed')),
  replaced_by    bigint REFERENCES ref.external_concept,
  UNIQUE (authority_id, external_id)
);

CREATE TABLE ref.external_concept_version (
  concept_id     bigint NOT NULL REFERENCES ref.external_concept,
  release_id     int NOT NULL REFERENCES ref.authority_release,
  content        jsonb NOT NULL,           -- ConceptRecord (P0-S07)
  content_hash   text NOT NULL,            -- sha256 of canonical JSON (sorted keys, no spaces)
  PRIMARY KEY (concept_id, release_id)
);

CREATE TABLE ref.concept_crosswalk (
  crosswalk_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_code      text NOT NULL,          -- e.g. esco_onet, isic4_isic5, nace2_isic4, naics2022_naics2017, naics2017_isic4, cip2020_soc2018
  from_concept     bigint NOT NULL REFERENCES ref.external_concept,
  to_concept       bigint NOT NULL REFERENCES ref.external_concept,
  match_type       text CHECK (match_type IN ('exact','value_narrower','value_broader','related')),  -- NULL when the source states no type
  source_release_id int NOT NULL REFERENCES ref.authority_release,
  UNIQUE (source_code, from_concept, to_concept, source_release_id)
);

CREATE TABLE ref.entity_type (
  code           text PRIMARY KEY,
  uses_vectors   boolean NOT NULL           -- D32 / #89
);
INSERT INTO ref.entity_type VALUES
 ('skill',true),('occupation',true),('job_title',true),('field_of_study',true),('industry',true),
 ('technology',true),('organization',false),('location',false),('country',false),('language',false),
 ('seniority',false),('job_function',false);

CREATE SEQUENCE ref.entity_id_seq AS bigint START 1 NO CYCLE;   -- never reset, never reused (D33)

CREATE TABLE ref.entity (
  entity_id        bigint PRIMARY KEY,                -- from ref.entity_id_seq, allocated by the outbox writer (P0-S05)
  entity_type      text NOT NULL REFERENCES ref.entity_type,
  subtype          text,
  status           text NOT NULL CHECK (status IN ('proposed','active','rejected','merged','split','deprecated')),
  version          int NOT NULL DEFAULT 1,
  seed_concept_id  bigint UNIQUE REFERENCES ref.external_concept,
  created_event_id bigint NOT NULL,                   -- stdwork.work.decision_event (no cross-DB FK, D20a)
  created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ref.entity_name (
  name_id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  entity_id         bigint NOT NULL REFERENCES ref.entity,
  entity_type       text NOT NULL,                    -- copy of entity.entity_type (never changes) for the tier-0 index
  name              text NOT NULL,
  norm_name         text NOT NULL,
  lang              text,                             -- BCP-47 / ISO 639 code as given by the source; NULL if unknown
  name_type         text NOT NULL CHECK (name_type IN ('legal','common','short','full','former','alias','abbreviation','code')),
  source_kind       text NOT NULL,                    -- source-specific kind, e.g. esco_alt, gleif_TRADING_OR_OPERATING_NAME
  trusted           boolean NOT NULL,                 -- #115 / #125
  scope_binding_id  bigint,                           -- NULL = global (#12, #120)
  scope_context     jsonb,
  source_concept_id bigint REFERENCES ref.external_concept,
  source_release_id int REFERENCES ref.authority_release,
  event_id          bigint,
  valid_from        timestamptz NOT NULL DEFAULT now(),
  valid_to          timestamptz,
  CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE INDEX entity_name_tier0 ON ref.entity_name (entity_type, norm_name) WHERE valid_to IS NULL;
CREATE INDEX entity_name_entity ON ref.entity_name (entity_id);
CREATE INDEX entity_name_trgm ON ref.entity_name USING gin (norm_name gin_trgm_ops) WHERE valid_to IS NULL;

CREATE TABLE ref.entity_external_map (
  entity_id      bigint NOT NULL REFERENCES ref.entity,
  concept_id     bigint NOT NULL REFERENCES ref.external_concept,
  match_type     text NOT NULL CHECK (match_type IN ('exact','value_narrower','value_broader','related')),
  via            text NOT NULL,          -- 'seed' | 'crosswalk:<source_code>' | 'chain:<a>+<b>…' | 'review'
  event_id       bigint NOT NULL,
  valid_from     timestamptz NOT NULL DEFAULT now(),
  valid_to       timestamptz
);
CREATE UNIQUE INDEX entity_external_map_current ON ref.entity_external_map (concept_id) WHERE valid_to IS NULL AND match_type = 'exact';

CREATE TABLE ref.entity_relation (
  relation_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  subject_id        bigint NOT NULL REFERENCES ref.entity,
  relation_type     text NOT NULL CHECK (relation_type IN
                     ('parent','crosswalk','skill_technology','title_occupation','title_seniority','title_function','major_occupation')),
  object_id         bigint NOT NULL REFERENCES ref.entity,
  match_type        text CHECK (match_type IN ('exact','value_narrower','value_broader','related')),
  source_code       text,                -- crosswalk or hierarchy source
  source_release_id int REFERENCES ref.authority_release,
  event_id          bigint NOT NULL,
  valid_from        timestamptz NOT NULL DEFAULT now(),
  valid_to          timestamptz,
  CHECK (subject_id <> object_id)
);
CREATE INDEX entity_relation_subject ON ref.entity_relation (subject_id) WHERE valid_to IS NULL;
CREATE INDEX entity_relation_object ON ref.entity_relation (object_id) WHERE valid_to IS NULL;

CREATE TABLE ref.entity_attribute (           -- facts used by tier-0 rules: country, domain, identifiers
  entity_id   bigint NOT NULL REFERENCES ref.entity,
  key         text NOT NULL CHECK (key IN ('country','domain','lei','ror','geonames_id','admin1','feature_code','iso_alpha2','iso_alpha3','iso639_3')),
  value       text NOT NULL,
  source_concept_id bigint REFERENCES ref.external_concept,
  valid_from  timestamptz NOT NULL DEFAULT now(),
  valid_to    timestamptz
);
CREATE INDEX entity_attribute_lookup ON ref.entity_attribute (key, value) WHERE valid_to IS NULL;
CREATE INDEX entity_attribute_entity ON ref.entity_attribute (entity_id) WHERE valid_to IS NULL;

CREATE TABLE ref.entity_redirect (
  old_entity_id  bigint PRIMARY KEY REFERENCES ref.entity,
  new_entity_id  bigint NOT NULL REFERENCES ref.entity,
  event_id       bigint NOT NULL,
  at             timestamptz NOT NULL DEFAULT now(),
  CHECK (old_entity_id <> new_entity_id)
);

CREATE TABLE ref.entity_split (
  old_entity_id  bigint NOT NULL REFERENCES ref.entity,
  new_entity_id  bigint NOT NULL REFERENCES ref.entity,
  event_id       bigint NOT NULL,
  PRIMARY KEY (old_entity_id, new_entity_id)
);

CREATE TABLE ref.applied_event (              -- outbox idempotency (D20a)
  event_id    bigint PRIMARY KEY,
  applied_at  timestamptz NOT NULL DEFAULT now(),
  result      jsonb NOT NULL DEFAULT '{}'::jsonb
);

GRANT USAGE ON SCHEMA ref TO std_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA ref TO std_app;
GRANT USAGE ON SEQUENCE ref.entity_id_seq TO std_app;
REVOKE DELETE, TRUNCATE ON ALL TABLES IN SCHEMA ref FROM std_app;
REVOKE INSERT, UPDATE ON ref.entity_type, ref.authority FROM std_app;   -- rows come only from migrations (#179)
```

`entity_attribute` is an addition to the provisional data model (design.md §3 marks it provisional). It holds the context facts that D11 and the tier-0 org and location rules need: a country, a domain or an identifier. It is not a new decision.

**`migrations/stdwork/0001_core.sql`**

```sql
CREATE SCHEMA work;

CREATE TABLE work.action_type (code text PRIMARY KEY, applies_to_ref boolean NOT NULL);
-- seeded with every action in design.md D35, e.g.:
-- ('binding.suggest',f) ('binding.confirm',f) ('binding.reject',f) ('action.confirm',f) ('writemode.confirm',f)
-- ('mapping.auto_approve',f) ('suggestion.record',f) ('review.approve',f) ('review.reject',f) ('review.edit',f)
-- ('candidate.reject',f) ('alias.add',t) ('alias.retire',t) ('entity.propose',t) ('entity.approve',t) ('entity.reject',t)
-- ('entity.merge',t) ('entity.split',t) ('entity.seed',t) ('relation.add',t) ('writeback.apply',f) ('writeback.undo',f)
-- ('audit.sample',f) ('audit.result',f) ('audit.pause',f) ('audit.resume',f)
-- ('release.stage',f) ('release.validate',f) ('release.activate',t) ('release.reject',f) ('release.impact',f)
-- ('policy.change',f) ('benchmark.approve',f) ('gpu.retry',f) ('gpu.queue',f) ('merge.suggest',f) ('vocab.approve',t)
-- Later steps add their own action types in their own migrations (each step names them); an event with an unknown action fails (FK).

CREATE TABLE work.decision_event (
  event_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at           timestamptz NOT NULL DEFAULT clock_timestamp(),
  actor        text NOT NULL,
  actor_type   text NOT NULL CHECK (actor_type IN ('human','agent','rule','system')),
  action       text NOT NULL REFERENCES work.action_type,
  subject_kind text NOT NULL,      -- 'binding','value','entity','release','policy','writeback','audit','run',…
  subject_id   text NOT NULL,
  reason       text,
  evidence     jsonb NOT NULL DEFAULT '{}'::jsonb,
  payload      jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX decision_event_subject ON work.decision_event (subject_kind, subject_id, at);

CREATE FUNCTION work.forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'append-only table %: % is not allowed (design.md D35)', TG_TABLE_NAME, TG_OP; END $$;
CREATE TRIGGER decision_event_no_update BEFORE UPDATE OR DELETE ON work.decision_event
  FOR EACH ROW EXECUTE FUNCTION work.forbid_change();
CREATE TRIGGER decision_event_no_truncate BEFORE TRUNCATE ON work.decision_event
  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();

CREATE TABLE work.outbox_state (
  event_id    bigint PRIMARY KEY REFERENCES work.decision_event,
  applied_at  timestamptz,
  attempts    int NOT NULL DEFAULT 0,
  last_error  text
);

CREATE TABLE work.source_db (
  db_id        smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name         text NOT NULL UNIQUE,
  kind         text NOT NULL CHECK (kind IN ('postgres','clickhouse')),
  env_prefix   text NOT NULL,
  write_mode_detected char(1) CHECK (write_mode_detected IN ('D','W','R')),
  write_mode   char(1) CHECK (write_mode IN ('D','W','R')),
  write_mode_event_id bigint REFERENCES work.decision_event
);

CREATE TABLE work.profile_run (
  run_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  db_id       smallint NOT NULL REFERENCES work.source_db,
  started_at  timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  status      text NOT NULL CHECK (status IN ('running','done','failed')),
  error       text
);

CREATE TABLE work.profile_column (
  run_id         bigint NOT NULL REFERENCES work.profile_run,
  schema_name    text NOT NULL,
  table_name     text NOT NULL,
  column_name    text NOT NULL,
  data_type      text NOT NULL,
  row_count      bigint,            -- exact for PG via count(*) only if the table is below 10M rows, else reltuples estimate flagged
  row_count_exact boolean NOT NULL,
  distinct_count bigint NOT NULL,
  null_count     bigint NOT NULL,
  blank_count    bigint NOT NULL,
  json_array_share numeric NOT NULL,     -- share of distinct non-null values that parse as a JSON array
  delimiter_candidates jsonb NOT NULL,   -- {",": share, ";": share, "|": share}
  languages      jsonb NOT NULL,         -- lingua ISO 639-1 → count over a sample (P0-S16)
  suspect_invalid_share numeric NOT NULL,
  length_p50 int, length_p95 int, length_max int,
  PRIMARY KEY (run_id, schema_name, table_name, column_name)
);

GRANT USAGE ON SCHEMA work TO std_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA work TO std_app;
REVOKE UPDATE, DELETE, TRUNCATE ON work.decision_event FROM std_app;
REVOKE DELETE, TRUNCATE ON ALL TABLES IN SCHEMA work FROM std_app;
REVOKE INSERT, UPDATE ON work.action_type FROM std_app;               -- rows come only from migrations (#179)
```

Later phases add tables in later migrations, each listed in its step. Migration numbers are assigned in step order. Each step names its file, e.g. `stdwork/0003_bindings.sql`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Fresh refdb. `std db migrate` exits 0. `std db status` lists `stdref 0001` and `stdwork 0001` as applied with SHA-256 checksums. A second `migrate` applies nothing and exits 0. |
| T02 | M | **Given** an applied migration file whose content the test then changes in a temporary migrations folder (`STD_MIGRATIONS_DIR` override, used only by tests). **When** `migrate` runs. **Then** it exits non-zero and the message contains "edited after it was applied". |
| T03 | — | Two `std db migrate` processes started at the same moment both exit 0, and `schema_migrations` has exactly one row per version (advisory lock). |
| T04 | — | As `std_app`: `UPDATE work.decision_event …`, `DELETE …` and `TRUNCATE …` all fail. As `std_admin` (superuser), `UPDATE`, `DELETE` and `TRUNCATE` also fail because of the triggers, with the message containing "append-only" (#181). A plain `TRUNCATE work.decision_event` fails first on the foreign keys, so the test checks it fails with any error and that `TRUNCATE work.decision_event CASCADE` fails with "append-only" (#241). |
| T05 | — | As `std_app`: `DELETE FROM ref.entity` fails with "permission denied". `INSERT` and `UPDATE` on `ref.entity_type`, `ref.authority` and `work.action_type` also fail with "permission denied" (#179). |
| T06 | — | Inserting a second `active` release for the same authority fails (unique index). A `staged` and a `superseded` release of the same authority can exist beside the active one (#182). |
| T07 | — | The `ref.entity_type` rows equal exactly the 12 listed, and `uses_vectors` is true exactly for skill, occupation, job_title, field_of_study, industry and technology (D32, #89). |
| T08 | — | `work.action_type` contains every action named in design.md D35 (the test holds its own list, copied from D35's text). |

---

## P0-S05: Decision events, append-only rules, outbox

**File `src/standard/events.py`** (core):

```python
@dataclass(frozen=True)
class Actor: name: str; type: Literal['human','agent','rule','system']

def record(work_conn, actor, action, subject_kind, subject_id, *, reason=None, evidence=None, payload=None) -> int
    # INSERT into work.decision_event; if action_type.applies_to_ref: INSERT work.outbox_state(event_id). Returns event_id.
    # Runs in the caller's transaction (the caller commits).

def allocate_entity_ids(ref_conn, n) -> list[int]
    # SELECT nextval('ref.entity_id_seq') FROM generate_series(1, n). IDs are put into the event payload BEFORE the event is written,
    # so the event fully describes the change (D20a).

def apply_pending(ref_conn, work_conn, limit=1000) -> ApplyReport
    # For each outbox_state row with applied_at IS NULL, ordered by event_id:
    #   BEGIN (ref); if event_id in ref.applied_event: skip; else run the handler for the action; INSERT ref.applied_event; COMMIT (ref)
    #   then UPDATE work.outbox_state SET applied_at = now() (work) — a crash between the two commits is safe because of the applied_event check.
    # Handler errors: attempts += 1, last_error = message; processing stops at the first failing event (ordering matters).
```

Handlers are registered per action in the module of the step that introduces the action. For example, `entity.seed` is registered in `refdata/seed.py`. A handler is idempotent and uses only the IDs in the payload.

CLI: `std events apply` takes a stdwork advisory lock before its loop, so only one applier runs at a time and "processing stops at the first failing event" holds across processes (#185); a second process waits for the lock. Every applier takes the same lock, including `refdata/stage.py::apply_until_done` used by `std refdata load` (#242). It then runs `apply_pending` until nothing is pending. Every command that writes events with `applies_to_ref` calls it at its end.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | `record()` with an action whose `applies_to_ref` is false writes 1 event and 0 outbox rows. With an action whose flag is true, it writes 1 event and 1 outbox row with `applied_at IS NULL`. |
| T02 | M | Test handler `test.create_entity`, registered by the test through the public `register_handler`: the payload `{"entity_id": <allocated>, "entity_type":"skill"}`. After `apply_pending`, `ref.entity` has the row and `ref.applied_event` has the event. Running `apply_pending` again changes nothing (row counts equal, no error). |
| T03 | — | Crash simulation with real processes: run `std events apply` in a subprocess with the env var `STD_TEST_CRASH_AFTER_REF_COMMIT=1`. This hook is in `events.py`, compiled only when the env var is set, documented, and covered by the guard list as allowed. The process exits after the stdref commit and before the stdwork update. A second run completes. `ref.entity` has exactly one row for the ID, and `outbox_state.applied_at` is set. |
| T04 | M | A failing handler leaves `applied_at` NULL, sets `attempts = 1` and `last_error`, and does **not** apply later events. |
| T05 | M | Property: for a random interleaving of `record` calls on 3 connections, event IDs are unique and the `at` values are non-decreasing per connection. |
| T06 | — | Two concurrent `std events apply` processes apply each event exactly once (`count(*)` in `applied_event` = the number of events). Implementation: a stdwork advisory lock around the apply loop (#185); `SELECT … FOR UPDATE SKIP LOCKED` on `outbox_state` stays as a second guard. |

The env-var crash hook in T03 is the one test-only seam allowed in `src/`. It must be named `STD_TEST_CRASH_*`, and `check_no_mocks.py` lists it as allowed. RT-SEC-02 checks that it is inert unless the variable is set.

---

## P0-S06: Source registry, fetch, manifest, manual registration

**File `refdata/sources.py`**: one `Source` entry per source in [reference-data-setup.md](../reference-data-setup.md) §4, with:

- `code`
- `authority_code` (P0-S04 `ref.authority.code`; rows inserted by migration `stdref/0002_authorities.sql`)
- `files`: the list of URLs or URL templates, exactly as in §4
- `manual` (only ESCO, NACE and the BLS SOC↔ISCO crosswalk)
- `cadence` (§6 table)
- `version_probe`: `last_modified` | `etag` | `gleif_api` | `github_release` | `listing_date` | `page_version`
- `license` and `attribution` (§8)

Authority codes, matching the ground-truth label format where it names them: `esco`, `isco08`, `onet`, `cip2020`, `cip2010`, `statcan_cip_iscedf`, `iscedf2013`, `isced2011`, `isic5`, `isic4`, `nace2`, `nace21`, `naics2022`, `naics2017`, `gleif`, `gleif_elf`, `ror`, `geonames`, `cpe`, `linguist`, `iso639_3`, `psl`, `wikidata`, `std_vocab`.

**Fetch** (`std refdata fetch --source S`):

1. Resolve the version:
   - GLEIF: `publish_date` from the API.
   - GeoNames, CPE, linguist, PSL: today's date, which is the version scheme of reference-data-setup §4.
   - Others: the fixed version in the registry.
2. Download into `releases/<source>/<version>/` with `curl`-equivalent httpx streaming, 5 retries, and resume where the server supports `Range`.
3. Write `SHA256SUMS` in `sha256sum` format and `MANIFEST.json`: `{source, version, files:[{name,url,bytes,sha256,last_modified,etag}], retrieved_at, license, attribution}`.
4. Refuse to overwrite an existing version folder whose checksums differ. Message: "release exists with different content; fetch as a new version or ask owner".
5. Check free disk before downloading: free space must be at least 2× the expected size (`Content-Length`) (G2).

**Manual registration** (`std refdata register-manual --source esco --version 1.2.1 --path P`):

- copies or moves the files that the owner downloaded through the form (#53) into the release folder
- writes `SHA256SUMS` and `MANIFEST.json`, with `url = "manual:<page URL>"`

**Check** (`std refdata check`): runs only the version probe, with no download, and prints `source current_local latest_remote changed`.

Corrections already verified on 2026-10-20 while writing this plan:

- `iso-639-3.tab` is at `https://iso639-3.sil.org/sites/iso639-3/files/downloads/iso-639-3.tab` (HTTP 200, header `Id Part2b Part2t Part1 Scope Language_Type Ref_Name Comment`).
- The O*NET 31.0 zip contains `db_31_0_csv/` with the four needed files (P0-S08).

Everything else still marked UNVERIFIED in reference-data-setup §9 is handoff 02. A loader whose source is still unverified fails its gate test with "source unverified: run handoff 02 first".

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | The registry has an entry for every source in reference-data-setup §1, and every authority code above exists in `ref.authority` after migration. |
| T02 | — | `std refdata fetch --source psl` downloads into a temporary `STD_DATA_DIR`. `SHA256SUMS` verifies with `sha256sum -c`. `MANIFEST.json` validates against the schema, and its `bytes` equal the file size. |
| T03 | — | Running the same fetch again with the same version is a no-op (exit 0, message "already present"). Corrupting one byte of the file and fetching again exits non-zero with "different content". |
| T04 | — | `register-manual` with a temporary folder of generated files creates the folder, checksums and a manifest with a `manual:` URL. The source folder content is unchanged if `--copy` is given. |
| T05 | — | `std refdata check --source linguist` sends only `HEAD` or conditional requests. The test reads `std`'s JSON log lines, which record the method and URL of every HTTP request (a logging rule of `fetch.py`), and asserts that no `GET` returned a body for a file URL. It also asserts that the release folder is unchanged (same file list and mtimes). |
| T06 | M | The disk check refuses when free space is below 2× (the test points `STD_DATA_DIR` at a size-limited tmpfs created in a container (`docker run --tmpfs /data:size=5m`) and runs `std` there). |

---

## P0-S07: Staging framework and classification loaders

### The ConceptRecord (every loader's output)

```python
class Name(BaseModel):
    text: str; lang: str | None; kind: str            # source-specific kind, e.g. 'esco_preferred'
class Rel(BaseModel):
    type: Literal['parent','crosswalk','skill_technology','major_occupation']; target_authority: str; target_external_id: str
class ConceptRecord(BaseModel):
    authority: str; external_id: str; concept_type: str
    status: Literal['active','deprecated','removed'] = 'active'
    replaced_by: str | None = None
    names: list[Name]; parents: list[str] = []          # external_ids in the same authority
    relations: list[Rel] = []; attributes: dict[str, str | list[str]] = {}
    flags: list[str] = []                               # e.g. 'aggregate_code' (ISCED), 'not_loaded_reason:<x>'
```

### Staging flow

`std refdata load --source S --version V`:

1. **Verify.** Run `sha256sum -c` on the release. A mismatch means stop.
2. **Parse.** Run the loader → stream `ConceptRecord`s and crosswalk rows into an UNLOGGED staging table `ref.stage_<release_id>(external_id text primary key, record jsonb, content_hash text)`, using COPY.
3. **Validate.** Check:
   - the expected headers
   - row counts (records versus the file's own row count, minus documented exclusions)
   - no duplicate `external_id`
   - every parent exists
   - every name is non-blank after `norm_value`
   - every `kind` exists in the trust table (P0-S13). Until P0-S13 builds that table, P0-S07 checks against the plan's trust table as a constant, which P0-S13 then turns into the table (#195)
   - crosswalk rows: a row whose other authority has no active release is **deferred** and counted in `counts.deferred`; a row is **unresolved** only when that authority is active but lacks the code, and unresolved > 0 fails validation (#192)

   The results go to `authority_release.counts`. The event `release.validate` is recorded. Release events have `subject_kind = 'release'` and `subject_id` = the `release_id` (#196).
4. **First load of an authority** (no active release): `release.activate` is applied through the outbox:
   - `external_concept` rows are inserted
   - `external_concept_version` rows are inserted
   - crosswalk rows are inserted
   - deferred crosswalk rows of other active releases that point to this authority are read again from those releases' stored files (checksums verified, D24), validated by the same rule, and inserted in this `release.activate` event (#192). Without this, rows deferred at an earlier load (e.g. the NACE rows in `isic4`) would never load, because step 6 drops the staging table and a second load stops at `validated`
   - the status becomes `active`
5. **A later version** (an active release exists): stop after validate with the status `validated`. Phase 3 (P3-S02…S04) does the diff, impact and apply. Until Phase 3 exists, the command says "diff/apply arrives in Phase 3; only first loads are supported now".
6. Drop the staging table after activation.

Concept types and parsing rules (all files are real releases, #116):

| Source | Files | concept_type | Rules |
|---|---|---|---|
| ISCO-08 (`isco08`) | `ISCO-08 EN.csv`. Header verified: `ISCO_version,major,major_label,sub_major,sub_major_label,minor,minor_label,unit,description` | `isco_group` | Only rows with `ISCO_version` = `ISCO-08` (the file also holds ISCO-88/-68/-58). The file drops the leading zero of the armed-forces codes (`1` for sub-major `01`); the loader restores it by level width: 1, 2, 3, 4 digits (619 codes: 10 + 43 + 130 + 436, #187). One record per distinct code at each level: major, sub-major, minor, unit. The name is the matching label (`description` is the unit label). Kind `isco_title`. The code is also a name of kind `isco_code`. The parent is the next level up. |
| ISIC Rev.5 (`isic5`) | `ISIC_Rev_5_english_structure.csv`. Header verified: `"ISIC Rev 5 Code","ISIC Rev 5 Title"` | `isic5_code` | Section letters and codes. The parent is derived from the code structure: section ← 2-digit division (section membership taken from row order: a 2-digit code belongs to the last section letter above it) ← 3-digit group ← 4-digit class. Kinds `isic_title` and `isic_code`. The explanatory-notes xlsx is stored in the record `attributes.notes_includes` / `notes_excludes` (text, for embeddings later), not as names. |
| ISIC Rev.4 (`isic4`) | `ISIC_Rev_4_english_structure.Txt`. Header verified: `"Code","Description"` | `isic4_code` | Same as Rev.5. |
| Crosswalk `isic4_isic5` | `ISIC_Rev4_to_ISIC_Rev5_Correspondence_Table-17Jan2025.xlsx` | — | Rows (Rev4 code, Rev5 code). Columns are detected by header text; the test asserts the header row. The match type is NULL unless the file has a partial/complete flag column, in which case the flag is stored in `attributes` of the row. |
| Crosswalks `nace2_isic4`, `isic4_nace2` | `ISIC4_NACE2.zip`, `NACE2_ISIC4.zip` | — | Same treatment. |
| NACE Rev.2 / 2.1 (`nace2`, `nace21`) | **G-NACE**: manual download from ShowVoc (handoff 02 confirms the URLs) | `nace2_code`, `nace21_code` | Format to be confirmed by the first test. If it differs from CSV/XLSX code+title, stop and ask. |
| NAICS 2022 (`naics2022`) | `2-6 digit_2022_Codes.xlsx`, `2022_NAICS_Descriptions.xlsx`, `2022_NAICS_Index_File.xlsx` | `naics2022_code` | Titles get kind `naics_title`, codes `naics_code`, and index entries `naics_index` (**untrusted**, #115). Titles come from `2-6 digit_2022_Codes.xlsx` (the Descriptions file's titles end in a stray `T`). The parent is the code minus its last digit; a 2-digit result inside a range sector maps to that sector (`31-33`, `44-45`, `48-49`), so `311`'s parent is `31-33` (#197). Index rows with code `******` are cross-references ("… -- see …") with no concept: a documented exclusion counted in `counts.excluded` (#190). |
| NAICS 2017 (`naics2017`) | codes from `2022_to_2017_NAICS.xlsx` (2017 side) | `naics2017_code` | Concepts exist only to carry the chain (#124). Their names come from the 2017 title column, kind `naics_title`. |
| Crosswalks `naics2022_naics2017`, `naics2017_isic4` | the two concordance files | — | Pairs. `naics2017_isic4` rows with NAICS code `0` ("Multiple NAICS industries") are a documented exclusion counted in `counts.excluded` (#193). |
| CIP 2020 (`cip2020`) | `CIPCode2020.csv`. Header verified: `"CIPFamily","CIPCode","Action","TextChange","CIPTitle","CIPDefinition","CrossReferences","Examples"`. Values are written `="01.0000"` | `cip_code` | Strip `="…"`. Remove one trailing `.` from `CIPTitle` (CIP titles end in a period). The parent is derived from the code (2 → 4 → 6 digits). Kinds `cip_title` and `cip_code`. `Action` values are `No substantive changes`, `New`, `Moved from`, `Moved to`, `Deleted`; other values mean stop and ask. `Deleted` and `Moved from` → status `deprecated`; `Moved to` rows are the live new codes and stay `active`. A `Moved from` row gets `replaced_by` = the target code from its definition ("Moved from X to Y") (#188). |
| Crosswalk `cip2020_soc2018` | `CIP2020_SOC2018_Crosswalk.xlsx` | — | Pairs (CIP code, SOC code). The SOC side resolves to O*NET-SOC occupations by the 6-digit SOC prefix (`15-1252` → `15-1252.00`, `15-1252.xx`). It is stored as `Rel(type='major_occupation')`, never as an attach (different entity types). |
| ISCED-F 2013 (`iscedf2013`) | `ISCEDF13.xml` (SDMX 2.1, codelist version 2.3) | `iscedf_field` | Parse `s:Code` elements with `c:Name xml:lang`. Exclude and flag (`aggregate_code`) `TOTAL`, codes containing `_` (combined) and codes ending in `NFD`/`nfd` or with "not further defined" in the English name (reference-data-setup §4.5), and the statistical codes `UNK`, `OTH`, `NSP`, `NRP` (#189). Fields are `F` + 2, 3 or 4 digits; the parent is derived from the digit count (e.g. `F06` → `F061` → `F0613`). The exact code pattern is asserted by the first test; any other pattern means stop and ask. Kinds `iscedf_name` and `iscedf_code`. |
| Crosswalk `cip2010_cip2020` | NCES CIP 2010→2020 crosswalk (xlsx, from the NCES CIP resources page; URL recorded by handoff 02) | — | Pairs (CIP 2010 code, CIP 2020 code). The CIP 2010 side becomes concepts `cip2010_code`, which carry the chain only and never become entities. |
| StatCan `statcan_cip_iscedf` (#129) | `https://www.statcan.gc.ca/sites/default/files/documents/isced-f-2013-cip2016-eng.csv` (checked 2026-10-20: 159,323 bytes; columns `ISCED-F 2013 Code, ISCED-F 2013 Title, CIP Canada 2016 Code, CIP Canada 2016 Title, Explanatory Notes`). Licence: handoff 02 (gate) | — | Rows (CIP Canada 2016 code with `*` stripped and `partial = true` kept, ISCED-F code). The CIP Canada code is matched to a `cip2010_code` by **string equality** of the code. This is an assumption, so these rows only ever produce **review proposals** (P0-S14), never attaches or links. Unmatched codes are counted in `counts.unmatched`. |
| ISCED 2011 (`isced2011`) | `ISCED11.xml` | `isced_level` | Same parser. Levels are flat (no parents: codes such as `ED3SW` or `ED34_44` have no length-derived parent); aggregate codes are flagged by the ISCED-F rule. Kinds `isced_name` and `isced_code` (#194). These are levels, used as attributes for degrees later. Entity type: none in v1 (not in D3). They are loaded as concepts only. |

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | `refdata` marker. Load `isco08`. The count of `isco_group` concepts equals the number of distinct codes at all four levels, computed by the test from the CSV with `csv`. Concept `2512` has a name "Software developers" (kind `isco_title`) and parent `251`. |
| T02 | — | Load `isic5`. The concept `621` exists with a name containing "Computer programming" (ground-truth-guide §6.3). Its parent is `62`, and `62`'s parent is the section letter that precedes it in the file. |
| T03 | — | Load `cip2020`. `11.0701` exists with the title "Computer Science" (trailing period removed) and parents `11.07` → `11`. No name contains `="`. |
| T04 | — | Load `iscedf2013`. No concept has `TOTAL` or `_` in its ID, and `UNK`, `OTH`, `NSP`, `NRP` are flagged aggregate codes (#189). The number of flagged aggregate codes plus loaded concepts equals the number of `s:Code` elements in the XML (counted by the test with `xml.etree`). |
| T05 | — | Load `naics2022`. Index entries exist with kind `naics_index`, and their count equals the index file's data rows minus rows with an empty description and minus the `******` cross-reference rows (#190). |
| T06 | M | Generated broken release (test writes a CIP CSV with a duplicate code): `load` ends with status `rejected`, `counts.errors` names the duplicate, and nothing is inserted into `external_concept`. |
| T07 | M | Generated release with a wrong `SHA256SUMS` line: `load` exits non-zero before parsing ("checksum mismatch"). |
| T08 | — | Second `load` of the same source with a new version folder (generated by the test as a copy with one changed title) ends at `validated` with the Phase-3 message. The active release is unchanged. |
| T09 | — | Crosswalk `isic4_isic5` loaded: the number of rows equals the file's data rows. Every `from_concept` and `to_concept` resolves to a concept. Unresolved codes are listed in `counts.unresolved` and fail validation if more than 0, with the message naming them. |
| T10 | — | `release.validate` and `release.activate` events exist for every loaded release, and `ref.applied_event` contains the activation event. |

---

## P0-S08: ESCO and O*NET loaders

**GATE G-ESCO:** `releases/esco/1.2.1/` registered through `register-manual` ([90-owner-actions.md](90-owner-actions.md) §2).

### ESCO (`esco`)

Expected files per language: `occupations_<lang>.csv`, `skills_<lang>.csv`, `ISCOGroups_<lang>.csv`, plus relation files (reference-data-setup §4.1). The headers of `ISCOGroups_<lang>.csv` and of the skill-pillar relation file are added here when the real ESCO files are on the server (#262).

Expected header of `occupations_en.csv`, per ESCO's published CSV format (**UNVERIFIED** until the files exist): `conceptType, conceptUri, iscoGroup, preferredLabel, altLabels, hiddenLabels, status, modifiedDate, regulatedProfessionNote, scopeNote, definition, inScheme, description, code`. Expected for `skills_en.csv`: `conceptType, conceptUri, skillType, reuseLevel, preferredLabel, altLabels, hiddenLabels, status, modifiedDate, scopeNote, definition, inScheme, description`.

**T01 checks the headers. Any difference means stop and ask; the loader is never adapted by guessing.**

Rules:

- `external_id` = `conceptUri`.
- `concept_type`: `esco_occupation` or `esco_skill`.
- Names are taken from all language files:
  - `preferredLabel` → kind `esco_preferred`
  - each line of `altLabels` (newline-separated) → `esco_alt`
  - each line of `hiddenLabels` → `esco_hidden`
  - `lang` = the file's language code
- Occupation attributes: `isco_group` = `iscoGroup` (a 4-digit code or `http://data.europa.eu/esco/isco/C` + 4 digits; T01 checks which, #202) and `esco_code` = `code`.
- `status` `released` → active; anything else means stop and ask (T01 lists the distinct values).
- Parent of an occupation = `Rel(type='parent', target_authority='isco08', target_external_id=<4-digit ISCO code>)`. A target missing from the active `isco08` release fails validation naming it; while `isco08` has no active release the link is deferred and loads when it activates, as crosswalk rows do (#261, #192).
- Names are stripped; blank lines are dropped (#202).
- Skill hierarchy: if `broaderRelationsSkillPillar.csv` (or `broaderRelationsSkillPillar_<lang>.csv`, #202) exists, its pairs become parents. T01 lists the relation files present; the loader uses only the files named here.

### O*NET (`onet`), headers verified 2026-10-20

| File | Header | Use |
|---|---|---|
| `occupation_data.csv` (1,016 rows) | `O*NET-SOC Code, Title, Description` | concept `onet_occupation`, name kind `onet_title` |
| `job_titles.csv` (54,269 rows) | `O*NET-SOC Code, Title, Job Title, Short Title, Source(s)` | names of the occupation: `Job Title` → `onet_alt_title`, non-empty `Short Title` → `onet_short_title` |
| `sample_of_reported_titles.csv` (8,189 rows) | `O*NET-SOC Code, Title, Reported Job Title, Shown in My Next Move` | names, kind `onet_reported_title` (**untrusted**, #115) |
| `software_skills.csv` (31,821 rows) | `O*NET-SOC Code, Title, Workplace Example, Element ID, Element Name, Hot Technology, In Demand` | one concept `onet_software` per distinct `Workplace Example` (external_id = `sha1(norm_value(example))[:16]`; the name is the example text, kind `onet_software_name`; attributes: the list of (element ID, element name) pairs of the example, #202). Relations to occupations are not stored in v1 (not in D3). |

**Crosswalk `esco_onet`.** File `ESCO_to_ONET-SOC.xlsx`, verified 2026-10-20:

- The title rows are 1–2 and the header is row 4: `ESCO/ISCO Code, ESCO/ISCO Title, O*NET-SOC 2019 Code, O*NET-SOC 2019 Title`.
- Re-checked 2026-10-28 (#202): 8,627 rows with a code plus 1 trailer note with none (the reported empty code, not guessed). 7,714 rows hold ESCO occupation codes; 913 rows (344 codes) hold 4-digit ISCO-08 codes. A code without a dot (1–4 digits) is an ISCO-08 code, because ESCO occupation codes always have a dot (#260): `esco_onet` 7,706 rows, `isco08_onet` 921 rows.
- 3,349 distinct ESCO/ISCO codes and 958 O*NET codes (3,350 and 959 with the empty cell).
- **There is no match-type column**, so `match_type` is NULL.
- The ESCO side is the ESCO occupation `code` (e.g. `0110.10`). It resolves through the `esco_code` attribute. Rows whose code has no dot (an ISCO-08 code of 1–4 digits) become crosswalk `isco08_onet` from the `isco08` concept (#202, #260).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Headers and distinct `status` values as above, for every language file present. Lists of the relation files present. Stop on difference. Then loads `isco08` and `esco` and checks a rule-derived outcome: `attributes.isco_group` in the form found, every `released` concept active (#203). |
| T02 | — | ESCO occupation `http://data.europa.eu/esco/occupation/f2b15a0e-e65a-438a-affb-29b9d50b77d1` has the English preferred name "software developer", an alternative name "software engineer" (ground-truth-guide §6.3), and the parent ISCO `2512`. |
| T03 | — | ESCO skill `http://data.europa.eu/esco/skill/ccd0a1d9-afda-43d9-b901-96344886e14d` has the English preferred name "Python (computer programming)". |
| T04 | — | The number of distinct `(conceptUri, lang, kind, text)` names loaded equals the count computed by the test from the files (newline splitting done by the test itself). |
| T05 | — | O*NET `15-1252.00` exists with the title "Software Developers". `job_titles.csv` names include "Software Engineer" as `onet_alt_title`. The concept counts are 1,016 occupations and the distinct examples count from the file. |
| T06 | — | Crosswalk `esco_onet`: 7,706 resolvable rows; crosswalk `isco08_onet`: 921 rows (#260); 1 row (the trailer note) reported in `counts.unresolved_empty_code`, as a count or a list (#202). The validation status for this source treats empty codes as reported, not failed, because the file itself has them. Any other unresolved code fails. |
| T07 | M | Generated ESCO file with an extra unknown column → `load` stops with a message naming the column. |

---

## P0-S09: Organizations: GLEIF, ELF, ROR

### GLEIF (`gleif`)

`fetch` reads `https://goldencopy.gleif.org/api/v2/golden-copies/publishes/latest`, takes the `lei2` and `rr` full-file CSV URLs, and uses `publish_date` as the version (reference-data-setup §4.6).

Columns are verified by T01 against the downloaded file. The loader uses only:

- `LEI`
- `Entity.LegalName`, `Entity.LegalName.xmllang`
- `Entity.OtherEntityNames.OtherEntityName.<n>`, plus its `.type` and `.xmllang`
- `Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName.<n>`, plus its `.type`
- `Entity.LegalAddress.Country`
- `Entity.LegalForm.EntityLegalFormCode`
- `Entity.EntityStatus`
- `Registration.RegistrationStatus`

**Any of these missing → stop and ask.**

Rules:

- concept `gleif_lei`; `external_id` = LEI
- names:
  - legal name → `gleif_legal`
  - other names → `gleif_<type>`, e.g. `gleif_PREVIOUS_LEGAL_NAME`
  - transliterated names → `gleif_translit_<type>`
- attributes: `country`, `elf`, `entity_status`, `registration_status`
- status: `RegistrationStatus` in (`RETIRED`, `ANNULLED`, `DUPLICATE`, `MERGED`) → `deprecated`; otherwise active. LEIs are never removed (research.md §3).
- relationships file `rr`: rows with relationship type `IS_DIRECTLY_CONSOLIDATED_BY` and `Relationship.RelationshipStatus` `ACTIVE` → `Rel(type='parent')` from child to parent; `INACTIVE` ones are kept in attributes only (#258). Other types are stored in attributes only. T01 lists the distinct relationship types.

Memory: the 3.47M-row file is streamed with `csv.reader` over the zip member, never loaded fully (D12). Batches of 50,000 records go to COPY.

### ELF (`gleif_elf`)

Header verified 2026-10-20:

```text
"ELF Code","Country of formation","Country Code (ISO 3166-1)","Jurisdiction of formation",
"Country sub-division code (ISO 3166-2)","Entity Legal Form name Local name","Language",
"Language Code (ISO 639-1)","Entity Legal Form name Transliterated name (per ISO 01-140-10)",
"Abbreviations Local language","Abbreviations transliterated","Date created YYYY-MM-DD (ISO 8601)",
"ELF Status ACTV/INAC","Modification","Modification date YYYY-MM-DD (ISO 8601)","Reason"
```

ELF rows are reference data for org-name normalization (legal-suffix stripping in tier 1, P2-S03). They are **not** entities. They are loaded into `ref.legal_form(elf_code, country, lang, local_name, translit_name, abbreviations text[], status)` (migration `stdref/0004_legal_form.sql`; 0003 is taken by #179, #258).

### ROR (`ror`)

File: the v2 JSON in the zip.

- concept `ror_org`; `external_id` = the full ROR URL `https://ror.org/…` (#258)
- names from `names[]` by `types`: `ror_display` → `ror_display`, `label` → `ror_label`, `alias` → `ror_alias`, `acronym` → `ror_acronym`; a name with several types gives one name per type (#258); `lang` from the record
- attributes: `country` (`locations[0].geonames_details.country_code`), `domain` (from `links[type=website]`, normalized with offline tldextract (02 §1.1) to the registered domain), `lei`/`wikidata` from `external_ids` when present
- status from `status`: `active` → active; `inactive`/`withdrawn` → deprecated
- relations of `type` `parent` → `Rel(parent)`

T01 asserts the JSON keys `id`, `names`, `status`, `locations`, `links`, `external_ids` and `relationships` exist. Otherwise stop and ask.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Columns and keys as listed, distinct relationship types, distinct other-name types (listed in evidence). Then loads the release and checks a rule-derived outcome (#203). GLEIF version folder = the newest with a `MANIFEST.json`; the ROR reader takes the one `.json` member without `schema_v1`, else fails naming the members (#206). |
| T02 | — | LEI `INR2EJN1ERAN0W5ZP974` exists with the legal name "MICROSOFT CORPORATION" and country `US`. LEI `8945006U6W5TYUM16C74` exists (Microsoft India Corporation) and is a different concept (ground-truth-guide §6.3). |
| T03 | — | The GLEIF concept count equals the file's data rows (the test counts with `csv` over the zip). The ROR count equals the JSON array length (144,717 for v2.14 per reference-data-setup §4.7; the test computes it rather than trusting the number). |
| T04 | — | Peak RSS of the `load --source gleif` process stays below 2 GB. Measured by a wrapper process that runs the command and reports `resource.getrusage(RUSAGE_CHILDREN).ru_maxrss` (KiB, the number GNU time prints, #204); "2 GB" = 2,000,000,000 bytes; the evidence records the number. |
| T05 | — | `ref.legal_form` row count equals the ELF file's data rows. No release status is asserted (#206). |
| T06 | M | Generated small GLEIF, ROR and ELF releases: the status rules, the `ACTIVE`-only parent rule and the name-kind rules (`gleif_<type>`, `gleif_translit_<type>`, `ror_<type>`, one name per ROR type) give the expected statuses, parents and kinds, and the ELF rows load into `ref.legal_form`; the three loaders are in `MUTATE.txt` (#205, #258). |

---

## P0-S10: GeoNames

Files: `allCountries.zip`, `alternateNamesV2.zip`, `hierarchy.zip`, `admin1CodesASCII.txt`, `admin2Codes.txt`, `countryInfo.txt`, `readme.txt`. The column layout comes from `readme.txt` and is checked by T01, which parses the readme's column list.

Rules:

- One concept `geonames_feature` per row of `allCountries`; `external_id` = geonameid.
- Names: `name` → `geonames_name`; `asciiname` → `geonames_ascii`.
- Alternate names from `alternateNamesV2` (columns `alternateNameId, geonameid, isolanguage, alternate name, isPreferredName, isShortName, isColloquial, isHistoric, from, to`):
  - The rules apply in this order; the first match wins; one name per row, duplicates kept (#208).
  - empty `alternate name` → **excluded**, counted in `counts.excluded` (#210); `counts.excluded` also counts the link/wkdt/post rows (#259)
  - `isolanguage` in (`link`, `wkdt`, `post`) → **excluded** (#125)
  - `iata`, `icao`, `unlc`, `abbr` → kind `geonames_code_<x>` (trusted code)
  - `isColloquial = 1` → `geonames_colloquial` (untrusted)
  - `isHistoric = 1` → `geonames_historic` (untrusted)
  - otherwise `geonames_alt`, or `geonames_alt_preferred` / `geonames_alt_short` from the flags; with both flags set, `geonames_alt_preferred` (#259)
- Attributes: `country` (country code), `admin1`, `feature_code` = `<class>.<code>`.
- `population` is stored in the record content only and is never used for choosing (#9).
- Parents: `hierarchy.zip` rows of type `ADM` → parent. Without a row, the parent is derived from the admin1 code in `admin1CodesASCII` → the country.
- Country concepts come from `countryInfo.txt`:
  - The country row's `geonameid` links to the feature.
  - attributes `iso_alpha2`, `iso_alpha3`
  - names: the two ISO codes, kind `iso3166_code` (trusted code)
  - The concept_type for the country's geonameid is `geonames_country`. P0-S13 seeds it as entity type `country`; all others become `location`.
- Deletes and modifications files are Phase 3.

Streaming: `allCountries` has about 13M rows (not verified; the test counts). Records are written in batches, and the process memory is checked like P0-S09 T04.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | The readme column lists match the parser's column lists `standard.refdata.loaders.geonames.COLUMNS` (`{"allCountries": [...], "alternateNamesV2": [...]}`, names as `readme.txt` spells them, #209). |
| T02 | — | `2988507` is Paris, country `FR`, concept_type `geonames_feature`. `4717560` has country `US`. Neither record's attributes include a population. |
| T03 | — | No loaded name has the kind derived from `link`, `wkdt` or `post` (count 0). The count of names of kind `geonames_colloquial` equals the test's own count of rows that reach the colloquial rule in the listed order (5,171 in the 2026-10 file, #208). A seeded sample of 2,000 excluded rows is absent by text from their concept's names. |
| T04 | — | Every `countryInfo.txt` row has a `geonames_country` concept with `iso_alpha2` equal to the file value. Every ISO alpha-2 also validates in `pycountry` (test-only use, 02 §1.1), or in `pycountry.historic_countries` with a matching alpha-3 (`CS`, `AN`); `XK` (user-assigned) is the one named exception (#207). Other mismatches are listed and fail. |
| T05 | — | Peak RSS below 2 GB, as in P0-S09 T04 (#204). |
| T06 | M | Generated small release: the alternate-name rules in their order (excluded, codes, colloquial, historic, preferred/short, both flags) give the expected kinds, and `counts.excluded` equals the empty plus link/wkdt/post rows; the loader is in `MUTATE.txt` (#205, #259). |

---

## P0-S11: CPE, linguist, ISO 639-3, PSL

| Source | Rules |
|---|---|
| CPE (`cpe`) | The `nvdcpe-2.0.tar.gz` JSON feed. T01 asserts the keys (`products[].cpe.cpeName`, `titles[]`, `deprecated`, `deprecatedBy`). One concept `cpe_product` per distinct `vendor:product` (#125); versions are dropped. Names are untrusted (`cpe_derived_title` from titles with the version token removed, `cpe_derived_key` from `product` with `_` → space). Derived titles come from every title (deprecated and non-English included); the version is the title's last word; equal titles give one name. Quoted vendor and product values are stored unescaped (#263). Attributes: `vendor`, `product`. Status deprecated only if **all** of the product's CPE names are deprecated. |
| linguist (`linguist`) | `languages.yml`. One concept `linguist_language` per top-level key. Names: the key → `linguist_name`; each of `aliases` → `linguist_alias` (trusted, #125). `extensions` are not names. Attribute `type` (programming/markup/data/prose). |
| ISO 639-3 (`iso639_3`) | `iso-639-3.tab` (header verified). One concept `iso639_3_language` per `Id`. Names: `Ref_Name` → `iso639_ref_name`; codes `Id`, `Part2b`, `Part2t`, `Part1` (non-empty) → `iso639_code`. The name-index file is used only if handoff 02 delivers its verified URL; otherwise only `Ref_Name` is loaded. Retirements: the retirements table, if handoff 02 verified it, sets `deprecated` + `replaced_by`. |
| PSL (`psl`) | Not concepts. The file is stored and used by tldextract offline (02 §1.1). The load only validates that the file contains `// ===BEGIN ICANN DOMAINS===` and records `counts.icann_rules` and `counts.private_rules` (#263). |

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | CPE keys as above. The number of distinct `vendor:product` pairs (after NISTIR 7695 unescaping; `-` counts, #213) equals the test's own count. |
| T02 | — | linguist: concept `Python` has the trusted alias `python3` if `languages.yml` lists it. The test reads the YAML itself and compares the alias sets exactly for all languages. |
| T03 | — | ISO 639-3: `deu` has the reference name "German" and the codes `ger`, `deu`, `de`. The concept count equals the file's rows. |
| T04 | M | tldextract built by `norm.registered_domain(url)` returns `example.co.uk` for `https://www.example.co.uk/x`. It reads the newest `releases/psl/` folder with a `MANIFEST.json` under `STD_DATA_DIR` from `.env` (#211). A network-disabled run (the pinned `src_pg` image with `--network none` and read-only mounts) gives the same result, which proves it is offline. A cache keys on `STD_DATA_DIR` (#263). |
| T05 | — | A generated PSL release without `co.uk` makes `registered_domain` return `co.uk` for the same URL, which proves the release file is used (#211). |
| T06 | M | Generated small releases: CPE derived names, kinds and `vendor`/`product` attributes (with a quoted value, #263), "deprecated only if all"; linguist `type`; the PSL load check and counts. The loaders are in `MUTATE.txt` (#205, #212). ISO 639-3 retirements and name-index tests come with their files (handoff 02). |

---

## P0-S12: Wikidata extract and vocabulary loader

**Wikidata** (`wikidata`):

- One `.rq` file per property in `queries/wikidata/`: P4652, P4644, P8283, P4496, P3224, P1796, P2357, P1278, P6782, P1566, P856 and P249 (reference-data-setup §4.11). Each selects `?item ?id ?name (LANG(?name) AS ?lang)` over `rdfs:label` and `skos:altLabel`.
- They run against QLever (`https://qlever.dev/api/wikidata`, TSV). The fallback is WDQS, split by property.
- QLever usage terms are UNVERIFIED (handoff 02). **Gate:** this loader runs only after handoff 02 records them as the line `QLever terms: verified <date>, <URL>` in reference-data-setup.md §4.11, which the code reads (#214). T01 fails with that message until then.
- Files (#216): a query's property is the one `wdt:P…` in its text; it selects `?id` without `DISTINCT` and binds `?src` to `"label"` or `"alias"` in its UNION branches (#218); its TSV is `<P>.tsv`; the version is the newest `wikidata` folder with a `MANIFEST.json`.
- Output concept `wikidata_item`: `external_id` = QID; names kind `wikidata_label` / `wikidata_alias` from `?src` (all untrusted, #125); a malformed QID row is a documented exclusion in `counts.excluded` naming the QID, and the rest loads (#220); attributes = the external IDs found (e.g. `lei`, `ror`, `geonames_id`, `esco_uri`, `isco`, `nace2`, `naics`, `isic4`, `cip`, `website`, `ticker`).
- Wikidata items never create entities. They feed P0-S14 merge suggestions and later tier-1 candidate names.

**Vocabulary** (`std_vocab`, G-VOCAB):

- `std vocab load --file docs/vocab/seniority-function.yaml` loads the owner-approved list.
- The YAML format: a top-level list of items `{id, kind: seniority|job_function, label_en, definition, aliases: [{text, lang}], maps_to: [{authority, external_id}]}` (#222). Names: `(label_en, 'en', vocab_label)` and `(alias.text, alias.lang, vocab_alias)`. A `maps_to` target must exist as a loaded concept, else the load fails naming it. A duplicate `id` makes the load exit non-zero naming the id (#224).
- The draft from handoff 03 (`docs/vocab/seniority-function-draft.md`) is converted to this YAML by the agent of this step. **The owner approves the YAML** (event `vocab.approve`, owner-only command `std vocab approve --file F`, which requires the typed confirmation `approve vocab <sha256>`, #221; it records only the file's SHA-256, and `std vocab load` validates the items, #264). The draft does not exist yet: the owner runs handoff 03 first (#223).
- Labels are trusted; aliases are trusted (approved by the owner).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Gate check: without the `QLever terms: verified` line in reference-data-setup.md §4.11, `std refdata fetch --source wikidata` exits non-zero with "QLever terms unverified". Rewritten in a `TEST` commit when the gate opens (#214). |
| T02 | — | The committed `.rq` files are checked statically (#215), and the owner's fetched release loads: TSV header `?item ?id ?name ?lang ?src`; row counts in `counts.per_property = {"P4652": n, …}` (#217). |
| T03 | M | Generated TSV with a malformed QID → reported, not loaded. |
| T04 | — | A generated release loads: every item is a concept with its TSV names, every kind is `wikidata_label` or `wikidata_alias` (#219). `trusted = false` after seeding is checked in P0-S13 T08. |
| T05 | — | G-VOCAB. `std vocab load` without a recorded `vocab.approve` event for the same file SHA-256 fails with "owner approval missing". |
| T06 | — | After approval, every YAML item exists as a concept with its names. |
| T07 | M | A YAML item with a duplicate `id`: `std vocab approve` of the file succeeds, and the load exits non-zero naming the id (#224, #264). |
| T08 | — | Wikidata attribute names per property match the list above; P4652 and P4644 both map to `esco_uri` (#225, #264). |
| T09 | — | A YAML item whose `maps_to` target is not a loaded concept: the load exits non-zero naming the target (#222, #264). |
| T10 | — | Every loaded vocabulary concept stores its `definition` (#264). |

---

## P0-S13: Seeding: entities, attach, links, trust (#112–#115, #124, #125)

**File `refdata/seed.py`** (core). `std refdata seed` is idempotent. Each run records **one** `entity.seed` event per (authority, release) with the counts. Entity IDs are allocated before the event (P0-S05), so the event payload carries the full list of IDs as a range list.

### Seed table (#113)

| Entity type | Seed concept types | Subtype |
|---|---|---|
| skill | `esco_skill` | `esco_skill` |
| occupation | `esco_occupation`; `isco_group` (parent entities); `onet_occupation` (attach or own) | `esco_occupation` / `isco_group` / `onet_occupation` |
| job_title | none (created only through review, #114) | — |
| field_of_study | `cip_code`; `iscedf_field` (broad parents) | `cip` / `iscedf` |
| industry | `isic5_code`; `isic4_code`, `nace2_code`, `nace21_code`, `naics2022_code`, `naics2017_code` (attach via 1:1 chain, else own) | per authority |
| organization | `gleif_lei`, `ror_org` | `legal_entity` / `institution` |
| technology | `linguist_language`, `cpe_product`, `onet_software` | per authority |
| location | `geonames_feature` (not countries) | `feature_code` |
| country | `geonames_country` | — |
| language | `iso639_3_language` | — |
| seniority, job_function | `std_vocab` items | — |

ISCO groups get entity type `occupation`, subtype `isco_group`. ESCO occupations get a `parent` relation to their ISCO unit group's entity.

ISCED-F fields get entity type `field_of_study`, subtype `iscedf`. CIP codes link to ISCED-F only if an official crosswalk exists. None is in the sources, so there is no automatic link (the seed table says "broad parents"; without an official CIP↔ISCED-F table, the parent link is created only through review, and the plan does not invent one).

### Attach algorithm (`refdata/crosswalk.py`, core)

1. Build an undirected bipartite graph per crosswalk `source_code` over concept IDs.
2. A pair (a, b) is **1:1** iff degree(a) = 1 and degree(b) = 1 **within that crosswalk file** (#112).
3. A chain from a non-seed concept c to a seed concept s, through crosswalks k1…kn, attaches iff every hop is 1:1 in its own file **and** the path is unique (#124).

   Chains considered, in this order:
   - industry: `nace2 →(nace2_isic4) isic4 →(isic4_isic5) isic5`
   - `naics2022 →(naics2022_naics2017) naics2017 →(naics2017_isic4) isic4 →(isic4_isic5) isic5`
   - `isic4 →(isic4_isic5) isic5`
   - `nace21 → isic5`, only if handoff 02 delivers an official NACE 2.1↔ISIC 5 table
   - occupation: `onet →(esco_onet) esco`
4. Attached → `entity_external_map(entity_id of s, concept c, match_type 'exact', via 'crosswalk:<code>' or 'chain:<codes>')`. c's names are added to s's entity with c's kinds and trust.
5. Not attached → c gets its own entity. For every crosswalk pair it is in, an `entity_relation(relation_type 'crosswalk', match_type NULL, source_code)` is added in both directions as one row each, with subject = c's entity and object = the other side's entity, once both exist.
6. Each seed concept → one entity, plus `entity_external_map(..., 'exact', 'seed')`.
7. Attributes → `entity_attribute`.
8. Concept parents → `entity_relation(parent)` between the entities. Parents in other authorities use `Rel(parent)`.

### Trust table (#115, #125)

Every source `kind` maps to a `name_type` and `trusted`. **A kind not in this table fails seeding** ("unknown name kind <k>: add it to the trust table after owner decision").

| kind | name_type | trusted |
|---|---|---|
| esco_preferred | common | yes |
| esco_alt | alias | yes |
| esco_hidden | alias | **no** |
| isco_title | common | yes |
| isco_code, isic_code, cip_code, naics_code, iscedf_code, isced_code, iso639_code | code | yes |
| isic_title, cip_title, naics_title, iscedf_name, isced_name, onet_title | common | yes |
| onet_alt_title | alias | yes |
| onet_short_title | short | yes |
| onet_reported_title | alias | **no** |
| naics_index | alias | **no** |
| onet_software_name | common | yes |
| gleif_legal | legal | yes |
| gleif_ALTERNATIVE_LANGUAGE_LEGAL_NAME | legal | yes |
| gleif_translit_AUTO_ASCII_TRANSLITERATED_LEGAL_NAME (and any `gleif_translit_*` of a legal name) | legal | yes |
| gleif_PREVIOUS_LEGAL_NAME | former | **no** |
| gleif_TRADING_OR_OPERATING_NAME | alias | **no** |
| ror_display | common | yes |
| ror_label | common | yes |
| ror_alias | alias | yes |
| ror_acronym | abbreviation | **no** |
| geonames_name, geonames_ascii, geonames_alt, geonames_alt_preferred | common | yes |
| geonames_alt_short | short | yes |
| geonames_code_iata, geonames_code_icao, geonames_code_unlc, geonames_code_abbr | code | yes |
| iso3166_code | code | yes |
| geonames_colloquial, geonames_historic | alias / former | **no** |
| cpe_derived_title, cpe_derived_key | alias | **no** |
| linguist_name | common | yes |
| linguist_alias | alias | yes |
| iso639_ref_name | common | yes |
| wikidata_label, wikidata_alias | alias | **no** (not attached to entities in v1; kept on the concept for tier 1) |
| vocab_label | common | yes |
| vocab_alias | alias | yes |

GLEIF other-name types that T01 of P0-S09 finds and that are not in this table → stop and ask.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | Attach algorithm on generated graphs (Hypothesis): for random bipartite graphs, attached pairs are exactly the degree-1/degree-1 pairs; for random 3-hop chains, attached iff every hop is 1:1. |
| T02 | — | Full data. The number of O*NET occupations attached to ESCO entities equals the test's own count of 1:1 pairs in `ESCO_to_ONET-SOC.xlsx` (16 as of 2026-10-20, #123). All other O*NET occupations have their own entities with `crosswalk` relations. |
| T03 | — | O*NET `15-1252.00` is **not** attached (it has several ESCO partners). Its entity has crosswalk relations to the ESCO "software developer" entity. |
| T04 | — | Every seed concept has exactly one current exact `entity_external_map` row, and no concept has two (unique index). |
| T05 | — | Every distinct `source_kind` in `entity_name` appears in the trust table, and its `trusted` flag equals the table. The test holds its own copy of the table and compares row by row. |
| T06 | — | Countries: every `geonames_country` concept → entity type `country`, with `iso_alpha2` and `iso_alpha3` attributes. No `geonames_country` is also a `location` entity. |
| T07 | — | Idempotent: a second `std refdata seed` creates 0 entities, 0 names and 0 relations (counts equal), and records no new `entity.seed` event, or one with all counts 0. |
| T08 | — | Wikidata names: 0 rows in `entity_name` with `source_kind LIKE 'wikidata%'`. |
| T09 | — | Chains: every attached industry concept's path is recorded in `via`. A generated n:m hop in a copy of a crosswalk (test-generated release) prevents attachment. |
| T10 | — | `ref.entity_id_seq` value ≥ max(entity_id), and no entity_id is below any ID recorded as allocated in earlier events (never reused, D33). |

Red team: RT-DATA-01 (duplicate attaches), RT-DATA-02 (trust flags for unknown kinds).

---

## P0-S14: Merge suggestions

**File `refdata/merge_suggest.py`.** Merge suggestions go into stdwork. The migration `stdwork/0002_merge_suggestion.sql` adds:

```sql
CREATE TABLE work.merge_suggestion (
  suggestion_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  entity_a bigint NOT NULL, entity_b bigint NOT NULL,           -- a < b
  reason text NOT NULL CHECK (reason IN ('wikidata_shared_item','identical_trusted_name')),
  evidence jsonb NOT NULL,
  status text NOT NULL CHECK (status IN ('open','accepted','rejected')) DEFAULT 'open',
  event_id bigint NOT NULL REFERENCES work.decision_event,
  UNIQUE (entity_a, entity_b, reason),
  CHECK (entity_a < entity_b)
);
CREATE TABLE work.relation_suggestion (
  suggestion_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  subject_id bigint NOT NULL, object_id bigint NOT NULL,
  relation_type text NOT NULL CHECK (relation_type IN ('parent','skill_technology')),
  reason text NOT NULL CHECK (reason IN ('statcan_cip_iscedf','name_similarity','skill_technology_name')),
  score numeric,
  evidence jsonb NOT NULL,
  status text NOT NULL CHECK (status IN ('open','accepted','rejected')) DEFAULT 'open',
  event_id bigint NOT NULL REFERENCES work.decision_event,
  UNIQUE (subject_id, object_id, relation_type, reason)
);
```

Rules:

- **Wikidata.** A Wikidata item whose attributes link two concepts of the same entity type that belong to **different** entities → a suggestion (e.g. an item with both `lei` and `ror`).
- **CIP → ISCED-F parent proposals (#129).** For every CIP 2020 code reachable through `cip2010_cip2020` and a StatCan row, propose a `parent` relation from the CIP entity to the ISCED-F entity, with evidence `{statcan_row, partial}`. CIP 2020 codes with no StatCan row get one proposal: the ISCED-F detailed field whose trusted name has the highest pg_trgm `similarity(norm_name)`. There is no cut-off: every such code gets its top-1 proposal, and the score is stored so the review queue can sort by it. A score of 0 means no proposal. The proposals go to `work.relation_suggestion` (same shape as `merge_suggestion`, plus `relation_type`). Nothing is linked until a reviewer approves (P2-S07).
- **Skill ↔ technology proposals (D7).** For every skill entity, take its English trusted names with any trailing parenthetical removed (`"Python (computer programming)"` → `"python"`). If that equals a trusted name of exactly one technology entity, a `skill_technology` proposal is created, reason `skill_technology_name`. The review decides (P2-S07). Nothing links automatically.
- **Identical names.** Two entities of the same type with the same trusted `norm_name`, from different authorities → a suggestion. This covers the three "Python" technology entities (#112).
- Location and organization identical names are **not** suggested; same-name places and companies are normally different.
- One `merge.suggest` event per run, with the counts. Suggestions are reviewed in P2-S07. Nothing merges here.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | After seeding with linguist, CPE and O*NET: a suggestion exists between the linguist `Python` entity and the O*NET software entity named "Python" (both trusted). CPE entities are untrusted, so the CPE `python:python` entity is **not** in an identical-name suggestion. |
| T02 | — | 0 suggestions with an entity type of `location` or `organization` and reason `identical_trusted_name`. |
| T03 | — | 0 rows in `ref.entity_redirect` after this step. |
| T04 | — | A second run adds 0 suggestions. |
| T06 | — | D7: a `skill_technology` proposal exists between the ESCO skill `ccd0a1d9…` ("Python (computer programming)") and the linguist `Python` entity, if the oracle finds exactly one technology with the trusted name "python"; otherwise the oracle's result is expected. |
| T05 | — | CIP proposals: every proposal with reason `statcan_cip_iscedf` traces to a StatCan row in evidence. Every CIP 2020 code without a StatCan row has at most one `name_similarity` proposal. 0 `parent` relations between CIP and ISCED-F entities exist in `ref.entity_relation` after this step. |

---

## P0-S15: `public_api` views and `stdref_reader` (D20b)

The file `sql/public_api/v1.sql` is applied by the migration `stdref/0004_public_api_v1.sql`:

```sql
CREATE SCHEMA public_api;
CREATE FUNCTION public_api.resolve(id bigint) RETURNS bigint LANGUAGE sql STABLE AS $$
  WITH RECURSIVE r(eid, depth) AS (SELECT id, 0 UNION ALL
    SELECT d.new_entity_id, r.depth + 1 FROM r JOIN ref.entity_redirect d ON d.old_entity_id = r.eid WHERE r.depth < 100)
  SELECT eid FROM r ORDER BY depth DESC LIMIT 1 $$;
CREATE VIEW public_api.entity AS
  SELECT e.entity_id, public_api.resolve(e.entity_id) AS current_entity_id, e.entity_type, e.subtype, e.status, e.version
  FROM ref.entity e;
CREATE VIEW public_api.entity_name AS
  SELECT public_api.resolve(n.entity_id) AS entity_id, n.name, n.lang, n.name_type, n.trusted
  FROM ref.entity_name n WHERE n.valid_to IS NULL AND n.scope_binding_id IS NULL;
CREATE VIEW public_api.entity_relation AS
  SELECT public_api.resolve(subject_id) AS subject_id, relation_type, public_api.resolve(object_id) AS object_id, match_type
  FROM ref.entity_relation WHERE valid_to IS NULL;
CREATE VIEW public_api.external_id AS
  SELECT public_api.resolve(m.entity_id) AS entity_id, a.code AS authority, c.external_id, m.match_type
  FROM ref.entity_external_map m JOIN ref.external_concept c USING (concept_id) JOIN ref.authority a USING (authority_id)
  WHERE m.valid_to IS NULL;
CREATE VIEW public_api.redirect AS SELECT old_entity_id, public_api.resolve(old_entity_id) AS current_entity_id FROM ref.entity_redirect;
CREATE VIEW public_api.contract_version AS SELECT 1 AS major, 0 AS minor;
REVOKE ALL ON SCHEMA ref FROM stdref_reader;
GRANT USAGE ON SCHEMA public_api TO stdref_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public_api TO stdref_reader;
GRANT EXECUTE ON FUNCTION public_api.resolve(bigint) TO stdref_reader;
```

Rules:

- Scoped aliases (`scope_binding_id` not null) are internal to our bindings, so they are excluded from the public view.
- Contract changes create a new `v2.sql` schema version. They never edit `v1` in place.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | As `stdref_reader`: `SELECT` on each view works. `SELECT` on `ref.entity` fails with "permission denied". `INSERT` into any view fails. |
| T02 | M | Merge chain: the test creates entities A, B and C with redirects A→B and B→C through the outbox. `public_api.redirect` shows A→C and B→C, and `entity_name` rows of A appear under C. |
| T03 | M | A redirect cycle cannot be created: inserting C→A through the merge handler fails (the check is in P3-S05; here the view's depth limit of 100 ends a cycle without hanging, with a 5 s statement timeout in the test). |
| T04 | — | `public_api.contract_version` = (1, 0). |

---

## P0-S16: Discovery and profiling (D2, D12, X0.2)

**Files `profile/discover.py` and `profile/profile.py`.** `std profile run --db NAME` (either case, #226).

Steps:

1. **Connect.** Use `SRC_<NAME>_*`. Register `work.source_db` if new.
2. **Discover.**
   - PostgreSQL: `information_schema.columns` for all schemas except `pg_catalog`, `information_schema` and `pg_toast`. Text-like types only: `text`, `character varying`, `character`, `json`, `jsonb`, and arrays of these.
   - ClickHouse: `system.columns` for the database. Types `String`, `FixedString`, `LowCardinality(String)`, `Nullable(...)` of these, and `Array(String)`.
3. **Per column, read-only.** PostgreSQL uses a read-only transaction (`SET TRANSACTION READ ONLY`). ClickHouse uses `readonly=1` settings on the query.
   - `row_count`:
     - PG: `reltuples` from `pg_class`. If below 10,000,000, an exact `count(*)` too, recorded with `row_count_exact`.
     - CH: `system.parts` sum of rows (exact).
   - Distinct values are streamed: `SELECT col, count(*) FROM t GROUP BY col`. PG uses a server-side named cursor with itersize 10,000; CH uses `query_row_block_stream`. In one pass the stream computes:
     - `distinct_count` (distinct non-NULL values, blanks included), `null_count` (NULL rows), `blank_count` (non-NULL rows blank by `norm.is_blank`); JSON compared as text, arrays as whole values (#227). Shares below are over the distinct non-NULL values, unrounded (#230, #231). A ClickHouse column's `schema_name` is the database name (#228).
     - the length percentiles (p50/p95 from an exact histogram over lengths 0…10,000, with longer lengths bucketed)
     - `json_array_share`: the share of distinct values whose stripped form starts with `[`, ends with `]` and `json.loads` gives a list
     - `delimiter_candidates` for `,` `;` `|`: the share of distinct values containing the delimiter
     - `suspect_invalid_share`: the share of distinct values that are longer than 120 characters or have more than 12 tokens, in columns whose name matches the name heuristics of P1-S03 (these heuristics are shared code, `bindings/heuristics.py`, created here and reused there)
   - `languages`: lingua on a deterministic sample. It takes the first 2,000 distinct non-blank values ordered by `md5(value)`, a fixed rule that needs no randomness and gives the same sample on every run.
4. **No values are stored**, only the aggregates in `work.profile_column`.
5. **Memory.** The stream never holds more than one block. The process RSS cap is checked by T05.

### Contract tests

Fixtures: the test generates tables in `src_pg` and `src_ch` with known distributions: N distinct values, M nulls, K blanks, J JSON arrays, delimiters, long descriptions, and hostile identifiers for schema, table and column names.

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Every count in `profile_column` equals the test's own SQL count on the fixture tables, for PG and CH. Only text-like columns are profiled, a second PG schema is included, and the `source_db` row exists (#235). |
| T02 | — | Hostile names (`gen.hostile_identifier`) are profiled without error and appear verbatim in `profile_column`. |
| T03 | — | The source DB is unchanged: the PG `pg_stat_user_tables` write counters and the CH `system.query_log` write kinds are unchanged and 0 (03 §10 method). |
| T04 | — | With a fixture user that has only `SELECT`: the profile completes. With a user lacking `SELECT` on one table: that table is reported in `work.profile_run.error` as `error: permission denied` plus the table name, with no `profile_column` row, and the other tables complete. That user gets REFERENCES (PG) / SHOW COLUMNS (CH) on it so it is discovered; ClickHouse users also get `SELECT ON system.parts`. PG and CH (#229). |
| T05 | — | A column with 2,000,000 distinct 100-byte values, PG and CH: process peak RSS < 500,000,000 bytes (measured as P0-S09 T04, #204), and `distinct_count` = 2,000,000 (#232). |
| T06 | M | `json_array_share` and the delimiter shares are computed correctly on generated small inputs (Hypothesis over value lists, 200 examples; if the mutation gate stalls, the plan names a pure share function, #233). |
| T07 | — | The language sample is deterministic: 6,000 distinct values, rows rewritten in another order between two runs, identical `languages` JSON with two-letter keys, positive counts and a sum ≤ 2,000 (#234). |
| T08 | M | Length percentiles and histogram, and `suspect_invalid_share`, on generated inputs (#236). `MUTATE.txt` keeps `bindings/heuristics.py` (#237). |

---

## P0-S17: Phase-0 exit (X0.1–X0.3) and read-only acceptance

**Gate G-SRC** for T04 only.

`std refdata status --report` writes `evidence/P0-S17/refdata.json` with:

- per authority: active version, sha256, counts
- per entity type: entity count, current-name count, trusted-name count, and **vector-candidate name count**, the current names of entity types with `uses_vectors = true` (X0.3)
- `pg_database_size('stdref')`, `pg_database_size('stdwork')`, and the top 10 relations by `pg_total_relation_size` (X0.3)

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | X0.1. For every source in reference-data-setup §1 except the gated ones (ESCO before G-ESCO, NACE before G-NACE, Wikidata before the handoff-02 terms): an active release exists, and its `sha256` equals `sha256(SHA256SUMS)` recomputed by the test. Gated sources are listed as "gated" with the gate name. **The phase cannot exit while any gate is open; T01 fails then, listing the gates.** |
| T02 | — | X0.3. `refdata.json` exists, every number in it equals the test's own SQL, and the vector-candidate count is reported per type. |
| T03 | full_verify | A full `scripts/verify.sh` run passes with 0 skipped. |
| T04 | — | Acceptance (03 §10). For every `SRC_*` database: `std profile run` completes in mode R, the no-write proof holds, and `evidence/acceptance-<date>/<db>.json` has a profile summary (counts only) per database (X0.2). |
