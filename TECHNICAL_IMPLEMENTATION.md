# TECHNICAL_IMPLEMENTATION.md

Audience: developers of this project (AGENTS.md J1). This file tells a new developer how the
code is organized and what changed most recently. The binding pins, layout, config keys, CLI
table and coding rules are the contract in
[docs/implementation/02-stack-and-layout.md](docs/implementation/02-stack-and-layout.md); this
file summarizes and does not replace it. Process rules (TEST → IMPL → REDTEAM loop, guards,
evidence): [AGENTS.md](AGENTS.md) and [docs/implementation/00-README.md](docs/implementation/00-README.md).
Written 2026-12-06; current through decisions #291–#295.

## 1. Toolchain

- Python **3.13** managed with **uv** (#141); `pyproject.toml` pins `==` versions, `uv.lock`
  committed. The working `.venv` is a rebuilt **uv-managed CPython 3.13.15** basis (2026-12-05,
  psycopg single-source fix — it replaced a system-based venv); `uv sync --frozen` reproduces
  the tree everywhere. mypy runs strict with the `review` extra; the single approved exception is
  `ignore_missing_imports` for untyped `argilla==2.8.0` (#293).
- One command proves everything locally: `scripts/verify.sh` (guards, lint, unit, contract,
  mutation profile). Heavy runs go one at a time; test containers are purged after every run.
- Push target: **GitHub only** (#289); work stays on branch `impl/phases-0-3`, `main` stays
  clear until the owner merges. The repo is public: no hostnames, IPs, ports or credentials of
  the owner's infrastructure in any commit.

## 2. Layout and modules

The full tree is 02 §2. Modules that matter most: `db/ident.py` is the only place identifiers
become SQL; `db/lockwait.py` is the shared 60-second lock-wait helper that names the holder
(#285 item 9); `models/client.py` is the only model caller; `review/argilla_adapter.py` is the
only argilla importer (#105); `entities/{merge,split,pit}.py` hold the canonical-entity
operations (§5 below). Migrations: `src/standard/migrations/<db>/NNNN_slug.sql`, one transaction
each, sha-pinned — **an applied migration is never edited**; new facts get a new number.

Current migration tips (as of this batch):

| Database | Tip | What the newest files add |
|---|---|---|
| `stdref` | `0011_employment_type_entity.sql` | `employment_type` as the 13th entity type (#291 Q3); the p0_s04 entity-type-count pin moved 12 → 13 |
| `stdwork` | `0021_merge_suggestion_gleif.sql` | `0019` per-value failure markers (#284/#288), `0020` employment_type match-policy seed row (0004 is pinned, so the row comes later, with its own `policy.change` event), `0021` the `gleif_merged_successor` suggestion reason (#286) |

## 3. Configuration and models

All settings come from `.env` (pydantic-settings, `SecretStr` everywhere, mode-600 check). GPU
endpoints are plain URL + model-name keys. **Owner decision #294 disabled the model-registry
enforcement**: the tier-3 served-name lookup, the match-policy `model_key` registration check and
the typed confirmation inside `std model register` are commented out in place
(`match/tier3.py`, `match/policy.py`, `models/__init__.py`), each carrying a one-line note naming
#294. The tables, commands and queue stay; models run straight from `.env`. Keep the commented
blocks — the owner will lift #294 later. Contract tests were adjusted to this owner decision
(P2-S06 T03 uses a `/models` stub so the P2-S08 closed-port pin stays satisfiable).

## 4. Vocabulary loader (#291, three axes)

`docs/vocab/seniority-function.yaml` holds 36 owner-approved items: kinds `seniority` (13,
`sen_*` slugs, authority=none), `job_function` (18, `fun_*` slugs, ISCO-08 group codes as
comments — no loaded isco08 release yet, so machine-readable crosswalk rows land empty) and
`employment_type` (5, `emp_*` slugs). `std vocab approve` records the file's SHA-256 and is
owner-run; `std vocab load` validates ids, duplicates and every `maps_to` target against loaded
concepts. Loading the vocabulary creates entities of the three kinds; employment-type matching
runs under its own match-policy version from stdwork `0020`.

## 5. Entity lifecycle code

- **One merge path** (decision #286): `entities/merge.py` performs both the typed owner command
  `std entity merge --from A --into B --reason R` and the executor `std entity merge
  --accepted`, which walks the accepted `std_merge_suggest` review items and merges each with
  **the suggestion's target as survivor** (the reviewer's `into` chose the direction). Items
  already redirected are skipped; open or rejected items are untouched.
- `std refdata load --source gleif` turns a `MERGED` record with a successor into a merge
  **suggestion** (`refdata/merge_suggest.py`, reason `gleif_merged_successor`); no code path
  merges without review (decision #286).
- `std entity at` (`entities/pit.py`) rejects a naive `--date`: no `tzinfo` → one-line error
  demanding an explicit offset or `Z` (#285 item 10).
- Bad input fails narrowly, not loudly (stdwork `0019`): an unstorable whole cell gets
  `raw_cell.split_status='failed'` (valid values beside `ok`/`unclear`), an unstorable single
  value gets `raw_variant.save_status='failed'` pointing at a placeholder `observed_value`; the
  rest of the column loads and the run ends normally (#284 items 1, #288).

## 6. Tests, gates and evidence

- `tests/contract/p<phase>_s<nn>/` are **locked** after owner ACCEPT; only the owner's recorded
  word (a decision-log row) or an owner-approved fixture edit justifies a change.
  `tests/conftest.py`, `tests/support/`, `tests/pending.txt` and `scripts/guards/` are locked.
- Unit suite: **571 tests green** (2026-12-05 lead run). Contract suites run per step and in
  full; the 2026-12-05/06 batch added, among others, P0-S16 (43 tests, red team round 1: 15 pass,
  0 fail), the P1-S15 exit suite (T01–T03 green by reuse; T04 is a lead verify run, T05 is an
  owner run) and the P2-S02 wire tests (9/9).
- Guards: commit-subject prefixes (C2), contract-untouched (with the sha allowlist
  `scripts/guards/commit-allowlist.txt`, owner option 1: each entry is
  `FULLSHA path <file> # reason`), evidence naming, skips, mocks, SQL-building, secret grep. A
  docs commit touches only `README.md`, `AGENTS.md`, top-level `.md` and `docs/**`.
- Mutation gate: `scripts/mutation_gate.py --step <ID>` with the deep profile
  (`[tool.mutmut] pytest_add_cli_args`, RT-ALL-02 convention); core modules have a 90% kill
  gate (#106). Gate runs need the pinned libpostal container image loaded first — see #295;
  a stats-pass hang under the 300 s rule is the signature of a missing container.

## 7. Reading order for a new developer

1. [AGENTS.md](AGENTS.md) (rules), this file, [ARCHITECTURE.md](ARCHITECTURE.md) (what and why).
2. [docs/implementation/02-stack-and-layout.md](docs/implementation/02-stack-and-layout.md)
   (pins, keys, CLI table, coding rules), then the phase plan for your step.
3. [docs/decision-log.md](docs/decision-log.md) rows for the step — a decision row is law (B5).
