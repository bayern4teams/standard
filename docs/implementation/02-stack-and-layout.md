# Stack, repository layout, configuration and CLI

Everything here is fixed by decisions #22, #55, #56, #102–#110 and #117. An agent that needs something not listed here stops and asks the owner (AGENTS.md F7).

## 1. Pinned versions

### 1.1 Python and packages

Python **3.13** (any patch release; #141), managed with **uv**. Commands use `--python 3.13`; `verify.json` records the exact patch version. uv 0.12.17 offers 3.13.15 as its newest 3.13 download (checked 2026-10-21); the cloud uses the image's 3.13.16. `pyproject.toml` pins exact versions (`==`) and `uv.lock` is committed.

Versions were checked on PyPI on 2026-10-20. Before pinning, run `uv pip compile` and then `uvx pip-audit`. A reported advisory stops the step, and the owner is asked.

| Package | Version | Licence | Used for |
|---|---|---|---|
| psycopg[binary,pool] | 3.3.6 (pool 3.3.3) | LGPL-3.0 (#103) | PostgreSQL: server-side cursors, COPY, pool |
| pgvector | 0.5.1 | MIT | `register_vector` for halfvec |
| clickhouse-connect | 1.11.0 | Apache-2.0 | ClickHouse over HTTP |
| pydantic | 2.14.1 | MIT | record and config models |
| pydantic-settings | 2.16.0 | MIT | `.env` loading |
| httpx | 0.28.1 | BSD-3 | model servers, Argilla REST, libpostal |
| tenacity | 9.2.1 | Apache-2.0 | retries with backoff and jitter |
| pyyaml | 6.0.3 | MIT | linguist `languages.yml` |
| openpyxl | 3.1.5 | MIT | xlsx files (ISIC, NAICS, crosswalks) |
| lxml | 6.1.3 | BSD-3 | SDMX XML (ISCED) |
| pyarrow | 26.0.0 | Apache-2.0 | Arrow inserts into ClickHouse |
| rapidfuzz | 3.14.6 | MIT | lexical scores in tier 1 |
| lingua-language-detector | 2.2.0 | Apache-2.0 | language hints in profiling |
| anyascii | 0.3.3 | ISC | transliteration key in tier 1 |
| tldextract | 5.4.0 | BSD-3 | domain normalization, **offline**: always constructed with `suffix_list_urls=()` and the PSL file from `releases/psl/<version>/` |
| pycountry | 26.2.16 | LGPL-2.1 (#103) | ISO 3166 alpha-2 ↔ alpha-3 checks in tests only (GeoNames `countryInfo` is the data source) |
| regex | 2026.9.29 | Apache-2.0 | Unicode-aware tokenization |
| numpy | 2.5.4 | BSD-3 | numeric arrays |
| scipy | 1.18.1 | BSD-3 | `scipy.stats.beta.ppf` (Clopper-Pearson) |
| scikit-learn | 1.9.1 | BSD-3 | `IsotonicRegression` (calibration in the benchmark) |
| argilla | 2.8.0 | Apache-2.0 | review adapter only (extra `review`) |

Dev group:

| Package | Version | Licence |
|---|---|---|
| pytest | 9.1.1 | MIT |
| pytest-xdist | 3.8.0 | MIT |
| pytest-timeout | 2.4.0 | MIT |
| hypothesis | 6.170.5 | MPL-2.0 |
| coverage | 7.16.2 | Apache-2.0 |
| mutmut | 3.8.0 | BSD-3 |
| testcontainers[postgres,clickhouse] | 4.15.0 | Apache-2.0 |
| ruff | 0.17.1 | MIT |
| mypy | 2.4.0 | MIT |
| playwright | 1.64.0 | Apache-2.0 |
| pip-audit | 2.10.1 (run through `uvx`, not a project dependency) | Apache-2.0 |

Playwright is used only for the browser XSS attack test that #105 requires. Its browser is downloaded once with `uv run playwright install chromium` into the Playwright cache outside the repo.

Not used, with reasons: SQLAlchemy and alembic (#102), the openai SDK (plain httpx is enough), cleanco and fingerprints (the GLEIF ELF list is the authoritative suffix source, AGENTS.md C2), Redis, Spark and MinIO (design.md §2).

### 1.2 Docker images

Checked on Docker Hub on 2026-10-20. Pin by **digest**: `image@sha256:...`.

| Role | Image | Digest |
|---|---|---|
| Reference DB (`stdref` + `stdwork`) | `pgvector/pgvector:0.8.7-pg17-trixie` | `sha256:7a7e9f22015b67edb4bef5c59daeebcd7e74bfa570df6ce60ae01237c8648a84` |
| Fixture source PostgreSQL (tests) | `postgres:16.15-trixie` | `sha256:ca0bd484cb98bf4b24eb1010e73fb3fcbd6714d240fbc1a10eea5b7dbecb641d` |
| Fixture source ClickHouse (tests) | `clickhouse/clickhouse-server:26.8.2.7` (= production) | `sha256:fa394da808cc53f76d0344429421d6c422a6ee85fe7450135c0e3cff4df9bcbb` |
| Argilla server and worker | `argilla/argilla-server:v2.8.0` | `sha256:6f4af8fcf4b809d25aa88a6a4f8838dbacab9296c83b055a9a58f1db7526431a` |
| Argilla search | `docker.elastic.co/elasticsearch/elasticsearch:8.17.0` | resolve in P0-S02 and record |
| Argilla internal DB | `postgres:14` (official compose) | resolve in P0-S02 and record |
| Test container reaper (testcontainers' Ryuk, #142) | `testcontainers/ryuk:0.8.1` (the default of testcontainers 4.15.0) | `sha256:bf3f74a47dee0acda89aba4b2fc9c7fdcf994a084db02a2d06566f07baae022e` |
| Argilla queue | `redis:7.4.6` | `sha256:a9cc41d6d01da2aa26c219e4f99ecbeead955a7b656c1c499cce8922311b2514` |
| libpostal | `normalization-libpostal:latest` (local only, #104) | image ID `46bd74b69bcd` (owner decision #295, 2026-12-06: supersedes `99103e2b82da`; config digest unchanged `673d476e6c91`, LIBPOSTAL-2) — the compose file pins it with `image: normalization-libpostal@sha256:<RepoDigest or ID>`, resolved in P0-S02 |

The official Argilla compose ([v2.8.0 file](https://raw.githubusercontent.com/argilla-io/argilla/v2.8.0/examples/deployments/docker/docker-compose.yaml)) uses `:latest` and unpinned `redis`. Our copy pins every image as above. Besides that, the only changes are moving credentials to `.env`, binding to 127.0.0.1 (#105), removing the Elasticsearch memory-lock limit (#133), and adding `-XX:+IgnoreUnrecognizedVMOptions` to `ES_JAVA_OPTS` and `CLI_JAVA_OPTS`, because the official file's ARM-only `-XX:UseSVE=0` stops the JVM on x86 (#170).

libpostal placement (#296): tests PREFER the long-running libpostal service on the benchmark box, via `STD_LIBPOSTAL_URL` in `.env` (untracked — the address is never committed), pinned by its `/health` `model_sha256` `736a25416fdec0cd187777690aa6d7d3d2880d9087f4ecb92796f3a373011558` — the same build as the image above, byte-identical outputs proven in #296. A set `STD_LIBPOSTAL_URL` whose service is not usable (health 200 + that sha required) fails the run; there is no silent fallback. The local image above is the documented fallback for machines without the service and stays pinned as above for it.

## 2. Repository layout (target)

```text
standard/
  pyproject.toml  uv.lock  .env.example  README.md  AGENTS.md  CLAUDE.md
  docker/
    refdb/      compose.yml  .env.example  init/01-databases.sql
    argilla/    compose.yml  .env.example
    libpostal/  compose.yml  .env.example
  src/standard/
    __init__.py
    cli.py                     # argparse entry point `std`
    config.py                  # pydantic-settings: Settings, SourceDbSettings, GpuSettings
    db/
      pg.py                    # connect(), cursors, advisory locks, copy helpers
      ch.py                    # ClickHouse client factory
      ident.py                 # identifier validation + quoting (PG and CH) — the ONLY place identifiers become SQL
      migrate.py               # numbered-SQL runner
    migrations/
      stdref/0001_core.sql …
      stdwork/0001_core.sql …
    events.py                  # decision_event writer, outbox, applier
    norm.py                    # norm_value(), tokens(), translit_key()
    refdata/
      sources.py               # SOURCE registry: id, url(s), cadence, licence, parser
      fetch.py                 # check/download/manifest/checksums
      stage.py                 # parse a release into staging tables
      loaders/<source>.py      # one module per source (esco, isco, onet, cip, iscedf, isced, isic, nace, naics, gleif, elf, ror, geonames, cpe, linguist, iso639_3, psl, wikidata, vocab)
      seed.py                  # entities from seed authorities (#112, #113, #124)
      crosswalk.py             # 1:1 detection, chains, typed links
      merge_suggest.py         # Wikidata + identical-name merge suggestions
    profile/
      discover.py              # list schemas, tables, columns (PG + CH)
      profile.py               # distinct counts, languages, multi-value, suspects
    bindings/
      detect.py                # column-type suggestions (D8)
      actions.py               # column actions + write-mode detection (D16, D19)
    values/
      stream.py                # distinct-value streaming (D12)
      split.py                 # multi-value splitting (D9)
    match/
      tier0.py  tier1.py  tier2.py  tier3.py  pipeline.py  policy.py
    models/
      client.py                # OpenAI-compatible: embeddings, rerank, chat (json_schema)
      systemone.py             # decision-model adapter (/v1/systemone)
      gpuqueue.py              # retries → work_queue (D28)
    writeback/
      ddl.py                   # DBA scripts (mode D) and own DDL (mode W)
      pg.py                    # chunked UPDATE … FROM, history, undo
      ch.py                    # std.map_<binding>, dictionary, ALIAS
      propagate.py             # D18
    review/
      argilla_adapter.py       # the ONLY module that imports argilla (#105)
      queue.py                 # review items, bulk confirm, alias growth
    audit/
      sample.py  stats.py  pause.py
    bench/
      harness.py  metrics.py  report.py
    release/
      diff.py  impact.py  apply.py  schedule.py
    entities/
      merge.py  split.py  pit.py   # pit = point in time
    ops/
      orphans.py  backup.py
  sql/
    public_api/v1.sql          # stdref public views (D20b), versioned contract
  queries/wikidata/*.rq        # SPARQL files (reference-data-setup.md §4.11)
  tests/
    conftest.py                # containers, pending-step handling — LOCKED
    pending.txt                # LOCKED except own-step removal
    contract/p<phase>_s<nn>/   # LOCKED contract tests
    unit/  property/           # implementer's extra tests (free)
    support/                   # shared test helpers — LOCKED (built in P0-S01)
  scripts/
    verify.sh                  # the single local proof command
    guards/                    # CI guards — LOCKED
    mutation_gate.py
  evidence/<step-id>/          # committed proof (counts, hashes, reports; no data values)
  docs/…
```

Core modules for the 90% mutation gate (#106):

- `events.py`, `norm.py`, `db/ident.py`, `db/migrate.py`
- `match/tier0.py`, `match/policy.py`
- `refdata/seed.py`, `refdata/crosswalk.py`
- `writeback/*`
- `audit/stats.py`, `audit/pause.py`
- `entities/*`
- `release/impact.py`, `release/apply.py`
- `review/queue.py`

All other modules have a 75% gate.

## 3. Configuration

### 3.1 Files

| File | Holds | In Git |
|---|---|---|
| `.env` (repo root, mode 600) | app settings, DSNs, source DBs, GPU URLs and key | **no** (`.gitignore`) |
| `.env.example` | same keys, empty or placeholder values, with a comment per key | yes |
| `docker/<service>/.env` and `.env.example` | container credentials and ports | `.example` only |

Setup commands are documented in `.env.example` (decision #30):

- `cp .env.example .env && chmod 600 .env`
- generate secrets with `openssl rand -base64 24 | tr -d '/+='`

The app refuses to start if `.env` is readable by group or others. It prints the fix: `chmod 600 .env`.

### 3.2 Keys (`.env.example`)

```text
# --- paths
STD_DATA_DIR=                     # releases/<source>/<version>/ live here (D24)
BACKUP_DIR=                       # pg_dump files (#122)
# --- reference server (docker/refdb)
STD_ADMIN_URL=postgresql://std_admin:@127.0.0.1:5433/postgres      # migrations only
STD_REF_URL=postgresql://std_app:@127.0.0.1:5433/stdref
STD_WORK_URL=postgresql://std_app:@127.0.0.1:5433/stdwork
STD_REF_READER_PASSWORD=          # password for role stdref_reader (D20b)
# --- input databases: one block per database, NAME = [A-Z0-9_]+
SRC_<NAME>_KIND=                  # postgres | clickhouse
SRC_<NAME>_HOST=
SRC_<NAME>_PORT=
SRC_<NAME>_DATABASE=
SRC_<NAME>_USER=
SRC_<NAME>_PASSWORD=
SRC_<NAME>_SECURE=false           # clickhouse: https
# --- GPU endpoint (owner starts the models; #107)
STD_GPU_API_KEY=
STD_EMBED_URL=                    # e.g. http://127.0.0.1:8001/v1
STD_EMBED_MODEL=
STD_RERANK_URL=
STD_RERANK_MODEL=
STD_DECISION_URL=                 # server exposing POST /v1/systemone
STD_DECISION_MODEL=
STD_LLM_URL=
STD_LLM_MODEL=
STD_GPU_CONNECT_TIMEOUT_S=5       # models.md §7
STD_GPU_READ_TIMEOUT_S=120        # models.md §7
STD_GPU_MAX_RETRIES=5
STD_GPU_MAX_CONCURRENCY=4         # starting value; tuned from P2 measurements, owner approves changes
# --- review (Argilla, docker/argilla)
STD_ARGILLA_URL=http://127.0.0.1:6900
STD_ARGILLA_API_KEY=
STD_ARGILLA_WORKSPACE=standard
# --- libpostal (docker/libpostal)
STD_LIBPOSTAL_URL=http://127.0.0.1:8090
# --- ground truth (read only; ground-truth-guide.md)
STD_GROUND_TRUTH_DIR=/home/bayern/Projects/ground-truth
```

Rules:

- Secrets are pydantic `SecretStr`. They are never logged, printed, written to evidence or put into exception messages.
- A guard test (P0-S01) greps the logs of the full test run for every secret value set in the test environment. Any hit fails the run. Logs copied into `evidence/` are redacted (03 §11, #201).
- The source-DB blocks are discovered by scanning `SRC_*_KIND` (D2). `NAME` becomes `source_db.name` in lower case.

## 4. CLI (`std`)

One `argparse` program with sub-commands. Every command:

- prints a one-line summary and exits non-zero on failure, with a message that says how to fix the problem (J11)
- takes `--actor <name> --actor-type human|agent|system` when it records a decision; the default is `system` for automatic jobs

Commands that are **owner-only** require `--actor-type human` and an interactive confirmation, typed exactly as the command prints it (e.g. `approve policy 7`). With no TTY, they exit with code 3 and the message "owner-only command: run it yourself in a terminal". Agents are told never to run them (00-README).

| Command | Step | What it does |
|---|---|---|
| `std db migrate [--target stdref\|stdwork\|all]` | P0-S04 | applies pending migrations |
| `std db status` | P0-S04 | lists applied and pending migrations and checksums |
| `std events apply` | P0-S05 | applies pending outbox events to `stdref` |
| `std refdata check [--source S]` | P0-S06 | compares remote versions with local ones (no download) |
| `std refdata fetch --source S [--version V]` | P0-S06 | download, SHA256SUMS, MANIFEST.json |
| `std refdata register-manual --source esco --version 1.2.1 --path P` | P0-S06 | registers a manually downloaded release (ESCO) |
| `std refdata load --source S --version V` | P0-S07…S12 | stage → validate → (first load) activate |
| `std refdata seed [--type T]` | P0-S13 | builds canonical entities (#112–#114, #124) |
| `std refdata status` | P0-S07 | active and staged releases per source |
| `std profile run --db NAME [--schema S]` | P0-S16 | discover + profile (read-only) |
| `std bindings suggest --db NAME` | P1-S03 | column-type suggestions |
| `std bindings list [--status S]` | P1-S03 | shows bindings |
| `std bindings confirm --binding ID --type T --format atomic\|json_array\|delimited:<sep>` | P1-S03 | human confirm (owner-only) |
| `std bindings reject --binding ID --reason R` | P1-S03 | human reject (owner-only) |
| `std bindings set-context --binding ID --context-sql FILE` | P1-S03 | the context query of a binding (owner-only) |
| `std writemode detect --db NAME` / `confirm --db NAME --mode D\|W\|R` | P1-S04 | D19 |
| `std actions suggest --binding ID` / `confirm --binding ID --add-id-columns --in-place` | P1-S04 | D16 |
| `std run --binding ID \| --db NAME [--tiers 0,1,2,3]` | P1-S06, P2 | streams distinct values and matches them |
| `std writeback plan --binding ID` | P1-S08 | prints the DDL script (mode D) and the counts |
| `std writeback apply --binding ID [--chunk-rows N]` | P1-S08/S09 | writes IDs and status (and in-place values) |
| `std writeback undo --binding ID --event EVENT_ID` | P1-S10 | restores from `write_history` |
| `std review push` / `std review pull` | P1-S12, P2-S07 | Argilla sync |
| `std audit draw --type T` / `pull` / `report --type T` | P1-S13 | 5% audit |
| `std audit resume --type T` | P1-S14 | owner-only (#118) |
| `std vocab approve --file F` | P0-S12 | owner-only; typed confirmation `approve vocab <sha256>` (#221) |
| `std vocab load --file F` | P0-S12 | loads the owner-approved seniority and function list (gate) |
| `std bench run --config FILE` / `report --run DIR` | P2-S09 | benchmark |
| `std policy approve --report DIR --type T` | P2-S10 | owner-only (D30a) |
| `std release daily` | P3-S01 | the daily check job (D23) |
| `std release impact --source S --version V` / `apply` | P3-S02…S04 | diff, impact, apply |
| `std entity show ID` / `at --value V --binding ID --date D` | P3-S07 | point in time (D33) |
| `std entity merge --from A --into B` / `split …` | P3-S05/S06 | through review only (owner-only CLI path) |
| `std ops orphan-check` | P3-S08 | nightly (D20a) |
| `std ops backup` / `std ops restore-test` | P3-S09 | #122 |

Scheduling is not part of the app: the owner's crontab calls `std release daily`, `std ops orphan-check` and `std ops backup`. The exact crontab lines are in [90-owner-actions.md](90-owner-actions.md). This follows D31 (runs are started by a person or another program).

## 5. Migrations runner (`db/migrate.py`)

- Files: `src/standard/migrations/<db>/<NNNN>_<slug>.sql`, where NNNN is 4 digits starting at 0001. Each file is one transaction, and the runner wraps it with `BEGIN`/`COMMIT`.
- Table `public.schema_migrations(version int primary key, slug text not null, sha256 text not null, applied_at timestamptz not null default now(), applied_by text not null)` in each database.
- Lock: `pg_advisory_lock(hashtext('std.migrate'))` for the whole run.
- An applied file whose checksum changed makes the runner abort with "migration NNNN was edited after it was applied; add a new migration instead".
- Downgrades do not exist: a fix is a new migration.
- `CREATE INDEX CONCURRENTLY` cannot run in a transaction. A file whose first line is `-- no-transaction` runs without a wrapper and may contain exactly one statement.

## 6. Coding rules (apply to every step)

1. **Identifiers.** Source schema, table and column names come from discovery and are untrusted. They reach SQL only through `db/ident.py`:
   - PostgreSQL: `psycopg.sql.Identifier`
   - ClickHouse: a function that quotes with backticks, doubles any backtick inside, and rejects NUL bytes and names longer than 255 bytes

   No f-string ever builds SQL from a discovered name. A guard (P0-S01) fails on `execute(f"` and on `.format(` inside an `execute(` call in `src/`.
2. **Values are always bound parameters** (PG `%s`; CH `{name:Type}` parameters).
3. **Transactions are short.** Streaming reads use server-side cursors in their own read-only transaction. Writes commit per chunk.
4. **Every state change of a decision writes a `decision_event` first** (D35, D20a), through `events.record()`.
5. **Times** are `timestamptz` in UTC. Python uses `datetime.now(UTC)`. Never use naive datetimes.
6. **Logging** uses the stdlib `logging` module, with JSON lines to stderr. It logs IDs and counts, never secrets and never full value lists.
7. **Errors**: every raised error message names the fix (J11).
8. **No new dependency** without the owner's yes and a pinned version (F7).
9. **Ponytail**: the simplest code that passes the locked tests. Deliberate limits get a `ponytail:` comment (E5).
