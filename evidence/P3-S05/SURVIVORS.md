# P3-S05 surviving mutants in core modules (03 §6)

Module `src/standard/entities/merge.py` (MUT-M per decisions #297/#299: T01 + T03; the RT-OWN-26
in-process family `tests/contract/p3_s05/test_p3_s05_mutants.py` reaches the command in the test
process so mutmut maps it). The gate run of 2026-12-09 13:3x scored 241 of 275 runs killed or
timed out (kill_rate 0.876, 34 survivors; `~/std-logs/mutm-gate-P3-S05-5.log`); the added
T93-T95 tests and the pinned prompts/subjects/messages target 16 of the 34 (each kill named
below). The r7 rerun at 18:01 scored kill_rate 0.938 — 17 died, but
`x_merge_accepted__mutmut_9` survived again for a real reason its old kill-record line missed:
in every `merge_accepted` run T91 planted, the out-of-pair suggestion was the LAST row of
`ACCEPTED_SQL`, so `continue` and `break` render the identical skip text (equivalent on the
tested inputs); the T91 extension (2c45011) plants a SECOND out-of-pair suggestion, so the
first note is no longer last and the next gate leg kills it. That leg scored: the r8 rerun
of 2026-12-10 14:2x (log `~/std-logs/mutm-gate-P3-S05-8.log`) scored kill_rate 0.942 — 253
killed + 6 timeout / 275, 16 survivors — and `x_merge_accepted__mutmut_9` died there, as
predicted; it no longer stands in the survivor roster, only in its kill record below.
Versus r7's list, two numbered string-literal variants swapped identity between the reruns
(`x_merge__mutmut_26` killed, `x_merge__mutmut_30` back), the sampling effect noted below —
both stay named. `evidence/P3-S05/mutation.json` of r8 records the final score. What
remains is listed per-mutant with its change (mutmut `show`). Numbered string-literal
variants shift between reruns because mutmut samples a varying number of them; each line
names every variant observed (draft reason — verifier + owner judgment).

| Mutant | Change | Draft reason (equivalence / untested path) |
|---|---|---|
| standard.entities.merge.x_check_pending__mutmut_4 | `pending_entity_events(work, [a, b], [])` becomes `[..., None]` | the third list feeds `= ANY(%(into)s)` in `PENDING_ENTITY_SQL`; `x = ANY(NULL)` and `x = ANY('{}')` are both never true, and merge always passes the empty literal — every event set matches identically (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_17 | same empty-into literal inside `check_pending`'s call | same line (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_6 | `take_applier_lock(work, settings)` becomes `(work, None)` | per `take_applier_lock`'s own docstring, without settings only the holder lookup and the configured wait differ — both render exclusively in the give-up line of a contended lock; the accepted tests never contend the applier lock, and the acquisition itself is exercised by every merge (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_8 | `take_applier_lock(work, settings)` drops the settings argument | same line (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_23 | prompt `print(..., flush=True)` becomes `flush=None` | stdout in the confirmation path is a terminal (owner_call's pty, the real CLI a tty): the text wrapper line-buffers and flushes at the newline, so the owner sees the prompt at the same moment (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_25 | prompt `print(...)` loses the `flush` argument | same line (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_26 | prompt `print(..., flush=True)` becomes `flush=False` | same line (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_30 | the EOF branch `answer = ""` becomes `answer = None` | the answer is compared only against the expected phrase and never printed (the refusal message quotes the expected phrase, pinned by T01's family test); every falsy/other value takes the identical refusal branch (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_31 | the EOF branch `answer = ""` becomes `answer = "XXXX"` | same line (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_77 | `moved = row[0] if row else 0` becomes `if (row) or True` | `MOVED_SQL` is an aggregate over a CTE — it returns exactly one row for every execution, so the `else` arm is unreachable and both forms read `row[0]` (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge__mutmut_79 | `moved = row[0] if row else 0` becomes `else 1` | same unreachable arm; T93 pins the real zero through the reachable arm (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge_accepted__mutmut_38 | list prompt `print(..., flush=True)` becomes `flush=None` | same line as the merge prompt flush mutants (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge_accepted__mutmut_40 | list prompt `print(...)` loses the `flush` argument | same line (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge_accepted__mutmut_41 | list prompt `print(..., flush=True)` becomes `flush=False` | same line (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge_accepted__mutmut_45 | the EOF branch `answer = ""` becomes `answer = None` | same line as merge__30/31; the refusal message is pinned by the family test (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge_accepted__mutmut_46 | the EOF branch `answer = ""` becomes `answer = "XXXX"` | same line (draft reason — verifier + owner judgment) |
| standard.entities.merge.x_merge_accepted__mutmut_56 | the inner `merge(..., confirm=False)` becomes `confirm=None` | `merge` uses the flag only as `if confirm:`; `None` and `False` take the identical branch, and the confirmation happens once for the whole list (decision 13), pinned by T91's family test (draft reason — verifier + owner judgment) |

The killed-with-new-tests mutants (for the record; full keys so a re-survivor of any rerun is
still named, each with its own kill): `standard.entities.merge.x_check__mutmut_10` and
`standard.entities.merge.x_check__mutmut_11` (the two self-merge message variants — exact-message
assertion in T90's family test, casing included); `standard.entities.merge.x_merge__mutmut_28`
and `standard.entities.merge.x_merge__mutmut_29` and
`standard.entities.merge.x_merge_accepted__mutmut_43` and
`standard.entities.merge.x_merge_accepted__mutmut_44` (the `input("> ")` prompt variants in both
confirmation paths — the pinned prompt line and its `"> "`);
`standard.entities.merge.x_merge_accepted__mutmut_33` (two-item list separator — pinned list
line); `standard.entities.merge.x_merge__mutmut_59` (event subject — pinned subject);
`standard.entities.merge.x_merge__mutmut_66` (apply label — T95 names the merge label in the
poisoned-outbox error); `standard.entities.merge.x_merge__mutmut_92` (one-line summary of a
zero-mapping merge — T93); `standard.entities.merge.x_merge_accepted__mutmut_9` (loop
continue/break — killed only once the note is made non-last; see the header — T91's extended
second out-of-pair row carries this kill; it survived r7 as equivalent-on-tested-inputs);
and the six `register` action-string variants
`standard.entities.merge.x_register__mutmut_1`, `standard.entities.merge.x_register__mutmut_5`,
`standard.entities.merge.x_register__mutmut_6`, `standard.entities.merge.x_register__mutmut_7`,
`standard.entities.merge.x_register__mutmut_11`, `standard.entities.merge.x_register__mutmut_12`
(T94 re-registers into emptied action tables, where a renamed or None action stops the outbox
with `no handler registered for action 'entity.merge'`).
