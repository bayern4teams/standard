# P3-S11 DECISIONS — smallest safe readings of the midnight spec

Ambiguities in OPS-UX-2026-12-19-spec.md P3-S11 and the readings chosen (no question was
possible in the midnight run; owner may overrule at review).

1. Plan-file placement. The spec says "docs first: plan step text + decision-log draft row".
   `docs/implementation/40-phase-3.md` and `docs/decision-log.md` match NEVER_RE of the LOCKED
   guard `check_contract_untouched.sh` (cloud mode): no agent commit may touch them, and
   self-authoring `commit-allowlist.txt` entries would forge owner approval. Chosen: the plan
   step text and the draft row #301 are committed in `evidence/P3-S11/progress.md`; the owner
   applies them to the plan and decision log at merge.
2. `docs/implementation/LOCAL-START.md` is ALSO NEVER_RE-locked (single-segment plan path).
   Chosen: committed as `docs/implementation/local/LOCAL-START.md` (contract only, no internal
   values); the owner moves it to the spec's path at merge if they want it there.
3. "stdwork compose" does not exist: stdwork is a database inside the refdb container
   (docker/refdb/init creates stdref AND stdwork). Chosen: `up` target `stdwork` = the migrate
   leg; `up all` = compose up + migrate + doctor; `up refdb` = compose up only.
4. "migrations at head (10/17)": the counts in the spec are stale (11 stdref + 21 stdwork
   files today). Chosen: head = applied set == file set per database (plus the sha-unchanged
   check), never a hardcoded count.
5. `std down stdwork` — stopping it would stop refdb too (shared container). Spec: "stops only
   repo-owned compose stacks". Chosen: refuse with `Fix: std down refdb` — refusing stops less
   than the owner asked for; silently stopping refdb under a "stdwork" name could stop more.
6. refdb-container check: the pgvector image has no HEALTHCHECK, so health = the repo compose
   stack's services are running (`docker compose ps -q <service>` non-empty), plus the URL
   reachability checks. Tests stub the docker leg with a real executable that logs every call
   (the sanctioned real-subprocess seam) and run the DB legs against live fixture databases.
7. `std doctor` required checks: the three keys Settings itself requires
   (STD_ADMIN_URL/STD_REF_URL/STD_WORK_URL). STD_REF_READER_PASSWORD stays optional here
   (Settings default empty) — doctor checks it through the D20b consumers, not here.
8. Model endpoints: WARN on any non-2xx/3xx or unreachable, PASS when answering; never FAIL
   (spec wording). Keys: STD_EMBED/RERANK/DECISION/LLM_URL.
9. `std up` exit code = did its own steps succeed; the implicit doctor is printed but does not
   change the exit code (`up refdb` alone on an unmigrated machine would otherwise exit 1 for
   something `up refdb` deliberately did not do). `std doctor` is the readiness gate.
10. Missing pinned image: `docker image inspect` per compose image BEFORE any compose call;
    the Fix names `docker load <release-media>/<image>.tar` with `/` and `:` replaced by `-`
    (a slash inside the tar name would point outside the media folder).
11. `std init` secret rule: keys ending `_URL`, `_PASSWORD`, `_API_KEY` are read with terminal
    ECHO off (termios on stdin — works under a pty without a controlling terminal, where
    `getpass` would fall back to an echoing read). Their example defaults are never shown.
    Other keys show their `.env.example` value as a default and an empty answer takes it.
12. `std up`/`doctor` take `--stack-dir` (default `docker/refdb` under the cwd) so the commands
    work from the checkout and tests can point them at a fixture compose folder. No new
    settings key (the spec keeps `.env` the only settings source).
