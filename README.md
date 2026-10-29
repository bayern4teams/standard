# Global Entity Standardization Platform

The platform maps free-text values (organizations, locations, job titles, skills, technologies and similar) to entries in authoritative reference data. Only deterministic rules approve automatically; AI tiers only suggest, and people review the rest.

**Status:** design phase. The code starts with the package skeleton and the `std` command line (implementation step P0-S01), the migration runner (P0-S04) and the decision events with the outbox (P0-S05), the reference-data fetch (P0-S06) and the staging of classification releases (P0-S07: ISCO-08, ISIC, NAICS, CIP, ISCED-F, ISCED 2011); most other commands print "not implemented in this version".

## Quickstart

```bash
uv sync --python 3.13                       # install the pinned dependencies
cp .env.example .env && chmod 600 .env      # the app refuses a .env that others can read
uv run std --help                           # lists the command groups
uv run std db migrate                       # needs docker/refdb running; applies the pending SQL migrations
uv run std db status                        # lists each migration as applied or pending, with its SHA-256
uv run std events apply                     # applies pending decision events to the reference database
uv run std refdata check                    # compares remote versions with local ones; downloads nothing
uv run std refdata fetch --source psl       # downloads a release into $STD_DATA_DIR/releases/psl/<date>/
uv run std refdata load --source isco08 --version 08-2021   # verifies, stages, validates and activates a first release
uv run std refdata status                   # lists every release with its status and record count
```

## Reading order

| # | File | What it holds |
|---|---|---|
| 1 | [design.md](docs/design.md) | the current design and its decisions |
| 2 | [decision-log.md](docs/decision-log.md) | every decision, append-only |
| 3 | [matching-architecture.md](docs/matching-architecture.md) | matching tiers, thresholds, evidence |
| 4 | [models.md](docs/models.md) | model candidates |
| 5 | [reference-data-setup.md](docs/reference-data-setup.md) | reference data sources and loading |
| 6 | [search-architecture.md](docs/search-architecture.md) | search tasks, DBA part |
| 7 | [ground-truth-guide.md](docs/ground-truth-guide.md) | how to build the ground truth |
| 8 | [research.md](docs/research.md) | storage and update research |
| 9 | [backlog.md](docs/backlog.md) | open work; task prompts in [docs/handoffs/](docs/handoffs/) |
| 10 | [implementation/](docs/implementation/00-README.md) | implementation plans for phases 0–3; the run rules in [60-cloud-run.md](docs/implementation/60-cloud-run.md); the local run in [local/GUIDE.md](docs/implementation/local/GUIDE.md) |

Superseded originals are in [docs/archive/](docs/archive/).

## Ground-truth data

The ground-truth data lives in `/home/bayern/Projects/ground-truth/`, outside Git.
