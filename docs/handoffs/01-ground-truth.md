# Handoff 01: Build ground truth and the baseline benchmark

You are an agent working **together with a human labeler**. You build the ground truth for the entity standardization platform and run the first benchmark.

## Read first
1. `AGENTS.md` (if present) and follow it.
2. `docs/ground-truth-guide.md`: this is your procedure. Follow it step by step.
3. `docs/design.md` (decisions D5, D25–D30a, D35), `docs/reference-data-setup.md`, `docs/models.md` §8, `docs/decision-log.md`.

## Rules
- **Never guess.** Before starting, write down your understanding in 2–3 lines plus every open question as one batch, each with options and your recommendation. Wait for the answers.
- **You never decide a label.** You propose; the human decides (guide §2). Never fill blind items with suggestions.
- **Downloads:** ask before every model download (decision-log #87), and give the model name and size.
- Credentials stay in `.env` (mode 600); never print them.
- Output goes only to `/home/bayern/Projects/ground-truth/`. Do not change this repository, except to append new decisions to `docs/decision-log.md` if the owner makes any.

## Done when
The guide's §1.3 "Done" criteria are met. Report: counts per type, QC numbers, bias numbers, and the baseline benchmark report path.
