# Owner actions

Things only you do, in the order they are needed. An agent that needs one of them stops and points to the section here.

## 0. The run

Since 2026-10-29 the run is local (#244): open one session per role as [local/GUIDE.md](local/GUIDE.md) §5 says, and paste its start line. Your setup actions are in its §3.1: install `sshfs` (`sudo apt install sshfs`) and keep the SSH key login to the test server working; `.env.ssh` stays git-ignored. The cloud launch steps are archived in [../archive/cloud-run/LAUNCH.md](../archive/cloud-run/LAUNCH.md); [cloud/LOCAL_VERIFY.md](cloud/LOCAL_VERIFY.md) lists the checks the cloud left.

- Docker Hub login for the cloud (#243, only while a cloud run is on): on hub.docker.com (a free account is enough) create a personal access token with the **Public Repo Read-only** scope. In claude.ai/code → environments → `standard-impl`, add the environment variables `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`. Never put the token in a file in this repository.

## 1. Before anything

- Run your generic prompt 1 (done) and the housekeeping prompt (done).
- Run handoff 02 ([02-verify-sources.md](../handoffs/02-verify-sources.md)). It also needs to:
  - find the NCES CIP 2010→2020 crosswalk URL
  - verify the Statistics Canada CIP Canada 2016 → ISCED-F licence (#129)
  - confirm the QLever usage terms (P0-S12 gate)
  - confirm the NACE file URLs (G-NACE)
  - check whether an official NACE 2.1 ↔ ISIC Rev.5 table exists (P0-S13 chain)
- Run handoff 03 and approve the seniority and job-function list (G-VOCAB, P0-S12). The approval command is `std vocab approve --file docs/vocab/seniority-function.yaml`, run in your own terminal.

## 2. Manual downloads

| Gate | What | How |
|---|---|---|
| G-ESCO | ESCO v1.2.1, all languages, CSV | [reference-data-setup.md](../reference-data-setup.md) §4.1. Then run `std refdata register-manual --source esco --version 1.2.1 --path <unzipped folder>` |
| G-NACE | NACE Rev.2 and Rev.2.1 files | the URLs from handoff 02. Then run `register-manual --source nace2` / `nace21` |
| — | BLS SOC 2018 ↔ ISCO-08 crosswalk | not used by any step in v1. Download it only if handoff 02 or a later decision adds it |

## 3. Environment files

- Copy `.env.example` to `.env` (`cp .env.example .env && chmod 600 .env`) and fill in the paths, the refdb URLs and the GPU keys.
- `docker/refdb/.env`, `docker/argilla/.env` and `docker/libpostal/.env` are created from their `.env.example` files. Generate passwords with `openssl rand -base64 24 | tr -d '/+='`.
- **G-SRC** (acceptance): add one `SRC_<NAME>_*` block per input database, with a **read-only** user (#101, #110). A ClickHouse read-only user also needs `GRANT SELECT ON system.parts` for profiling row counts (#229).

## 4. Merges and approvals

- Merge every `test/<step>` branch after checking that the listed failures are the expected ones (00-README stage 3).
- Merge every `impl/<step>` branch after reading:
  - `verify.json`
  - `mutation.json` and `SURVIVORS.md`
  - `REDTEAM.md`
- Owner-only commands, all of which ask you to type a confirmation:
  - `std bindings confirm/reject/set-context`
  - `std writemode confirm`
  - `std actions confirm`
  - `std writeback undo`
  - `std audit resume`
  - `std policy approve`
  - `std model register`
  - `std vocab approve`
  - `std entity merge/split`
  - `std refdata prune`
- Mode D databases: give the DBA the script from `std writeback plan` and set the `std_dict` password (ClickHouse).

## 5. GPU models (G-GPU, #87, #107, #130)

For each model a step or the benchmark needs:

1. **Confirm the download** of that model (#87). The agent asks you with the name and size.
2. **Start it** on the GPU host with the engine of your choice (llama.cpp / vLLM / SGLang), as an OpenAI-compatible server. Decision models need a server exposing `/v1/systemone`; llama.cpp and vLLM both document it.
3. Put its URL and served model name into `.env` (`STD_EMBED_*`, `STD_RERANK_*`, `STD_DECISION_*`, `STD_LLM_*`), plus `STD_GPU_API_KEY`.
4. **Register it:** `std model register --key … --role … --family … --served-name … [--dims …] --licence …`.
5. In production, switch the models between phases yourself: `std run --phase tier1` → start the reranker → `--phase rerank` → start the decision model → `--phase tier2` → start the LLM → `--phase tier3` (#130).
6. For the benchmark: write the model load time and an `nvidia-smi` snapshot into the benchmark config if you want them measured (P2-S09).

## 6. Scheduled jobs (your crontab; D31)

```cron
# daily release check (D23); stdout is mailed to you, which includes MANUAL DOWNLOAD NEEDED lines
30 2 * * *  cd /home/bayern/Projects/standard && uv run std release daily
# pending write-backs after source outages (P3-S07)
0 3 * * *   cd /home/bayern/Projects/standard && uv run std writeback apply --pending
# nightly orphan check (D20a)
30 3 * * *  cd /home/bayern/Projects/standard && uv run std ops orphan-check
# nightly backup (#122) and weekly restore test
0 4 * * *   cd /home/bayern/Projects/standard && uv run std ops backup
0 5 * * 0   cd /home/bayern/Projects/standard && uv run std ops restore-test
```

The times are suggestions. Pick times when no run is active; a backup waits for active runs and skips with exit code 6 if they don't finish.

## 7. Ground truth (G-GT)

Handoff 01, with you as the labeler. The export goes to `/home/bayern/Projects/ground-truth/labels/` and `splits/`. Phase 2's benchmark waits for it.
