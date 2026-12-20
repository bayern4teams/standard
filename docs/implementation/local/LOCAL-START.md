# LOCAL-START — one-command startup on a laptop or an isolated server (P3-S11)

This is the CONTRACT of the four startup commands. Every machine-specific value (hosts, ports,
passwords) lives only in your untracked `.env` — never in a committed file. Commands run from
the repository checkout, the same folder that holds `.env`.

## Fresh machine, in order

1. `cp .env.example .env` is NOT needed — run `std init`. It asks for each key of
   `.env.example` in order, never echoes a secret (passwords and URLs are typed with terminal
   echo off), takes the printed default when you press Enter, and writes `.env` with mode 600.
   It refuses to touch an existing `.env` (`std doctor` checks that one instead).
2. `std up` — starts the repo-owned compose stack (`docker/refdb`) and brings the databases to
   head. OFFLINE-SAFE: it never pulls. If a pinned image is missing it stops and says exactly
   which tar to `docker load` from your release media. Finish with `std db migrate` implicitly
   done; `std up` prints the doctor at the end. Re-running `std up` when everything is up is a
   no-op that still prints the doctor.
3. `std doctor` — read-only health, one page, exit 0 only when every required check passed:
   - `env-file`: `.env` exists and is mode 600 (Fix: `chmod 600 .env`, or `std init`),
   - `env-keys`: the required keys `STD_ADMIN_URL`, `STD_REF_URL`, `STD_WORK_URL` are set,
   - reachability of `STD_WORK_URL` and `STD_REF_URL` (a URL is never printed with its password),
   - `migrations stdref` / `migrations stdwork` at head (Fix: `std db migrate`),
   - `refdb container`: the repo compose stack is running (Fix: `std up`),
   - `model endpoint ...`: the `STD_*` model endpoints are checked as WARN, never FAIL — the
     owner starts models by hand; everything except `std run` works without them.
   Every FAIL line carries a `Fix:` line with the exact next command.
4. `std down` — stops the repo compose stack only. It never removes a volume and never touches
   any other stack on the machine. `std down stdwork` refuses: stdwork lives inside the refdb
   server, and `std down refdb` is the command that stops it (the refusal says so).

## Targets

`std up [refdb|stdwork|all]` / `std down [refdb|stdwork|all]` (default `all`):
`refdb` is the compose stack, `stdwork` is the migration leg (the databases live in the same
container), `all` does both. `--stack-dir` points the commands at another compose folder
(default `docker/refdb` under the checkout).

## Offline teammate (isolated server)

Load the pinned images from the release media first
(`docker load <release-media>/<image-with-dashes>.tar` — the doctor/up failure names the exact
file), then `std init`, `std up`, `std doctor`. The full offline runbook stays the untracked
local document (its pattern: internal values live in `.env`, this file describes the contract).

## What these commands never do

- never pull an image, never write outside `.env` (`std init` only, created mode 600),
- never remove a volume or a foreign stack,
- never print a secret: the doctor shows `host:port/db`, never a user:password,
- never replace the owner-only gates: `std bindings confirm`, `std db`-writing owner commands,
  the typed challenges and the terminal requirement (02 §4) are unchanged.
