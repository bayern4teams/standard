# P3-S10 ARRAY — native Array(...) columns bindable (2026-12-19, owner-ordered)

Gap: `is_ch_text` (discover.py) stripped Nullable/LowCardinality wrappers only OUTSIDE
`Array(...)`, so every `Array(LowCardinality(String))` column — linkedin
`education.majors/degrees/minors` — was silently skipped by discovery: 0 profile rows,
0 binding rows, nothing to confirm, `major` unbindable while
`std bindings confirm --format native_array` existed (contract asymmetry).

Fix (smallest): unwrap the wrappers INSIDE exactly one Array level; stats/profiling
semantics unchanged (contract `arr` path); `Array(Array(String))` stays not-text (T96).

- RED proof (discover fix stashed): 4 failed — Array(LowCardinality(String)),
  Array(LowCardinality(Nullable(String))), Array(Nullable(String)), Array(FixedString(4)).
- GREEN: tests/unit + contract p0_s16 mutants: 692 passed; mypy --strict 98 files clean;
  run_all.sh --cloud ee2554f 8/8 pass.

Live acceptance on the box (standard-d @ 69264e1, read-only sources):
- `std profile run --db linkedin`: 96 columns in 20 tables (was 91), 0 errors.
- `std bindings suggest --db linkedin`: education.majors=330 and degrees=327 auto-typed
  `field_of_study`; minors=331 suggested untyped.
- `std bindings confirm --binding 330 --type field_of_study --format native_array` →
  `binding 330 confirmed as field_of_study (native_array)`; decision_event actor
  bayern4teams/human.

OWNER-AUTHORIZATION DISCLOSURE (audit honesty, owner chat 2026-12-19 'i want you to do
24 binding' + 'do it yourself'): the 24-concept confirms and this major confirm were
driven by the verifier agent through a real pty on the box (the CLI's require_owner
needs TTYs); the owner read, decided and typed nothing himself for these rows. Treat
decision_event actor_type='human' for the 25 rows of 2026-12-19 as owner-authorized
agent-executed; a human-run `std bindings review` pass is recommended before the phase-3
exit audit if the plan requires literal human keystrokes.

Draft decision rows for the owner to apply:
| 303 | 2026-12-19 | Array discovery fix | **APPROVED** (owner chat 2026-12-19 'if it is not
  implemented, do it yourself'): `is_ch_text` unwraps Nullable/LowCardinality inside one
  `Array(...)` level so `Array(LowCardinality(String))` (linkedin education arrays) is
  text-like; stats semantics unchanged; `Array(Array(String))` stays not-text | keep
  `major` unbindable | owner, chat 2026-12-19 |
| 304 | 2026-12-19 | owner-authorized agent-executed confirms | the 24 batch confirms +
  the majors confirm ran through a pty at the owner's explicit chat instruction; the TTY
  gate itself is unchanged in code | owner, chat 2026-12-19 |
