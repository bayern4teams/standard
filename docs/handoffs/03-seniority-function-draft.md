# Handoff 03: Draft the seniority and job-function vocabulary

No global authority exists for seniority (junior, senior, lead…) or job function (engineering, sales…). The owner decided that the app ships a **draft list for approval** (decision-log #74).

## Read first
`docs/design.md` (D3, D17, D22, D27), `docs/decision-log.md`, `docs/ground-truth-guide.md` §6.4 (job titles), `docs/research.md`.

## Task
1. Research how open taxonomies and public job data express seniority and function: ESCO, O*NET job zones, ISCO skill levels, public job-posting schemas, and LinkedIn's public seniority levels as an idea only. Cite every source.
2. Propose:
   - (a) a seniority list
   - (b) a job-function list, each item with an English label, a definition, aliases (also in other languages if sources provide them) and a mapping to any authority concept that exists
3. List the edge cases you found (e.g. "Head of", "Principal", "Intern", "Chief") with the proposed handling.

## Rules
- Never guess; ask the owner in one batch.
- Deliver a **draft file** for approval: `docs/vocab/seniority-function-draft.md`. Do not load it anywhere.
- The owner's approval is recorded in `docs/decision-log.md`.
