# P3-S13 — smallest-safe readings (impl decisions, owner rulings (a)-(e) are in #305 draft)

1. "Review-equivalent over web" = the batch endpoint (`confirm-batch`) is the non-TTY review
   path: the wizard's per-keystroke walk is inherently terminal-bound; the UI pastes a
   manifest and answers ONE sha challenge — same apply path, same events, `via=web`.
2. "The two Postgres" in ruling (d) is the refdb container (it holds both stdref and stdwork,
   per #268), so `depends_on: [refdb]` is the whole dependency; argilla/libpostal/models stay
   external through .env keys, exactly as the ruling says.
3. Container bind: the gate cannot resolve hostnames, so the container binds its own eth0
   address (RFC1918 by construction) and STD_WEB_BIND=0.0.0.0 or a public address still
   REFUSES to start — the LAN reaches the console through the published host port.
4. The API never re-implements a verb: parity routes call `cli.main` in-process (JSON body →
   argv, parser-validated); the owner mutations call the SAME domain functions the CLI
   dispatches to (new `web` echo leg only; `web=None` keeps the old TTY behavior byte-for-byte
   — proven by the untouched P3-S12 tests).
5. `env.set` needed a `work.action_type` row (FK); it is added by migration 0022 rather than
   runtime INSERT, so the audit table's contract stays migration-governed.
6. The image is tagged `std-api:<project version>` (0.1.0); releasing a new version bumps the
   compose tag + rebuild + docker save, and `std up`'s pre-check names the missing tar.
7. The token is compared with `secrets.compare_digest`; OpenAPI + /docs are token-free (schema
   is not data), everything under /api/ and /api/ui reads needs it; 401 body is one line.
