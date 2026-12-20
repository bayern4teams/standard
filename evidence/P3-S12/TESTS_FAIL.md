# P3-S12 TESTS_FAIL — batch + wizard confirms

Branch `impl/ux-2026-12-19`, spec `docs/implementation/local/OPS-UX-2026-12-19-spec.md`,
decision-log draft row #302 (progress.md).

## Red run (this TEST commit)

```
uv run pytest tests/unit/test_batch_review.py -q --timeout=600     (TMPDIR=/tmp, STD_*_URL unset)
15 failed in 21.72s
```

Every test fails because `std bindings` has no `confirm-batch`/`review` sub-command yet (argparse
`invalid choice`), and the wizard paths fail on the same missing command. The fixture pipeline
itself (fresh source DB -> `std profile run` -> `std bindings suggest`) passed setup, so the
red is the missing command, not the harness.

Tests (tests/unit/test_batch_review.py): batch happy path (one challenge, full table with
db.schema.table.column, per-item binding.confirm events), sha-challenge mismatch (0 rows),
forged manifest id (abort, item named, 0 rows), unknown entity type (abort without typing),
duplicate ids (refuse), bad format vocab (refuse), no-TTY owner gate (exit 3), event payloads
byte-equal to a single `confirm` event; wizard keystrokes (`y`/`<type>`/`r <reason>`/skip),
quit keeping applied decisions, bad input reprompts the same item, profile stats printed
(distinct/p50/p95 from the test's own SQL), `<type> delimited:<sep>` keeps the delimiter,
no-TTY gate, `--db` filter.

## Real seams (no-mocks law)

- suggested bindings from the real pipeline on a fresh source DB (session `src_pg`), the p1_s03
  world pattern (that file stays locked and untouched — the helpers are re-implemented here);
- owner legs under a real pty; the pty driver types answer `i` only when the prompt has appeared
  (i+1) times; gate tests run the same command WITHOUT a pty;
- work-state assertions by the test's own SQL as std_admin (03 §1.1).

## Green contract (IMPL must satisfy)

- `confirm-batch`: require_owner unchanged; prints the full table + `sha256(F.json)` BEFORE one
  challenge `confirm batch <sha12> <count>`; validation problems abort BEFORE the challenge and
  print every problem item's one-line error (0 rows); apply path is the SAME code as single
  confirm (same event call, same CONFIRM_SQL, same context revalidation) in ONE transaction.
- `review`: owner-only pty wizard; per row shows the binding line + latest profile stats + any
  observed values; `y` = suggested type (refused with "no suggested type" when null), typed
  `<entity_type> [<format>]` (unknown type reprompts), `r <reason>` = binding.reject event,
  empty = skip, `q` = quit; each applied decision commits on its own (quit keeps them) and is
  recorded through the same internals as single confirm/reject (no second SQL).
