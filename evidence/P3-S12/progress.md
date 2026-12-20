# P3-S12 progress — batch + wizard confirms

## Plan step text (draft for docs/implementation/40-phase-3.md; owner applies at merge —
## plan files are NEVER_RE for cloud-run commits, see evidence/P3-S11/DECISIONS.md #1)

P3-S12: Batch + wizard confirms (`std bindings confirm-batch`, `std bindings review`).
`confirm-batch --file F.json` (array of {binding_id, entity_type, format}, format vocabulary
identical to single confirm) keeps the owner-only gate (human + TTY), prints the full table and
the SHA-256 of the manifest BEFORE one typed challenge `confirm batch <sha12> <count>`, and
applies every item through the SAME path as single confirm (same validation, same
binding.confirm event, same CONFIRM_SQL) ALL-OR-NOTHING in one transaction; any invalid item
aborts with one line per problem item and an unchanged DB. `review [--db NAME | --all]` is the
owner-only pty wizard walking pending suggestions one at a time, showing the row, the latest
profile stats and any observed values; `y` confirms the proposed type, a typed entity type (plus
optional format) confirms with it, `r <reason>` rejects, Enter skips, `q` quits — each applied
decision commits on the spot through the confirm internals. Single `confirm` unchanged.
Tests: tests/unit/test_batch_review.py (real pipeline suggestions, pty, own-SQL outcomes).

## Decision-log draft row (status: APPROVED BY OWNER CHAT 2026-12-19, wording "owner, clarify 2026-12-19")

| # | date | decision | owner |
|---|---|---|---|
| 302 | 2026-12-20 | P3-S12 batch + wizard confirms added to phase 3: `std bindings confirm-batch` (manifest + sha256 single challenge, all-or-nothing, same code path/events as single confirm) and `std bindings review` (owner-only pty wizard, keystroke-as-intent per item, decisions commit on the spot); per-item typed challenges stay for single/batch, replaced by the keystroke only inside the wizard; the human+TTY gate is unchanged | owner, clarify 2026-12-19 |

## Run log

- 2026-12-20 TEST: `uv run pytest tests/unit/test_batch_review.py -q` -> 15 failed in 21.72 s
  (commands absent; fixture pipeline green). Pre-checks: MemAvailable 17G, /home 7.6G free,
  TMPDIR=/tmp, STD_* endpoints unset.
- (next) IMPL.
