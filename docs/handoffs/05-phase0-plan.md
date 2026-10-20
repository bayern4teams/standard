# Handoff 05: Phase 0 implementation plan

**Superseded (2026-10-20):** the plans for phases 0–3 are in [docs/implementation/](../implementation/00-README.md). Do not run this handoff.

Write the detailed implementation plan for Phase 0 (`docs/design.md` §4): Docker services, the `stdref`/`stdwork` schemas, release loaders for every source, and profiling of the input databases.

## Read first

All documents in the repository, especially `docs/design.md`, `docs/decision-log.md`, `docs/reference-data-setup.md`, `docs/matching-architecture.md` and `docs/research.md` (storage techniques).

## Needs before starting

- B2 (input DB list + credentials)
- B3 (verified sources)

## Rules

- Never guess; ask in one batch with options and recommendations.
- Plan only; no code until the owner approves the plan.
- Every measurable exit criterion from `docs/design.md` §4 appears in the plan as a test.
- The profiling step must measure what the design left open:
  - distinct-value counts per binding
  - languages
  - invalid and multi-value columns
  - name and vector counts per entity type
  - disk size of `stdref`
