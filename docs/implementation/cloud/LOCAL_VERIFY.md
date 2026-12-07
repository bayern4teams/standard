# Local verification: what the cloud could not prove

Everything here is implemented but **not proven**. The owner runs it on the local machine. A check passes only on direct evidence (SQL, the service's API, `verify.json`), never on the app's own success message (AGENTS.md D1).

## 1. Prepare the machine

1. `git fetch origin && git checkout impl/phases-0-3 && git pull --ff-only`. The cloud routine is stopped (`Autonomy: off`, #244); the run is local by [../local/GUIDE.md](../local/GUIDE.md).
2. Owner actions ([90-owner-actions.md](../90-owner-actions.md)):
   - §1: handoffs 02 and 03, then `std vocab approve` (G-VOCAB)
   - §2: ESCO and NACE downloads, then `register-manual` (G-ESCO, G-NACE)
   - `uv run std refdata fetch --source ror` (the cloud could not reach ROR's GitHub download)
   - `uv run std refdata fetch --source wikidata` once handoff 02 has confirmed the QLever terms
   - §3: `.env` files, including the `SRC_*` read-only blocks (G-SRC)
   - §5: start the GPU models one at a time as each check needs them (G-GPU)
   - §7: ground truth (G-GT)
3. libpostal placement (#296): the tests PREFER the long-running libpostal service on the benchmark box, via `STD_LIBPOSTAL_URL` in `.env` (untracked — no internal addresses committed), pinned by its `/health` `model_sha256` `736a25416fdec0cd187777690aa6d7d3d2880d9087f4ecb92796f3a373011558` (fixture `libpostal` in `tests/support/containers.py`; the var set but the service not usable fails the run — no silent fallback). With the var unset the documented fallback runs: the local image must still be `46bd74b69bcd` (owner decision #295, 2026-12-06: supersedes `99103e2b82da`) — it stays pinned for the fallback: `docker image inspect normalization-libpostal:latest --format '{{.Id}}'`. On 2026-10-25 neither that name nor that ID was in the local Docker (#169); the owner decision closed it on 2026-12-06 — the image was restored from 10.10.9.41 (`docker save | docker load`), and the config digest still matches the LIBPOSTAL-2 acceptance `673d476e6c91`.

## 2. Always run (the cloud ran these only partly)

| What | Command | Passes when |
|---|---|---|
| Full suite, GPU and libpostal included | `scripts/verify.sh` | exit 0; `evidence/full/verify.json` has `failed == 0`, `skipped == 0`, no `deferred` |
| Acceptance on the real databases | `scripts/verify.sh --acceptance` | exit 0; the no-write proof in `evidence/acceptance-<date>/` holds (03 §10) |
| Argilla tests, if the cloud set `Argilla in cloud: no` | part of `scripts/verify.sh` | the `review` and `review_browser` tests pass, including the XSS attack (#105) |
| Red-team items with the verdict OWNER, "Known guard limits" and lead calls | `cloud/HANDOFF_ARCHIVE.md` and the "Owner questions" of `cloud/HANDOFF.md` | each one answered or accepted by you (#154, #155) |
| Red-team attacks marked `DEFERRED (local)` | the command in each `evidence/<step>/REDTEAM.md` | each one PASS |
| Review of the tests written in the cloud (#132) | `git log --oneline --grep '^TEST ' origin/main..impl/phases-0-3` | you agree that each `TESTS_FAIL.md` shows failures for the missing behaviour and that the tests match the phase files |

## 3. Deferred checks, per step (added by the lead at each `ACCEPT`)

In dependency order: check the earliest first, because later steps build on it (#134).

```text
### <step> — <title>
- Deferred tests: <test IDs> (class: release gated / owner gate / marker)
- Why the cloud could not run them: <missing release / gate / GPU / libpostal / Argilla>
- Command: <exact command>
- Independent check: <SQL or file to compare>
- Result (filled in locally):
```

### P0-S01 — Repository bootstrap, test harness, guards, CI

- Deferred tests: P0-S01-T11 (class: marker `full_verify`, #139); red-team "P0-S01 local verify" `DEFERRED (local)`
- Why the cloud could not run them: `verify.sh --cloud` deselects `full_verify` (60-cloud-run.md §5)
- Command: `bash scripts/verify.sh --step P0-S01`
- Independent check: `evidence/P0-S01/verify.json` has `status` `passed`, `failed == 0`, `skipped == 0`, `cloud` false, and `evidence/full/verify.json` was written by T11's nested run
- Result (filled in locally):

### P0-S02 — Docker services: refdb, argilla, libpostal

- Deferred tests: P0-S02-T06 (class: marker `libpostal`, #169); red-team RT-NET-01d and RT-DEF-01 `DEFERRED (local)`
- Why the cloud could not run them: the `normalization-libpostal:latest` image is local only (#104, #169)
- Command: `docker image inspect normalization-libpostal --format '{{.Id}}'` (must start with `sha256:46bd74b69bcd`, owner #295), then `uv run pytest tests/contract/p0_s02 -m libpostal`; RT-NET-01d and RT-DEF-01 commands in `evidence/P0-S02/REDTEAM.md`
- Independent check: `docker compose -p rt-libpostal --project-directory docker/libpostal up -d --wait` reports the container healthy; port 8090 refuses on every non-127 address of `hostname -I`; `/parse` returns the #168 shape (question 26)
- Result (filled in locally):

### P0-S06 — Source registry, fetch, manifest, manual registration

- Deferred tests: none; red-team ror probe and fetch `DEFERRED (local)`
- Why the cloud could not run them: api.github.com and github.com answer 403 from the cloud proxy
- Command: `uv run std refdata check --source ror` and `uv run std refdata fetch --source ror`, each with `STD_DATA_DIR` set to a temporary folder
- Independent check: `check` prints a ror row with a release tag; after `fetch`, `sha256sum -c --strict SHA256SUMS` passes in `releases/ror/<version>/` and each `MANIFEST.json` `bytes` equals the file size
- Result (filled in locally):

### P0-S08 — ESCO and O*NET loaders

- Deferred tests: P0-S08-T01, T02, T03, T04, T06 (class: release gated, `release esco/1.2.1 missing`); red team DEFERRED: pillar file against the real files, full ESCO load time and memory
- Why the cloud could not run them: the ESCO release is not downloadable in the cloud (90-owner-actions §1-2)
- Command: `STD_DATA_DIR=<dir with releases/esco/1.2.1, onet/31.0, isco08/08-2021> uv run pytest tests/contract/p0_s08 --runxfail -q` (do not export `STD_DATA_DIR` for the full `verify.sh`); then `/usr/bin/time -v uv run std refdata load --source esco --version 1.2.1`
- Independent check: after the load, `ref.external_concept` counts per file language equal the file rows; `esco_onet` rows plus `isco08_onet` rows equal the workbook rows (owner question 28 decides the split)
- Result (filled in locally):
