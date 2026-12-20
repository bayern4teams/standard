# P3-S12 DECISIONS — smallest safe readings of the midnight spec

Ambiguities in OPS-UX-2026-12-19-spec.md P3-S12 and the readings chosen (owner may overrule).

1. Plan/decision-log file placement: same locked-guard reading as P3-S11 DECISIONS #1 — the
   plan step text and draft row #302 live in `evidence/P3-S12/progress.md`; the owner applies
   them to `docs/implementation/40-phase-3.md` / `docs/decision-log.md` at merge.
2. Validation ordering: the spec says any invalid item aborts "printing every problem item's
   one-line error". Chosen: ALL validation (shape, duplicate ids, format vocab, entity-type
   vocabulary, binding existence) runs BEFORE the challenge — the owner never types a challenge
   for a manifest that cannot work. The apply itself can still fail (context revalidation) and
   then rolls the one transaction back (ALL-OR-NOTHING holds either way).
3. Manifest shape: an array; each object holds EXACTLY {binding_id, entity_type, format};
   a wrong shape is a refusal (not a problem item) since no challenge could be honest about it.
   A duplicate binding_id is a problem item (line printed, abort).
4. Challenge text: `confirm batch <sha256 first 12> <count>` where sha256 is over the manifest
   FILE BYTES (the spec's "sha256(F.json)") and count = number of items.
5. The batch prints the table with the MANIFEST's proposed values (entity_type, format), not the
   stored ones — that is what the owner is about to write.
6. Single-transaction apply: one `psycopg.connect` for the whole batch; the connection commits
   when the block ends without an exception. `apply_confirmed` (extracted from `confirm()` in
   this commit, same code moved, not re-implemented) is the ONE path for single, batch and
   wizard — same `binding.confirm` event call and `CONFIRM_SQL`; the tests compare the batched
   event to a single-confirm event field-for-field.
7. Wizard keystroke grammar: `y` | `<entity_type> [<format>]` | `r <reason>` | empty | `q`.
   The spec fixes `y`, `<entity_type>`, `r`, skip and `q`; an optional second word carries the
   format vocabulary word (e.g. `skill delimited:|`) so the wizard can confirm a delimited
   column without leaving the walk. Anything refused ("no suggested type", "unknown entity
   type", bad format) reprompts the SAME item.
8. "sample values from the profile — no live source queries": the work schema deliberately
   stores no profile sample values (privacy design, D: values leave the source only via
   `std run`). Chosen: the wizard prints the real stored profile numbers (rows, distinct,
   nulls+share, p50, p95 from the latest done run) plus up to 5 `display_value`s from
   `work.observed_value` when they already exist (empty for a fresh suggestion, with a note
   that they appear after `std run`). No live source query is ever made from the wizard.
9. Decisions commit per item (`work.commit()` right after each applied event + UPDATE), so
   `q` keeps every decision already made — the spec's requirement. Skips and quits write
   nothing.
10. The keystroke is the intent: no per-item `typed()` challenge inside the wizard (explicitly
    allowed by the spec), but the human+TTY gate (`require_owner`) is unchanged and the wizard
    refuses a piped/scripted stdin (tests assert exit 3 for both commands without a terminal).
11. `--status` accepts suggested|confirmed|rejected (default suggested) so the walk can also
    re-open confirmed rows; the red-team "wizard fed non-tty must refuse" is covered by the
    gate test.
12. Batch rejects an unknown `binding_id` (forged manifest) BEFORE the challenge: the printed
    table shows only existing rows, and the abort names each problem item (test asserts the
    missing id appears in the output and 0 rows changed).
