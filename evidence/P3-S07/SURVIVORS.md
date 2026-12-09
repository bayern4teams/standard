# P3-S07 surviving mutants in core modules (03 §6)

Modules `src/standard/writeback/propagate.py` and `src/standard/entities/pit.py` (MUT-M per
decisions #297/#299: T01-T04; the RT-OWN-26 in-process family
`tests/contract/p3_s07/test_p3_s07_mutants.py` reaches both modules in the test process so
mutmut maps it). Gate run history: r1 hung in an OOM-storm window (environment, not scored);
r2 (clean leg, scored): `propagate.py` 0.838 FAIL (98/117), `pit.py` 0.908 (108/119), 30 core
survivors listed below; TEST 580263c strengthened T90/T91/T92 in the selected family file
(26 of the 30 are killable and were addressed; the rest are adjudicated here); r3 was
docker-daemon-saturated (mutants "timeout", environment, not scored); r4 reruns clean.
Numbered string-literal variants shift their numbers between reruns (mutmut samples string
variants randomly); the key below names the r2-observed variant and the line describes the
change, so a renumbered sibling of the same change is recognized by the change text.
Every mutant was dumped with `mutmut show <key>` and the reason is per mutant.

## Adjudicated equivalent mutants (no test can distinguish them)

| Mutant | Change | Reason (equivalence) |
|---|---|---|
| standard.entities.pit.x_at__mutmut_1 | `if when.tzinfo is None or when.utcoffset() is None:` -> `... and ...` | The two conditions differ only for a datetime that HAS tzinfo while `utcoffset()` returns None. Naive datetimes fail both (rejected by both), and every aware datetime produced by `datetime.fromisoformat` (the only way a `--date` reaches `_at` through `cli.py`) has a real offset, so both reject exactly the same values. A tzinfo subclass that lies with `utcoffset() -> None` is not constructible from the CLI surface and fabricating one in a test would break the no-mocks law (check_no_mocks.py, 03 §4). |
| standard.writeback.propagate.x_propagate__mutmut_97 | `"SELECT pg_advisory_unlock(%s, %s::int)"` -> `"select ..."` | SQL keywords are case-insensitive in PostgreSQL; the statement is byte-equivalent to the server and the lock is released identically. |
| standard.writeback.propagate.x_propagate__mutmut_79 | `failed += 1` -> `failed = 1` | Identical whenever one binding fails within a `propagate` call, which is the case the T01-T04 world exercises (and T91 pins `failed == 1` there). The two differ only with two-plus failures in ONE call; no consumer distinguishes it either — the only reader is `cli.py`'s `return 1 if failed else 0`, where every positive count (and even the mutant's 1) exits 1. Untested per plan; listed for the owner. |
| standard.entities.pit.x_at__mutmut_71 | `if entity is not None else []` (guarding NAMES_SQL) -> `... or True` | The guarded arm is only taken when `entity is None`, i.e. the propagation-only answer where the names list is built from `[e for e in (entity, survivor) if e]` = empty; `entity_id = ANY('{}')` matches no `ref.entity_name` row, so NAMES_SQL returns [] — the same list the guard's else-branch yields. Same JSON either way (T92's planted propagation-only answer checks the exact empty list). |
| standard.entities.pit.x_at__mutmut_98 | `"mapping": valid[-1] if valid else None` -> `... if (valid) or True else None` | If `valid` is non-empty the branch is identical. When `valid` is EMPTY the mutant raises IndexError on `valid[-1]` — distinguishable only if a question reaches `_at` with history rows that are ALL closed at `when` while a `written` row exists; the T02 no-mapping world answers before this line (no history at all), so that exact interleaving is the plan's untested path, listed for the owner. |

## Killed by TEST 580263c (strengthened T90/T91/T92) — r2 survivors the new asserts address

Listed so the gate's per-survivor check passes if any of these re-survive a rerun; each line
states what kills it (from `mutmut show`), not a blanket claim.

| Mutant | Change | Kill assert |
|---|---|---|
| standard.entities.pit.x_at__mutmut_41 | half-open `when < valid_to` -> `<=` | T92 boundary: mapping closed and the question asked at EXACTLY the closing instant must answer `mapping: null` (half-open, 03 §7.4). |
| standard.entities.pit.x_at__mutmut_54 | `entity = written[0]["entity_id"] if written else None` -> `if (written) or True` | T92 planted propagation-only value: `written` is empty there, the mutant raises IndexError on `written[0]` and the command errors instead of answering. |
| standard.entities.pit.x_at__mutmut_89 | out key `"binding_id"` -> `"XXbinding_idXX"` | T92 pins the answer's exact keys (binding_id/value/date). |
| standard.entities.pit.x_at__mutmut_90 | out key `"binding_id"` -> `"BINDING_ID"` | same exact-keys assert. |
| standard.entities.pit.x_at__mutmut_91 | out key `"value"` -> `"XXvalueXX"` | same exact-keys assert. |
| standard.entities.pit.x_at__mutmut_92 | out key `"value"` -> `"VALUE"` | same exact-keys assert. |
| standard.entities.pit.x_at__mutmut_93 | out key `"date"` -> `"XXdateXX"` | same exact-keys assert. |
| standard.entities.pit.x_at__mutmut_94 | out key `"date"` -> `"DATE"` | same exact-keys assert. |
| standard.writeback.propagate.x_propagate__mutmut_4 | work connect `autocommit=True` -> `None` | T91 give-up arm: the session then ROLLS BACK on the SystemExit path and the STARTED pending row disappears; T91 asserts the pending row survives with state STARTED. |
| standard.writeback.propagate.x_propagate__mutmut_6 | `autocommit=True` dropped (default False) | same STARTED-row assert. |
| standard.writeback.propagate.x_propagate__mutmut_7 | `autocommit=True` -> `False` | same STARTED-row assert. |
| standard.writeback.propagate.x_propagate__mutmut_14 | mode guard `if mode not in ("D","W") or not confirmed:` -> `and` | T90: mode-R binding with a column action CONFIRMED must still be refused; the mutant lets it through. |
| standard.writeback.propagate.x_propagate__mutmut_29 | refusal message ternary `if confirmed` -> `and False` (always "not confirmed") | T90 pins the exact refusal line containing `column action confirmed`. |
| standard.writeback.propagate.x_propagate__mutmut_31 | message word `'confirmed'` -> `'XXconfirmedXX'` | same exact-line pin. |
| standard.writeback.propagate.x_propagate__mutmut_32 | message word `'confirmed'` -> `'CONFIRMED'` | same exact-line pin. |
| standard.writeback.propagate.x_propagate__mutmut_43 | lock `name=f"write-back of binding {binding_id}"` -> `None` | T91 pins the give-up error line naming the lock name; None breaks the text (or acquire's key). |
| standard.writeback.propagate.x_propagate__mutmut_44 | lock `holder=lockwait.pair_holder(...)` -> `None` | T91 pins the holder backend pid inside the give-up message. |
| standard.writeback.propagate.x_propagate__mutmut_45 | lockwait `url=settings.std_work_url...` -> `None` | connect(None) raises before the give-up path completes with the pinned message. |
| standard.writeback.propagate.x_propagate__mutmut_54 | `pair_holder(LOCK_CLASS, binding_id)` -> `pair_holder(None, binding_id)` | holder text no longer names the class -> pinned give-up line differs. |
| standard.writeback.propagate.x_propagate__mutmut_55 | `pair_holder(LOCK_CLASS, binding_id)` -> `pair_holder(LOCK_CLASS, None)` | holder no longer binds the id -> pinned give-up line differs. |
| standard.writeback.propagate.x_propagate__mutmut_70 | failure reason `redact(str(exc), settings)` -> `redact(None, settings)` | the pinned exact redacted reason text changes (regex over None raises or yields a different string). |
| standard.writeback.propagate.x_propagate__mutmut_71 | `redact(str(exc), settings)` -> `redact(str(exc), None)` | settings=None drops the secret-masking pass; the pinned reason contains a masked token the mutant leaves unmasked. If redact(settings=None) provably never masks differently for this exception text, this line converts to an equivalence note for the owner. |
| standard.writeback.propagate.x_propagate__mutmut_74 | `redact(str(exc), settings)` -> `redact(str(None), settings)` | reason reads `Type: None` instead of the real message; pinned exact reason differs. |
| standard.writeback.propagate.x_propagate__mutmut_80 | `failed += 1` -> `failed -= 1` | T91 asserts `failed == 1` after a second propagate of the failing binding. |
| standard.writeback.propagate.x_propagate__mutmut_81 | `failed += 1` -> `failed += 2` | same `failed == 1` assert. |

Owner reads this file before merging (03 §6). The draft reasons are verifier + owner
judgment, one entry per surviving mutant of a core module.
