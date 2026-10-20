# Cloud capability report

Probe run: 2026-10-20 (scheduled firing). Session type `cloud_default`. Work dir `/tmp/probe`.
Repo branch at start: `claude/eloquent-lamport-hp8mcc` @ `efaafde`.

## 1. Summary table

| Check | Result | Evidence |
|---|---|---|
| Setup script ran | yes | `/tmp/cloud_setup.log` exists (13:10:00 to 13:11:20); env-manager: "Successfully executed init script" |
| graphify | yes | `/usr/local/bin/graphify`, 0.9.92 |
| graft | yes | `/opt/node22/bin/graft`, 0.23.0 (SessionStart hook said "not on PATH" before; it is on PATH in the shell) |
| codebase-memory-mcp binary | yes | `/usr/local/bin/codebase-memory-mcp`, 0.12.1 |
| refresh_graphs exit 0 | yes | `exit=0`, "all graphs up to date" |
| codebase-memory MCP tools in this session | no | no `mcp__codebase-memory-mcp__*` tool in my tool list |
| ponytail skills (6) | no | none in the skill list (expected) |
| root / sudo | yes | `uid=0(root)`, `sudo -n true` ok. CapEff `000001fffeffffff` lacks bit 24 (CAP_SYS_RESOURCE) |
| CPU | 4 | `nproc` = 4 |
| RAM limit | 15 GiB, no cgroup limit file | `free -g` total 15; `/sys/fs/cgroup/memory.max` and `cpu.max` absent (cgroup v1) |
| Free disk | 29 GB at start, 26 GB after images | `/dev/vda` 252G, 9.9G used at start; `/`, `/tmp`, `$HOME` are one filesystem |
| Python 3.13.16 via uv | partial | `uv python install 3.13.16` failed ("No download found"); `uv run --python 3.13.16 python -V` works using system `/usr/bin/python3.13` (3.13.16) |
| docker CLI | yes | 29.9.1 |
| docker daemon | yes, after manual start | not running at start; `sudo dockerd` in background was ready in about 4 s; no install needed. overlayfs, cgroup v1 |
| docker compose | yes | v5.6.0 |
| Image pgvector pulled | yes | 11 s, 660 MB on disk |
| Image postgres pulled | yes | 10 s, 642 MB |
| Image clickhouse pulled | yes | 21 s, 1.19 GB |
| Image argilla-server pulled | yes | 15 s, 885 MB |
| Image redis pulled | yes | 4 s, 175 MB |
| pgvector container queried | yes | vector 0.8.7, PostgreSQL 17.11 |
| postgres container queried | yes | PostgreSQL 16.15 |
| clickhouse container queried | yes | 26.8.2.7 |
| redis container queried | yes | PONG |
| Argilla stack | no | `docker compose up` exit 1: Elasticsearch failed to start, so no `/api/_status` answer in 300 s |
| testcontainers PG (pgvector digest) | yes | pgvector 0.8.7 |
| testcontainers CH (digest) | yes | ClickHouse 26.8.2.7 over HTTP 8123 |
| Ryuk needed off | no | first run, Ryuk enabled, succeeded (16 s) |
| mutmut 3.8.0 | partial | installed; `mutmut --version` has no version output and errors "Could not figure out where the code to mutate is" outside a project; version confirmed by `uv pip list` |
| Playwright Chromium | yes | playwright 1.64.0, Chrome Headless Shell 156.0.8078.4, h1 text printed `ok` |
| URL pypi.org/simple/psycopg/ | yes | 206 |
| URL files.pythonhosted.org | partial | 404 on root path (host reachable) |
| URL registry-1.docker.io/v2/ | yes | 401 (normal for the registry root; pulls work) |
| URL docker.elastic.co | yes | 200 (Elasticsearch image was pulled by compose) |
| URL registry.npmjs.org | yes | 200 |
| URL github.com | partial | 400 on the root page |
| URL raw.githubusercontent.com | partial | 400 on the root; the linguist file below returned 206 |
| URL objects.githubusercontent.com | partial | 404 on root path (host reachable) |
| URL onetcenter db_31_0_csv.zip | yes | 206 |
| URL onetcenter ESCO_to_ONET-SOC.xlsx | yes | 200 |
| URL ilo ISCO-08 EN.csv | yes | 206 |
| URL unstats Econ | yes | 200 |
| URL nces CIPCode2020.csv | yes | 206 |
| URL nces CIP2020_SOC2018_Crosswalk.xlsx | yes | 206 |
| URL ec.europa.eu eurostat codelist/ESTAT | no | no answer within 40 s, curl exit 124 (timeout) |
| URL esco.ec.europa.eu download | yes | 206 |
| URL goldencopy.gleif.org latest | yes | 200 |
| URL gleif ELF code list v1.6 csv | yes | 206 (redirects to `/media/pages/...`) |
| URL github.com ror-data v2.14 zip | no | 403 from the agent proxy: "GitHub access to this repository is not enabled for this session. Use add_repo ..." (repo `ror-community/ror-data` is outside the session scope) |
| URL download.geonames.org readme | yes | 206 |
| URL nvd.nist.gov nvdcpe tar.gz | yes | 206 |
| URL raw.githubusercontent.com linguist languages.yml | yes | 206 |
| URL iso639-3.sil.org iso-639-3.tab | yes | 206 |
| URL publicsuffix.org list | yes | 206 |
| URL qlever.dev/api/wikidata | partial | 404 on that path (host reachable) |
| gh | yes | `gh auth status`: github.com, active account; `gh run list` works (CI on `main` green) |
| git push of probe branch | see section 9 | |

## 2. Step 1: session and machine

- `CLAUDE_CODE_REMOTE=true`, `CLAUDE_CODE_REMOTE_ENVIRONMENT_TYPE=cloud_default`, `CLAUDE_CODE_ENVIRONMENT_NAME` unset, `SKIP_PLUGIN_MARKETPLACE=true`.
- Env var names (about 170) were listed; they include `GH_TOKEN`, `GITHUB_TOKEN`, `HTTPS_PROXY`, `DOCKER_HTTPS_PROXY`, `PLAYWRIGHT_BROWSERS_PATH`. Values not printed.
- `Linux vm 6.18.44-fc-v139 ... x86_64`, Ubuntu 24.04.5 LTS, `uid=0(root)`, `sudo-ok`.
- 4 CPUs, `Mem: 15 total, 13 free`, no swap. `/sys/fs/cgroup/memory.max` and `cpu.max`: No such file (cgroup v1; `/proc/1/cgroup` shows `name=systemd:/`, `pids:/`, `blkio:/`).
- `df`: `/dev/vda 252G 9.9G used 29G avail` for `/`, `/tmp`, `$HOME`.
- `CapEff: 000001fffeffffff`; `vm.max_map_count = 65530`; `ulimit -l` (memlock) soft and hard = 8192 KiB.
- `/tmp/cloud_setup.log` present; tail shows the pip notice and `/usr/local/bin/graphify` and `/usr/local/bin/codebase-memory-mcp`.
- env-manager: "Running init script", "Successfully executed init script" (80 s), "Environment initialization completed".
- git: branch `claude/eloquent-lamport-hp8mcc`, HEAD `efaafde Fix CI: extract lychee binary from its subfolder`, remote `https://github.com/bayern4teams/standard`.

## 3. Step 2: base tools

| Tool | Path | Version |
|---|---|---|
| python3 | /usr/local/bin/python3 | 3.11.17 |
| python3.11 | /usr/bin/python3.11 | 3.11.17 |
| python3.13 | /usr/bin/python3.13 | 3.13.16 |
| uv | /root/.local/bin/uv | 0.11.32 |
| node / npm | /opt/node22/bin | v22.22.0 / 10.9.4 |
| git | /usr/bin/git | 2.43.0 |
| gh | /usr/local/bin/gh | 2.89.0 |
| curl | /usr/bin/curl | 8.5.0 |
| apt-get | /usr/bin/apt-get | 2.8.3 |
| docker | /usr/bin/docker | 29.9.1 |
| podman | MISSING | |

- `timeout -k 5 900 uv python install 3.13.16` → `error: No download found for request: cpython-3.13.16-linux-x86_64-gnu`, exit 2. uv was already present, so the uv installer was not needed.
- `uv run --python 3.13.16 python -V` → `Python 3.13.16`, exit 0; `sys.executable` = `/usr/bin/python3.13` (system interpreter, not a uv download).

## 4. Step 3: graph tools, skills, MCP

- `graphify 0.9.92`, `graft 0.23.0` (`/opt/node22/bin/graft`), `codebase-memory-mcp 0.12.1`.
- `python3 scripts/refresh_graphs.py` → `graft: built`, `graphify: built`, `codebase-memory-mcp: indexed`, `refresh_graphs: all graphs up to date`, `exit=0`.
- The SessionStart hook output at session start said "graft is not installed or not on PATH" and "problems with: graft". A later run in the shell found graft on PATH. Cause not investigated (possibly the hook's PATH differs from the shell's, or graft was installed after the hook ran): not checked.
- MCP tools `mcp__codebase-memory-mcp__*` in this session: **no**.
- Skills ponytail, ponytail-review, ponytail-audit, ponytail-debt, ponytail-gain, ponytail-help: **none loadable** (not in the skill list).

## 5. Step 4: Docker

- `docker version`: client 29.9.1 only; daemon call failed: `dial unix /var/run/docker.sock: connect: no such file or directory`. `/var/run/docker.sock` absent. `docker compose version` → v5.6.0. Buildx 0.38.0.
- Packages already installed: `docker-ce 29.9.1`, `containerd.io 2.4.2`, `docker-compose-plugin 5.6.0`. No `apt-get install` was needed or run.
- `sudo dockerd > /tmp/probe/dockerd.log 2>&1 &`: `docker info` succeeded after about 4 s. Server 29.9.1, storage driver overlayfs, cgroup driver cgroupfs, cgroup version 1, root dir `/var/lib/docker`.
- `dockerd.log` tail: warnings only (fsverity unsupported, nftables delete-table not found, cgroup v1 deprecated); ends `Daemon has completed initialization`, `API listen on /var/run/docker.sock`.

## 6. Step 5: images and containers

Free disk before pull: 29 GB (above 15 GB), so all five were pulled; lowest free during pulls was 26 GB. Nothing skipped.

| Image | Pull wall | Disk usage | Content size |
|---|---|---|---|
| pgvector/pgvector@sha256:7a7e9f22… | 11 s | 660 MB | 166 MB |
| postgres@sha256:ca0bd484… | 10 s | 642 MB | 166 MB |
| clickhouse/clickhouse-server@sha256:fa394da8… | 21 s | 1.19 GB | 281 MB |
| argilla/argilla-server@sha256:6f4af8fc… | 15 s | 885 MB | 201 MB |
| redis@sha256:a9cc41d6… | 4 s | 175 MB | 47.4 MB |

All pulls exit 0. Queries (container removed after each):

- pgvector image: `CREATE EXTENSION` ok; `extversion` = `0.8.7`; `PostgreSQL 17.11 (Debian 17.11-1.pgdg13+2)`.
- postgres image: `PostgreSQL 16.15 (Debian 16.15-1.pgdg13+2)`.
- clickhouse image: `clickhouse-client -q "SELECT version()"` → `26.8.2.7`.
- redis image: `redis-cli ping` → `PONG`.

Argilla stack (compose file from tag v2.8.0, 91 lines; images `argilla/argilla-server:latest`, `postgres:14`, `docker.elastic.co/elasticsearch/elasticsearch:8.17.0`, `redis`):

- `docker compose up -d` exit 1 after 37 s. Error: `failed to create task for container: ... runc create failed: ... error setting rlimits for ready process: error setting rlimit type 8: operation not permitted`.
- Rlimit type 8 is `RLIMIT_MEMLOCK`. The Elasticsearch service is the one that failed (its log was empty). Likely cause (inferred, not tested): the compose file sets a memlock ulimit above the 8192 KiB hard limit, and the session lacks `CAP_SYS_RESOURCE` (CapEff bit 24 is clear) to raise it. Whether Elasticsearch works with the memlock option removed: **not checked**.
- postgres and redis started; argilla and worker never started (they depend on Elasticsearch). `/api/_status` gave no answer in 300 s.
- `docker compose down -v` ran; network and volumes removed.

## 7. Step 6: testcontainers

- `uv venv --python 3.13.16 .venv` and `uv pip install "testcontainers[postgres,clickhouse]==4.15.0" "psycopg[binary]==3.3.6" "clickhouse-connect==1.11.0"` → exit 0.
- Source read in `testcontainers/community/postgres/__init__.py` and `.../clickhouse/__init__.py` (the top-level `testcontainers.postgres` and `testcontainers.clickhouse` are deprecated shims that emit a DeprecationWarning). `PostgresContainer(image, port=5432, username, password, dbname, driver="psycopg2")`, defaults `test`/`test`/`test`. `ClickHouseContainer(image, port=9000, username, password, dbname)`, defaults `test`/`test`/`test`, also exposes 8123.
- `tc_check.py` (in `/tmp/probe`, not committed) used `PostgresContainer(PGV, driver=None)` with `psycopg`, and `ClickHouseContainer(CH)` with `clickhouse_connect.get_client(host=get_container_host_ip(), port=get_exposed_port(8123), ...)`.
- Run 1, Ryuk enabled: `pgvector 0.8.7`, `clickhouse 26.8.2.7`, exit 0, 16 s. No Ryuk failure, so no rerun with `TESTCONTAINERS_RYUK_DISABLED=true` was needed.

## 8. Step 7: other test tools

- `uv pip install "mutmut==3.8.0" "playwright==1.64.0"` → exit 0. `uv pip list`: mutmut 3.8.0, playwright 1.64.0.
- `mutmut --version` → traceback ending `FileNotFoundError: Could not figure out where the code to mutate is. Please specify it by adding "source_paths=code_dir" in setup.cfg to the [mutmut] section.` (it does not print a version; run outside a project).
- `playwright install --with-deps chromium` → exit 0; FFmpeg v1013 and Chrome Headless Shell 156.0.8078.4 downloaded to `/opt/pw-browsers`.
- `pw_check.py` (launch headless Chromium, open `data:text/html,<h1>ok</h1>`, print h1) → `ok`, exit 0.

## 9. Step 8: network

Format: `http_code time_total final_url`. Fetched at most the first 1 KB (`-r 0-1023`). A 206 means a ranged body was served; 200 means the server ignored the range.

| URL | Result |
|---|---|
| pypi.org/simple/psycopg/ | 206 0.05s |
| files.pythonhosted.org | 404 0.62s |
| registry-1.docker.io/v2/ | 401 0.77s |
| docker.elastic.co | 200 0.51s |
| registry.npmjs.org | 200 0.05s |
| github.com | 400 0.11s |
| raw.githubusercontent.com | 400 0.40s (redirected to https://github.com/) |
| objects.githubusercontent.com | 404 0.39s |
| onetcenter db_31_0_csv.zip | 206 0.35s |
| onetcenter ESCO_to_ONET-SOC.xlsx | 200 1.43s |
| ilo ISCO-08 EN.csv | 206 0.45s |
| unstats.un.org/unsd/classifications/Econ | 200 0.96s |
| nces CIPCode2020.csv | 206 0.46s |
| nces CIP2020_SOC2018_Crosswalk.xlsx | 206 0.47s |
| ec.europa.eu eurostat codelist/ESTAT | no answer, curl exit 124 after 40 s (also on a second try) |
| esco.ec.europa.eu download | 206 1.00s |
| goldencopy.gleif.org latest | 200 2.20s |
| gleif ELF code list v1.6 csv | 206 0.65s (final URL `https://www.gleif.org/media/pages/.../2026-02-19-elf-code-list-v1.6.csv`) |
| github.com ror-data v2.14 zip | 403 0.13s, proxy message: "GitHub access to this repository is not enabled for this session. Use add_repo to request access." |
| download.geonames.org readme.txt | 206 0.42s |
| nvd.nist.gov nvdcpe-2.0.tar.gz | 206 1.02s |
| raw.githubusercontent.com linguist languages.yml | 206 0.20s |
| iso639-3.sil.org iso-639-3.tab | 206 0.29s |
| publicsuffix.org public_suffix_list.dat | 206 0.30s |
| qlever.dev/api/wikidata | 404 0.43s |

Reading: the sites reachable with a real file path are fine. The GitHub raw and release hosts are scoped by the proxy to repositories attached to the session; `ror-community/ror-data` is not attached, so a data pull from it needs `add_repo` or another source. The Eurostat host timed out; not diagnosed.

## 10. Step 9: git and GitHub

- `gh auth status` (token lines filtered): logged in to github.com, active account true.
- `gh run list -L 3`: latest runs on `main`, "Rule checks" and "Docs checks", both `success` (2026-10-20 12:25 UTC).
- Branch `probe/cloud-check-2026-10-20` created from HEAD; this file is the only file committed. Push result: see the final message of the run (the report is written before the push, so the result cannot be inside it).

## 11. Total wall time

About 735 s (12 min 15 s) from the first command to the last measurement before this file was written; the commit and push add a few seconds.

