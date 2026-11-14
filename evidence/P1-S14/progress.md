# P1-S14 progress

## Test writer

Graphs: none used (the plan section, the P1-S04/S06/S13 helpers and evidence, `tests/support`, the
stdwork migrations and `src/standard/cli.py` were read directly).

### STATE

Done: `tests/contract/p1_s14/` (T01-T05, extras X01-X08), `MUTATE.txt`, `P1-S14` in
`tests/pending.txt`, `TESTS_FAIL.md`; ruff clean. Server clone A at `fa41e9c9`, log
`a-s14-test-2.log`: `17 failed in 61.08s` (all for the missing behaviour). Running: nothing.
Next command: none for the test writer (guards, then the final TEST commit).

### Choices (the plan leaves them open; simplest reading, the lead may overrule)

1. **Status function.** `standard.audit.stats.status(x, n, target)` returns `"certified"`,
   `"paused"` or `"not_yet_certified"` (the plan names it only as "Status per type"; the confidence
   is 0.95). `clopper_pearson_upper|lower(x, n, 0.95)` as in the plan. T02 (M) calls `status`.
2. **Owner-only resume text.** `std audit resume --type T --actor A --actor-type human` prints
   `type exactly: resume tier0 <type>` (the plan gives no text; 02 §4 says "typed exactly as the
   command prints it"); no terminal: exit 3 "owner-only command: run it yourself in a terminal".
3. **Seed column.** The seed is an integer of 0 to 2**64 under the key `seed` in the `evidence` or
   the `payload` of the `audit.sample` event (the plan says "recorded in the event"). The pause
   figures `n`, `x`, `lower`, `target` are in the `evidence` column of `audit.pause` (the plan says
   "evidence n, x, lower, target").
4. **Pause report file.** `audit-reports/<type>-<date>.md` under the command's working directory
   (the folder of `.env`), `<date>` = `YYYY-MM-DD`; it holds the value IDs and entity IDs of the
   wrong approvals as whole numbers. `.gitignore` must ignore `audit-reports/` (X08).
5. **Report text of `std audit report --type T`.** Format free. It must show n as a whole number,
   the lower and upper bound (a fraction within 0.0005, or a percent within 0.05) and exactly one
   status word of the plan (`not_yet_certified` does not also count as `certified`). T05: it also
   lists the `unsure` value IDs (whole numbers).
6. **`std audit pull`** takes no `--type`; it pulls every `std_audit_*` dataset of the workspace
   (the tests delete the `std_audit_*` datasets before each test, so only the test's own exist).
   It writes one `audit.result` event per answered item (actor = the reviewer's username, actor
   type `human`), sets `audit_item.verdict`, `.reviewer`, `.verdict_event`, and pauses by itself
   when the status is `paused`. A second pull writes nothing new (X06).
7. **Audit rate in T04, T05, X04, X06.** The tests append a policy version with `audit_rate = 1`
   (SQL) so that 100 or 20 items are audited from a world of 100 or 20 approvals; T03 and X03 use
   the seeded 0.05 (1,000 and 201 approvals). X03 pins the rounding: 201 x 0.05 = 10.05, so 11.
8. **Items in the tables.** X05 writes `audit_item` rows (and `audit.sample`/`audit.result` events)
   with its own SQL as `std_admin`, then runs `std audit report`; it needs `work.audit_item` as the
   plan declares it (column names exactly as in the plan).
9. **Marker.** Every test that needs the Argilla stack (T03, T04, T05, X03, X04, X06) carries
   `@pytest.mark.review`. The stack is requested in the test body, so a missing stack fails the
   test, not the collection. No browser test: Chromium cannot start on the test server.
10. **MUTATE.txt** lists `audit/stats.py` and T01, T02 (the plan's M marks). `audit/pause.py` is not
    listed: no M test reaches it.

### Open questions for the lead

1. The surfaces of choices 1, 2, 3, 4 and 5 are invented by the test writer; the plan should name
   them, or the implementer follows the tests. Recommendation: keep them.
2. `pause.py` is a core module with no M test (T04 is `review`). Recommendation: leave it out of
   `MUTATE.txt` (as now) and let the red team attack the pause; or mark X05 or X07 M later.
3. Does `std audit report` also pause? The tests do not forbid it. Recommendation: only `pull`
   pauses; `report` is read-only.
4. The plan numbers the migration `0006_audit.sql`, but `stdwork/0006` to `0009` exist; the tests
   check the table `work.audit_item`, not the file name. Recommendation: the next free number.

### What the implementer must know

- New modules `src/standard/audit/{stats,pause,sample}.py` (02 §2) and the `std audit` commands
  `draw --type T`, `pull`, `report --type T`, `resume --type T` (today all exit 2 "not
  implemented"). The sub-commands are already in `cli.py::PLANNED`; `report` and `resume` take
  `--type`; `resume` is owner-only (`--actor`, `--actor-type human`, a typed confirmation).
- Table `work.audit_item` exactly as the plan (the tests insert and read it as `std_admin`);
  `UNIQUE (mapping_id)`; `std_app` needs INSERT/UPDATE on it. The next free stdwork migration number.
- The population: current mappings (`valid_to IS NULL`), state `resolved`, `method LIKE 'tier0.%'`,
  not yet in `audit_item` (a `review` approval and the `tier0.blank` mapping are not in it, X04).
  Size `ceil(audit_rate x population)` with exact arithmetic (the rate is `numeric`; 201 x 0.05
  must give 11), a draw of an empty population gives 0 items and exit 0. `random.Random(seed)`,
  `seed = int.from_bytes(os.urandom(8))`, in the `audit.sample` event.
- The draw pushes to `std_audit_<type>` through `ArgillaAdapter.push_audit` (P1-S13): record keys
  `value_id`, `batch`, `value`, `context`, `approved_entity`. The tests read `metadata.value_id` of the
  records. The URL, key and workspace come from `STD_ARGILLA_URL`, `STD_ARGILLA_API_KEY`,
  `STD_ARGILLA_WORKSPACE` of `.env`. The tests need `uv run --extra review`.
- Pull: `ArgillaAdapter.pull(dataset)` gives `value_id`, `username`, `values["verdict"]`.
  `unsure` is stored as a verdict but is not in n or x. Errors are all verdicts but `correct`.
- Pause: new policy version (same rate and target, `tier0_paused = true`, `event_id` = the
  `audit.pause` event, actor type `rule`, `evidence` = `{n, x, lower, target}`); resume: new version
  with `tier0_paused = false`, event `audit.resume`, actor type human. `std run` already turns a
  would-be approval into `needs_review` with reason `tier0_paused` (`match/tier0.py`), and the
  paused values are re-evaluated by the next run after the resume (the policy version is part of the
  fingerprint, P1-S06 step 5).
- Not proven by the failing run (it stops at `draw`): the REST answers, the pull, the pause, the
  report text and the pseudo-TTY resume; read T04, T05, X05, X06 and X07 for their exact checks.

## Implementer

Graphs: none used (the plan, `cli.py`, `vocab.py`, `bindings/confirm.py`, `events.py`,
`review/argilla_adapter.py`, `match/pipeline.py` and the stdwork migrations were read directly).

### STATE

Done: `src/standard/audit/{__init__,stats,sample,pause}.py`, `std audit draw|pull|report|resume` in
`cli.py`, migration `stdwork/0010_audit.sql`, `.gitignore` rule, mypy override for `scipy.stats`.
Next: sync to server clone A by bundle and run `tests/contract/p1_s14` (not run yet).

### Choices

1. Migration is `0010_audit.sql` (0006 to 0009 are taken).
2. `std audit pull` pulls the dataset of every type that has audit items (the adapter cannot list
   datasets); it pauses a type only when the pull wrote a verdict for it, the status is `paused`
   and the policy is not paused yet. After a resume, the next pull with a new verdict pauses again
   while the lower bound stays above the target (the old errors still count).
3. First submitted response per record counts (`ponytail:` in `sample.py`).
4. `draw` writes no event and pushes nothing when the sample size is 0.
5. `mypy` override for `scipy.stats` (no stubs), C5 comment in `pyproject.toml`, owner approval pending.

Server run `a-s14-impl-2.log` (clone A at `960b9969`): `1 failed, 16 passed`. T03 failed: a second draw
took 48 more items (5% of the 950 not yet audited). The plan says "sample size = ceil(audit_rate x
population)" with the population "not audited yet", but T03 (plan: "a second draw with no new
approvals -> 0 items") needs a top-up reading: size = ceil(rate x (unaudited + audited)) - audited,
at most the unaudited. Implemented so; open question for the lead (choice 6).

Next command: sync by bundle, run `tests/contract/p1_s14` again (log `a-s14-impl-3`).

Server run `a-s14-impl-3.log` (clone A at `d6ea693b`): `504 passed in 188.31s` for
`tests/contract/p1_s14 tests/unit` (the 17 contract tests and the unit tests, no failure, none
skipped). Done: `P1-S14` removed from `tests/pending.txt`. Next: guards, then the closing commit.

## Red team, round 1 (stopped by the usage limit)

Graphs: not used. STATE: findings S14-RT1..RT4, OWNER OW1..OW4 in `evidence/P1-S14/REDTEAM.md`; probes in
`evidence/P1-S14/probes/`; unfinished attacks are listed there under "NOT RUN". Server clone A is at 714a45f
(branch impl/phases-0-3), my probe copies are removed, nothing of mine is running.
Next command: see the end of REDTEAM.md (probes for the NOT RUN list, run on the server under flock).

## Red-team fixes, round 1 (implementer; S14-RT1..RT4, S13-RT1, S13-RT2)

Graphs: not used (raw files; four small modules). STATE: regression tests written in
`tests/regression/p1_s14/` (RT1 two pulls, RT3 two draws, S13-RT2 two first draws, RT2 re-drawn
value, RT4 foreign records) and `tests/regression/p1_s13/` (S13-RT1 adapter pull without metadata).
Not run yet. Next: bundle-sync to clone A, run them (must fail), write `TESTS_FAIL.md`, commit
`TEST P1-S14`, then the IMPL commits (advisory lock per type in `audit/sample.py`; match by
(batch, value_id); adapter `pull` returns `value_id`/`batch` None for foreign records).
