"""The `std` command line (02-stack-and-layout.md §4).

One argparse program with sub-command groups. A command whose step is not built yet prints
"not implemented in this version" and exits 2. Steps remove their commands from `PLANNED` as they
implement them.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote

import psycopg
from pydantic import ValidationError

from standard import events
from standard.config import ConfigError, Settings
from standard.db import migrate as migrations

EXIT_NOT_IMPLEMENTED = 2
EXIT_WAITING_VACUUM = 4  # `std writeback apply`: autovacuum has not cleaned the table (P1-S09)
EXIT_ENDPOINT_DOWN = 5  # `std run --phase P`: the phase's model endpoint is down (P2-S08)

# Command groups of 02 §4. A group with no sub-commands is a command itself.
PLANNED: dict[str, tuple[str, ...]] = {
    "db": ("migrate", "status"),
    "events": ("apply",),
    "refdata": ("check", "fetch", "register-manual", "load", "seed", "suggest", "status", "prune"),
    "profile": ("run",),
    "bindings": (
        "suggest",
        "list",
        "confirm",
        "reject",
        "set-context",
        "confirm-batch",
        "review",
    ),
    "writemode": ("detect", "confirm"),
    "actions": ("suggest", "confirm"),
    "run": (),
    "writeback": ("plan", "apply", "undo"),
    "review": ("push", "pull"),
    "audit": ("draw", "pull", "report", "resume"),
    "vocab": ("load", "approve"),
    "model": ("register", "send"),
    "bench": ("run", "report"),
    "policy": ("approve",),
    "release": ("daily", "diff", "impact", "apply"),
    "entity": ("show", "at", "merge", "split"),
    "ops": ("orphan-check", "backup", "restore-test"),
    # one-command startup (P3-S11): groups with no sub-commands
    "doctor": (),
    "up": (),
    "down": (),
    "init": (),
    # the web console (P3-S13): owner-only token printing + the bind-guarded server
    "console": ("token", "serve"),
}

# The startup groups run before Settings exists: doctor reads a possibly broken .env, init
# generates it, and down needs no settings at all (P3-S11).
STARTUP_GROUPS = ("doctor", "up", "down", "init")


# `std refdata` commands built so far (P0-S06, P0-S07) and the options each needs; the other
# commands of the group still print "not implemented".
REFDATA_BUILT = {
    "check": (),
    "fetch": ("source",),
    "register-manual": ("source", "version", "path"),
    "load": ("source", "version"),
    "seed": (),
    "suggest": (),
    "status": (),
    "prune": ("source",),
}


def add_refdata_arguments(leaf: argparse.ArgumentParser, command: str) -> None:
    """The options of `std refdata check|fetch|register-manual|load|status` (02 §4)."""
    if command == "status":
        leaf.add_argument(
            "--report",
            action="store_true",
            help="also write the phase-0 size report to evidence/P0-S17/refdata.json",
        )
        return
    if command == "seed":
        leaf.add_argument("--type", help="seed only this entity type, e.g. occupation (02 §4)")
        leaf.add_argument(
            "--backfill-translit",
            action="store_true",
            help="only fill ref.entity_name.translit_name of names seeded before stdref/0009",
        )
        return
    if command == "suggest":
        return
    if command == "prune":
        leaf.add_argument("--source", help="source code, e.g. cip2020")
        leaf.add_argument("--actor-type", help="must be human (owner-only command)")
        return
    # ponytail: the needed options are checked in refdata_command, not required here, so that
    # `std refdata fetch` alone still parses (tests/unit/test_cli.py) and then says how to fix.
    leaf.add_argument("--source", help="source code, e.g. psl (see refdata/sources.py)")
    if command != "check":
        leaf.add_argument("--version", help="release version")
    if command == "register-manual":
        leaf.add_argument("--path", type=Path, help="folder with the files the owner downloaded")
        mode = leaf.add_mutually_exclusive_group()
        mode.add_argument("--copy", action="store_true", help="copy the files (the default)")
        mode.add_argument("--move", action="store_true", help="move the files")


def _rate(text: str) -> Decimal:
    """argparse type of `--error-target`: a finite decimal number, else a usage error (exit 2)."""
    try:
        value = Decimal(text)
    except ArithmeticError:
        value = Decimal("NaN")
    if not value.is_finite():
        raise argparse.ArgumentTypeError(f"{text!r} is not a number. Fix: pass a rate such as 0.01")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="std", description="Entity standardization.")
    groups = parser.add_subparsers(dest="group", required=True, metavar="GROUP")
    for group, commands in PLANNED.items():
        group_parser = groups.add_parser(group, help=f"std {group}")
        if commands:
            leaves = group_parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
            for command in commands:
                leaf = leaves.add_parser(command, help=f"std {group} {command}")
                if group == "db":
                    leaf.add_argument("--verbose", action="store_true", help="show why it failed")
                if (group, command) == ("db", "migrate"):
                    leaf.add_argument(
                        "--target", choices=(*migrations.DATABASES, "all"), default="all"
                    )
                if group == "refdata" and command in REFDATA_BUILT:
                    add_refdata_arguments(leaf, command)
                if (group, command) == ("release", "daily"):
                    leaf.add_argument("--dry-run", action="store_true", help="list the due sources")
                    leaf.add_argument("--now", type=datetime.fromisoformat, default=None)
                if (group, command) == ("release", "diff"):
                    leaf.add_argument("--source", help="source code, e.g. cip2020")
                    leaf.add_argument("--version", help="the release version to diff")
                    leaf.add_argument(
                        "--delta", action="store_true", help="releases/S/V holds only the changes"
                    )
                if (group, command) == ("entity", "merge"):  # owner-only
                    # ponytail: the needed options are checked in entity_command, as for `model`.
                    leaf.add_argument("--from", dest="from_", type=int, help="entity_id to merge")
                    leaf.add_argument("--into", type=int, help="entity_id of the survivor")
                    leaf.add_argument("--reason", help="why the entities are the same")
                    leaf.add_argument(
                        "--accepted",
                        action="store_true",
                        help="perform the accepted std_merge_suggest review items (P3-S05)",
                    )
                    leaf.add_argument("--actor", help="the owner's name")
                    leaf.add_argument("--actor-type", help="must be human (owner-only command)")
                if (group, command) == ("entity", "at"):
                    # ponytail: the needed options are checked in entity_command, as for `merge`.
                    leaf.add_argument("--binding", type=int, help="binding_id")
                    leaf.add_argument("--value", help="the value as the source spells it")
                    leaf.add_argument(
                        "--context", type=json.loads, default={}, help="the value's context, JSON"
                    )
                    leaf.add_argument(
                        "--date", type=datetime.fromisoformat, help="ISO 8601 date or timestamp"
                    )
                if (group, command) == ("entity", "split"):  # owner-only
                    leaf.add_argument("--entity", type=int, help="entity_id to split")
                    leaf.add_argument("--into-new", type=int, help="how many new entities")
                    leaf.add_argument("--reason", help="why the entity is split")
                    leaf.add_argument("--actor", help="the owner's name")
                    leaf.add_argument("--actor-type", help="must be human (owner-only command)")
                if (group, command) in (("release", "impact"), ("release", "apply")):
                    leaf.add_argument("--source", help="source code, e.g. cip2020")
                    leaf.add_argument("--version", help="the diffed release version")
                if group == "vocab":
                    leaf.add_argument("--file", type=Path, help="the vocabulary YAML file")
                if (group, command) == ("vocab", "approve"):
                    leaf.add_argument("--actor", help="the owner's name")
                    leaf.add_argument("--actor-type", help="must be human (owner-only command)")
                if (group, command) == ("model", "register"):  # owner-only
                    # ponytail: the needed options are checked in model_command, so that
                    # `std model register` alone still parses (tests/unit/test_cli.py).
                    leaf.add_argument("--key")
                    leaf.add_argument("--role", choices=("embedder", "reranker", "decision", "llm"))
                    leaf.add_argument("--family")
                    leaf.add_argument("--served-name")
                    leaf.add_argument("--dims", type=int, help="embedders only")
                    leaf.add_argument("--licence")
                    leaf.add_argument("--actor", help="the owner's name")
                    leaf.add_argument("--actor-type", help="must be human (owner-only command)")
                if (group, command) == ("policy", "approve"):  # owner-only
                    # ponytail: the needed options are checked in policy_command, as for `model`.
                    leaf.add_argument("--report", type=Path, help="folder of `std bench report`")
                    leaf.add_argument("--type", help="entity type, e.g. occupation")
                    leaf.add_argument("--error-target", type=_rate, help="new error target (D5)")
                    leaf.add_argument("--actor", help="the owner's name")
                    leaf.add_argument("--actor-type", help="must be human (owner-only command)")
                if (group, command) == ("bench", "run"):
                    leaf.add_argument("--config", type=Path, help="the benchmark config (YAML)")
                    leaf.add_argument(
                        "--final", action="store_true", help="the test split, once per config"
                    )
                if (group, command) == ("model", "send"):
                    # ponytail: the options are checked in model_command, as for `register`.
                    leaf.add_argument("--role", choices=("embed", "llm"))
                    leaf.add_argument("--binding", type=int, help="the binding ID")
                if (group, command) == ("profile", "run"):
                    leaf.add_argument("--db", help="NAME of the SRC_<NAME>_* block in .env")
                    leaf.add_argument("--schema", help="profile only this schema")
                if group == "bindings":
                    add_bindings_arguments(leaf, command)
                if group in ("writemode", "actions", "writeback"):
                    add_actions_arguments(leaf, group, command)
                if group == "audit" and command != "pull":
                    leaf.add_argument("--type", help="entity type, e.g. skill")
                if group == "review":
                    leaf.add_argument(
                        "--type", help="entity type, e.g. skill, or relation_suggest, merge_suggest"
                    )
                if (group, command) == ("audit", "resume"):  # owner-only
                    leaf.add_argument("--actor", help="the owner's name")
                    leaf.add_argument("--actor-type", help="must be human (owner-only command)")
        elif group in ("up", "down"):
            group_parser.add_argument(
                "target",
                nargs="?",
                choices=("refdb", "stdwork", "all"),
                default="all",
                help="which repo-owned stack (default all)",
            )
            group_parser.add_argument(
                "--stack-dir",
                type=Path,
                help="folder holding compose.yml (default: docker/refdb under the cwd)",
            )
        elif group == "doctor":
            group_parser.add_argument(
                "--stack-dir",
                type=Path,
                help="folder holding compose.yml (default: docker/refdb under the cwd)",
            )
        elif group == "run":
            group_parser.add_argument("--binding", type=int, help="binding_id (a confirmed one)")
            group_parser.add_argument("--db", help="NAME of a source database (all its bindings)")
            group_parser.add_argument("--tiers", default="0", help="tiers to run (only 0 so far)")
            group_parser.add_argument(
                "--phase",
                choices=("tier0", "tier1", "rerank", "tier2", "tier3"),
                help="run one phase (rerank and tier2 are not built)",
            )
    return parser


def add_bindings_arguments(leaf: argparse.ArgumentParser, command: str) -> None:
    """The options of `std bindings ...` (02 §4)."""
    if command == "suggest":
        leaf.add_argument("--db", help="NAME of the SRC_<NAME>_* block in .env")
    elif command == "list":
        leaf.add_argument("--status", choices=("suggested", "confirmed", "rejected"))
    elif command == "confirm-batch":  # owner-only (P3-S12)
        leaf.add_argument(
            "--file", type=Path, help="JSON manifest of {binding_id, entity_type, format}"
        )
        leaf.add_argument("--actor", help="the owner's name")
        leaf.add_argument("--actor-type", help="must be human (owner-only command)")
    elif command == "review":  # owner-only walk (P3-S12)
        which = leaf.add_mutually_exclusive_group()
        which.add_argument("--db", help="NAME of a source database (all its bindings)")
        which.add_argument("--all", action="store_true", help="every source database")
        leaf.add_argument(
            "--status", choices=("suggested", "confirmed", "rejected"), default="suggested"
        )
        leaf.add_argument("--actor", help="the owner's name")
        leaf.add_argument("--actor-type", help="must be human (owner-only command)")
    else:  # confirm, reject, set-context: owner-only
        leaf.add_argument("--binding", type=int, help="binding_id")
        leaf.add_argument("--actor", help="the owner's name")
        leaf.add_argument("--actor-type", help="must be human (owner-only command)")
        if command == "confirm":
            leaf.add_argument("--type", help="entity type, e.g. skill")
            leaf.add_argument(
                "--format", help="atomic | json_array | native_array | delimited:<sep>"
            )
        elif command == "reject":
            leaf.add_argument("--reason", help="why the binding is rejected")
        else:
            leaf.add_argument("--context-sql", type=Path, help="JSON file with the binding context")


def add_actions_arguments(leaf: argparse.ArgumentParser, group: str, command: str) -> None:
    """The options of `std writemode ...`, `std actions ...` and `std writeback apply` (02 §4)."""
    if group == "writeback":
        leaf.add_argument("--binding", type=int, help="binding_id")
        if command == "apply":
            leaf.add_argument("--chunk-rows", type=int, help="rows per chunk (default 10000)")
            leaf.add_argument(
                "--pending", action="store_true", help="retry the bindings in writeback_pending"
            )
        if command == "undo":  # owner-only
            leaf.add_argument("--batch", type=int, help="batch_id of the batch to undo")
            leaf.add_argument("--actor", help="the owner's name")
            leaf.add_argument("--actor-type", help="must be human (owner-only command)")
        return
    if group == "writemode":
        leaf.add_argument("--db", help="NAME of the SRC_<NAME>_* block in .env")
        if command == "confirm":
            leaf.add_argument("--mode", choices=("D", "W", "R"), help="the write mode")
    else:
        leaf.add_argument("--binding", type=int, help="binding_id")
        if command == "confirm":
            leaf.add_argument(
                "--add-id-columns", action="store_true", help="add the ID and status columns"
            )
            leaf.add_argument("--in-place", action="store_true", help="also correct in place")
    if command == "confirm":  # owner-only
        leaf.add_argument("--actor", help="the owner's name")
        leaf.add_argument("--actor-type", help="must be human (owner-only command)")


# A password in a connection string: `user:password@` in a URI, or `password=...` in a URI query
# or in key/value conninfo. A malformed password may hold spaces or a raw `@`. Over-redacting is
# safe, a leak is not.
_URI_PASSWORD_LAST = re.compile(r"://[^:/?#@\s]*:(.*)@")  # up to the last `@`
_URI_PASSWORD_FIRST = re.compile(r"://[^:/?#@\s]*:([^@]*)@")  # up to the first `@`
_KEY_PASSWORD = re.compile(r"password\s*=\s*['\"]?([^&'\"\n]+)")
# An error message may echo only a part of a malformed password (RT-OWN-13 round 2).
_FRAGMENT_SPLIT = re.compile(r"[\s@]+")
# ponytail: fragments shorter than 4 characters are not redacted (they would blank out ordinary
# words); a password that leaks only in such short pieces stays visible in part.
_MIN_FRAGMENT = 4


def _password_candidates(url: str) -> set[str]:
    """Every string that may be the password inside a connection string, parsed or not."""
    found: set[str] = set()
    for pattern in (_URI_PASSWORD_LAST, _URI_PASSWORD_FIRST, _KEY_PASSWORD):
        found |= {m[1] for m in pattern.finditer(url)}
    # A tool may print the password as typed (percent-encoded) or decoded.
    found |= {unquote(f) for f in found}
    return found | {
        part for f in found for part in _FRAGMENT_SPLIT.split(f) if len(part) >= _MIN_FRAGMENT
    }


def redact(text: str, settings: Settings) -> str:
    """Remove every secret of the settings from text (§3.2: secrets are never printed).

    Never raises: a malformed URL is scanned with regexes, and any other failure hides the text.
    """
    try:
        secrets = [s.password for s in settings.sources.values()]
        secrets += [settings.std_ref_reader_password, settings.std_gpu_api_key]
        secrets += [settings.std_argilla_api_key]
        values = {s.get_secret_value() for s in secrets}
        for url in (settings.std_admin_url, settings.std_ref_url, settings.std_work_url):
            values.add(url.get_secret_value())
            values |= _password_candidates(url.get_secret_value())
        for value in sorted(values - {""}, key=len, reverse=True):
            text = text.replace(value, "***")
    except Exception:
        return "*** (redaction failed; the text is hidden)"
    return text


def startup_command(args: argparse.Namespace) -> int:
    """`std doctor|up|down|init` (P3-S11): before Settings, so doctor can diagnose a broken
    .env and init can generate one; every failure is one red-free line with a Fix (J11)."""
    from standard.config import ENV_FILE
    from standard.ops import startup

    stack = (
        args.stack_dir if getattr(args, "stack_dir", None) else Path.cwd() / startup.STACK_DEFAULT
    )
    try:
        if args.group == "doctor":
            lines, code = startup.doctor_report(ENV_FILE, stack)
            print("\n".join(lines))
            return code
        if args.group == "up":
            return startup.up(args.target, stack, ENV_FILE)
        if args.group == "down":
            return startup.down(args.target, stack)
        return startup.init(Path.cwd() / ".env.example", ENV_FILE)
    except startup.StartupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (OSError, EOFError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


def console_command(args: argparse.Namespace) -> int:
    """`std console token|serve` (P3-S13 ruling (a)): owner-only — `require_owner`'s human+TTY
    half is enforced (the token is printed in a terminal, and the server start is exactly the
    "a human started it" proof the ruling asks for). Runs before Settings: token printing must
    work with any .env, and serve reads STD_WEB_* from the compose environment itself."""
    import secrets

    from standard.api import gate
    from standard.vocab import EXIT_OWNER_ONLY, OwnerOnlyError, require_owner

    try:
        require_owner("human")  # this command is the owner's own; the TTY half is enforced
    except OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_OWNER_ONLY
    if args.command == "token":
        print(
            "Put the next line in the compose environment as STD_WEB_TOKEN and restart "
            "std-api; rotate = run this again and restart. The token:"
        )
        print(secrets.token_urlsafe(32))
        return 0
    bind = os.environ.get("STD_WEB_BIND", "127.0.0.1")
    token = os.environ.get("STD_WEB_TOKEN", "")
    if not token:
        print(
            "error: STD_WEB_TOKEN is unset. Fix: run `std console token` and put the printed "
            "token in the compose .env",
            file=sys.stderr,
        )
        return 1
    try:
        gate.assert_bind(bind)
    except gate.BindRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    from standard.api import serve

    return serve.run(bind=bind, token=token)


def db_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std db migrate` and `std db status`: the admin role on the stdref and stdwork databases."""
    admin = settings.std_admin_url.get_secret_value()
    apps = {
        "stdref": settings.std_ref_url.get_secret_value(),
        "stdwork": settings.std_work_url.get_secret_value(),
    }
    target = getattr(args, "target", "all")
    root = migrations.migrations_dir()
    try:
        lines = []
        for db in migrations.DATABASES:
            if target in (db, "all"):
                url = migrations.database_url(admin, apps[db])
                if args.command == "migrate":
                    n = migrations.migrate(db, url, root, lock_wait_s=settings.std_lock_wait_s)
                    lines.append(f"{db}: {n} applied")
                else:
                    lines += migrations.status(db, url, root)
    except migrations.MigrationError as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except Exception as exc:  # ponytail: any failure here must stay one redacted line
        print(
            f"error: std db {args.command} failed. Fix: start docker/refdb, check the host, port "
            "and password in STD_ADMIN_URL, STD_REF_URL and STD_WORK_URL in .env, or run with "
            "--verbose to see the cause.",
            file=sys.stderr,
        )
        if args.verbose:
            print(f"detail: {type(exc).__name__}: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    if args.command == "migrate":
        print("std db migrate: " + ", ".join(lines))
    else:
        print("\n".join(lines))
    return 0


def events_command(settings: Settings) -> int:
    """`std events apply`: apply pending outbox events to stdref until nothing is pending."""
    from standard.refdata import stage  # lazy: it loads httpx through the registry

    stage.register()  # the handlers of the actions that steps have built
    applied = skipped = 0
    try:
        with (
            psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
            psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        ):
            events.take_applier_lock(work, settings)
            while True:
                report = events.apply_pending(ref, work)
                applied, skipped = applied + report.applied, skipped + report.skipped
                if report.failed_event is not None:
                    print(
                        f"error: event {report.failed_event} failed: "
                        f"{redact(str(report.error), settings)}. Fix the cause, then run "
                        "`std events apply` again; later events wait for it.",
                        file=sys.stderr,
                    )
                    return 1
                if not report.applied + report.skipped:
                    break
    except psycopg.Error as exc:
        print(
            "error: std events apply failed. Fix: start docker/refdb, run `std db migrate`, and "
            f"check STD_REF_URL and STD_WORK_URL in .env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(f"std events apply: {applied} applied, {skipped} already applied")
    return 0


def refdata_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std refdata check|fetch|register-manual` (P0-S06), `load` and `status` (P0-S07), `seed`
    (P0-S13)."""
    # lazy: only these commands need httpx and the registry
    from standard.refdata import fetch, stage

    if args.command == "status":
        return status_command(settings, args.report)
    if args.command == "seed":
        return seed_command(settings, args.type, args.backfill_translit)
    if args.command == "prune":
        return prune_command(settings, args)
    if args.command == "suggest":
        return suggest_command(settings)
    missing = [f"--{n}" for n in REFDATA_BUILT[args.command] if getattr(args, n) is None]
    if missing:
        print(f"error: std refdata {args.command} needs {' '.join(missing)}", file=sys.stderr)
        return 2
    if settings.std_data_dir is None:
        print(
            "error: STD_DATA_DIR is not set. Fix: set STD_DATA_DIR in .env to the folder that "
            "holds releases/",
            file=sys.stderr,
        )
        return 1
    try:
        if args.command == "load":
            line = stage.load(settings, settings.std_data_dir, args.source, args.version)
            print(f"std refdata load: {line}")
            if args.source == "gleif":  # decision 14 of 2026-11-18: MERGED suggests, never merges
                from standard.refdata import merge_suggest

                extra = merge_suggest.gleif_merged(settings, args.version)
                if extra:
                    print(f"std refdata load: {extra}")
        elif args.command == "fetch":
            print(fetch.fetch(args.source, settings.std_data_dir, args.version))
        elif args.command == "register-manual":
            print(
                fetch.register_manual(
                    args.source, args.version, args.path, settings.std_data_dir, move=args.move
                )
            )
        else:
            rows, failures = fetch.check(settings.std_data_dir, args.source)
            print("source\tcurrent_local\tlatest_remote\tchanged")
            for row in rows:
                changed = "unknown" if row.changed is None else str(row.changed).lower()
                print(f"{row.source}\t{row.current_local}\t{row.latest_remote}\t{changed}")
            for failure in failures:
                print(f"error: {failure}", file=sys.stderr)
            return 1 if failures else 0
    except (fetch.RefdataError, stage.LoadError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            f"error: std refdata {args.command} failed. Fix: start docker/refdb, run `std db "
            "migrate`, and check STD_REF_URL, STD_WORK_URL and STD_ADMIN_URL in .env. Detail: "
            f"{redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    return 0


def prune_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std refdata prune --source S --actor-type human` (P3-S04): owner-only, exit 3 without a
    terminal."""
    from standard import vocab
    from standard.refdata import prune, stage

    if args.source is None:
        print("error: std refdata prune needs --source", file=sys.stderr)
        return 2
    try:
        print(f"std refdata prune: {prune.prune(settings, args.source, args.actor_type)}")
    except vocab.OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return vocab.EXIT_OWNER_ONLY
    except (stage.LoadError, vocab.VocabError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            "error: std refdata prune failed. Fix: start docker/refdb and check STD_REF_URL in "
            f".env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    return 0


def suggest_command(settings: Settings) -> int:
    """`std refdata suggest`: merge and relation suggestions for review (P0-S14)."""
    from standard.refdata import merge_suggest

    try:
        print(f"std refdata suggest:\n{merge_suggest.run(settings)}")
    except psycopg.Error as exc:
        print(
            "error: std refdata suggest failed. Fix: start docker/refdb, run `std db migrate`, "
            "seed the entities with `std refdata seed`, and check STD_REF_URL and STD_WORK_URL in "
            f".env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    return 0


def seed_command(settings: Settings, entity_type: str | None, backfill_translit: bool) -> int:
    """`std refdata seed [--type T | --backfill-translit]`: build the canonical entities of the
    active releases, or only fill the translit keys of names seeded before stdref/0009."""
    from standard.refdata import seed, stage

    if backfill_translit and entity_type is not None:
        print(
            "error: --backfill-translit fills every name and takes no --type. "
            "Fix: run it without --type",
            file=sys.stderr,
        )
        return 2
    if entity_type is not None and entity_type not in seed.ENTITY_TYPES:
        print(
            f"error: --type {entity_type!r} is not a seeded entity type. Fix: use one of "
            f"{', '.join(seed.ENTITY_TYPES)}",
            file=sys.stderr,
        )
        return 2
    try:
        if backfill_translit:
            print(f"std refdata seed:\n{seed.backfill_translit(settings)}")
        else:
            print(f"std refdata seed:\n{seed.run(settings, entity_type)}")
    except stage.LoadError as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            "error: std refdata seed failed. Fix: start docker/refdb, run `std db migrate`, and "
            "check STD_REF_URL, STD_WORK_URL and STD_ADMIN_URL in .env. Detail: "
            f"{redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    return 0


def profile_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std profile run --db NAME [--schema S]`: profile an input database, read-only."""
    from standard.profile import profile  # lazy: it loads lingua's models on first use

    if args.db is None:
        print(
            "error: std profile run needs --db NAME (a SRC_<NAME>_* block of .env)", file=sys.stderr
        )
        return 2
    try:
        print(profile.run(settings, args.db, args.schema))
    except profile.ProfileError as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except Exception as exc:  # ponytail: any failure here must stay one redacted line
        print(
            "error: std profile run failed. Fix: run `std db migrate`, check that the input "
            f"database is reachable and its SRC_* block in .env. Detail: {type(exc).__name__}: "
            f"{redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    return 0


def bindings_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std bindings suggest|list|confirm|reject|set-context` (P1-S03). The last three are
    owner-only: exit 3 without a terminal."""
    from standard import vocab  # lazy: it loads httpx through the registry
    from standard.bindings import batch, confirm, detect, wizard

    needs = {
        "suggest": ("db",),
        "confirm": ("binding", "type", "format"),
        "reject": ("binding", "reason"),
        "set-context": ("binding", "context_sql"),
        "confirm-batch": ("file",),
    }
    missing = [
        f"--{n.replace('_', '-')}" for n in needs.get(args.command, ()) if getattr(args, n) is None
    ]
    if missing:
        print(f"error: std bindings {args.command} needs {' '.join(missing)}", file=sys.stderr)
        return 2
    if args.command == "review" and not (args.db or args.all):
        print("error: std bindings review needs --db NAME or --all", file=sys.stderr)
        return 2
    try:
        if args.command == "suggest":
            line = detect.run(settings, args.db)
        elif args.command == "list":
            line = confirm.list_bindings(settings, args.status)
        elif args.command == "confirm":
            line = confirm.confirm(
                settings, args.binding, args.type, args.format, args.actor, args.actor_type
            )
        elif args.command == "confirm-batch":
            line = batch.confirm_batch(settings, args.file, args.actor, args.actor_type)
        elif args.command == "review":
            line = wizard.review(settings, args.db, args.status, args.actor, args.actor_type)
        elif args.command == "reject":
            line = confirm.reject(settings, args.binding, args.reason, args.actor, args.actor_type)
        else:
            line = confirm.set_context(
                settings, args.binding, args.context_sql, args.actor, args.actor_type
            )
    except vocab.OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return vocab.EXIT_OWNER_ONLY
    except (confirm.BindingError, detect.DetectError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            f"error: std bindings {args.command} failed. Fix: start docker/refdb, run `std db "
            "migrate`, and check STD_REF_URL, STD_WORK_URL and the SRC_* block in .env. Detail: "
            f"{redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(line if args.command in ("list", "suggest") else f"std bindings {args.command}: {line}")
    return 0


def actions_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std writemode detect|confirm`, `std actions suggest|confirm` (P1-S04) and `std writeback
    plan|apply|undo` (P1-S08, S09, S10). `confirm` is owner-only: exit 3 without a terminal."""
    from clickhouse_connect.driver.exceptions import ClickHouseError

    from standard import vocab  # lazy: it loads httpx through the registry
    from standard.bindings import actions, confirm
    from standard.db.ident import IdentifierError
    from standard.writeback import ddl, pg, propagate, undo

    name = f"{args.group} {args.command}"
    needs = {
        "writemode detect": ("db",),
        "writemode confirm": ("db", "mode"),
        "actions suggest": ("binding",),
        "actions confirm": ("binding",),
        "writeback plan": ("binding",),
        "writeback apply": () if getattr(args, "pending", False) else ("binding",),
        "writeback undo": ("binding", "batch"),
    }[name]
    missing = [f"--{n}" for n in needs if getattr(args, n) is None]
    if name == "actions confirm" and not args.add_id_columns:
        missing.append("--add-id-columns")
    if missing:
        print(f"error: std {name} needs {' '.join(missing)}", file=sys.stderr)
        return 2
    chunk_rows = getattr(args, "chunk_rows", None)
    if chunk_rows is not None and chunk_rows < 1:
        print("error: std writeback apply needs --chunk-rows of 1 or more", file=sys.stderr)
        return 2
    try:
        if name == "writemode detect":
            line = actions.detect_write_mode(settings, args.db)
        elif name == "writemode confirm":
            line = actions.confirm_write_mode(
                settings, args.db, args.mode, args.actor, args.actor_type
            )
        elif name == "actions suggest":
            line = actions.suggest(settings, args.binding)
        elif name == "actions confirm":
            line = actions.confirm_action(
                settings, args.binding, args.in_place, args.actor, args.actor_type
            )
        elif name == "writeback plan":
            print(ddl.plan(settings, args.binding))
            return 0
        elif name == "writeback apply" and args.pending:
            line, failed = propagate.run_pending(settings)  # the exit code is 1 while one fails
            print(f"std {name}: {line}")
            return 1 if failed else 0
        elif name == "writeback undo":
            line = undo.undo(settings, args.binding, args.batch, args.actor, args.actor_type)
        else:  # writeback apply: the guard of D19 is the first check in `ddl.load`
            line = ddl.apply(settings, args.binding, chunk_rows or ddl.CHUNK_ROWS)
    except vocab.OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return vocab.EXIT_OWNER_ONLY
    except pg.WaitingVacuum as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return EXIT_WAITING_VACUUM
    except (
        confirm.BindingError,
        actions.WriteModeError,
        ddl.PlanError,
        pg.WritebackError,
        IdentifierError,
        ClickHouseError,
    ) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            f"error: std {name} failed. Fix: start docker/refdb, run `std db migrate`, and check "
            f"STD_WORK_URL and the SRC_* block in .env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(f"std {name}: {line}")
    return 0


def audit_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std audit draw|pull|report|resume` (P1-S14). `resume` is owner-only: exit 3 without a
    terminal."""
    from standard import vocab  # lazy: it loads httpx through the registry
    from standard.audit import AuditError, pause, sample
    from standard.bindings import confirm

    if args.command != "pull" and args.type is None:
        print(f"error: std audit {args.command} needs --type", file=sys.stderr)
        return 2
    try:
        if args.command == "draw":
            line = sample.draw(settings, args.type)
        elif args.command == "pull":
            line = sample.pull(settings)
        elif args.command == "report":
            line = sample.report(settings, args.type)
        else:
            line = pause.resume(settings, args.type, args.actor, args.actor_type)
    except vocab.OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return vocab.EXIT_OWNER_ONLY
    except (AuditError, confirm.BindingError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except Exception as exc:  # ponytail: a database or Argilla failure must stay one redacted line
        print(
            f"error: std audit {args.command} failed. Fix: run `std db migrate`, start Argilla and "
            "check STD_WORK_URL, STD_REF_URL and STD_ARGILLA_* in .env. Detail: "
            f"{type(exc).__name__}: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(line)
    return 0


def review_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std review push|pull --type T` (P2-S07): the review queue in Argilla."""
    from standard.audit import AuditError
    from standard.review import queue

    if args.type is None:
        print(f"error: std review {args.command} needs --type", file=sys.stderr)
        return 2
    try:
        line = (queue.push if args.command == "push" else queue.pull)(settings, args.type)
    except (queue.QueueError, AuditError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except Exception as exc:  # ponytail: a database or Argilla failure must stay one redacted line
        print(
            f"error: std review {args.command} failed. Fix: run `std db migrate`, start Argilla, "
            "check STD_WORK_URL, STD_REF_URL and STD_ARGILLA_* in .env. Detail: "
            f"{type(exc).__name__}: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(line)
    return 0


def entity_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std entity merge --from A --into B --reason R` (P3-S05), `std entity merge --accepted`
    (the accepted `std_merge_suggest` items, decision 13) and `std entity split --entity A
    --into-new N --reason R` (P3-S06): owner-only, exit 3 without a terminal. `std entity at
    --binding B --value V [--context JSON] --date D` (P3-S07) prints JSON."""
    from standard import vocab
    from standard.entities import merge, pit, split
    from standard.refdata import stage

    if args.command == "at":
        if missing := [f"--{n}" for n in ("binding", "value", "date") if getattr(args, n) is None]:
            print(f"error: std entity at needs {' '.join(missing)}", file=sys.stderr)
            return 2
        try:
            answer = pit.at(settings, args.binding, args.value, args.context, args.date)
        except pit.PitError as exc:
            print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
            return 1
        except psycopg.Error as exc:
            print(
                "error: std entity at failed. Fix: start docker/refdb, run `std db migrate`, and "
                f"check STD_REF_URL and STD_WORK_URL in .env. Detail: {redact(str(exc), settings)}",
                file=sys.stderr,
            )
            return 1
        print(pit.to_json(answer))
        return 0
    if args.command == "split":
        names = {
            "entity": "--entity",
            "into_new": "--into-new",
            "reason": "--reason",
            "actor": "--actor",
        }
        failure: type[Exception] = split.SplitError
    elif getattr(args, "accepted", False):  # `std entity merge --accepted` (decision 13)
        names = {"actor": "--actor"}
        failure = merge.MergeError
    else:
        names = {"from_": "--from", "into": "--into", "reason": "--reason", "actor": "--actor"}
        failure = merge.MergeError
    if missing := [flag for dest, flag in names.items() if not getattr(args, dest)]:
        print(f"error: std entity {args.command} needs {', '.join(missing)}", file=sys.stderr)
        return 2
    try:
        if args.command == "split":
            line = split.split(
                settings, args.entity, args.into_new, args.reason, args.actor, args.actor_type
            )
        elif args.accepted:
            line = merge.merge_accepted(settings, args.actor, args.actor_type)
        else:
            line = merge.merge(
                settings, args.from_, args.into, args.reason, args.actor, args.actor_type
            )
    except vocab.OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return vocab.EXIT_OWNER_ONLY
    except (failure, stage.LoadError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            f"error: std entity {args.command} failed. Fix: start docker/refdb, run "
            f"`std db migrate`, and check STD_REF_URL and STD_WORK_URL in .env. "
            f"Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(f"std entity {args.command}: {line}")
    return 0


def release_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std release daily [--dry-run] [--now ISO]` (P3-S01): the owner's cron job.
    `std release diff --source S --version V [--delta]` (P3-S02).
    `std release impact --source S --version V` (P3-S03).
    `std release apply --source S --version V` (P3-S04)."""
    from standard.refdata import fetch, stage
    from standard.refdata.loaders import LoaderError
    from standard.release import apply, daily, diff, impact

    if args.command in ("diff", "impact", "apply"):
        missing = [f"--{n}" for n in ("source", "version") if getattr(args, n) is None]
        if missing:
            print(f"error: std release {args.command} needs {' '.join(missing)}", file=sys.stderr)
            return 2
        try:
            if args.command == "diff":
                line = diff.diff_release(
                    settings, settings.std_data_dir, args.source, args.version, args.delta
                )
            elif args.command == "apply":
                line = apply.apply_release(settings, args.source, args.version)
            else:
                line = impact.impact_release(settings, args.source, args.version)
        except (stage.LoadError, LoaderError, fetch.RefdataError) as exc:
            print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
            return 1
        except psycopg.Error as exc:
            print(
                f"error: std release {args.command} failed. Fix: start docker/refdb and run "
                f"`std db migrate`. Detail: {redact(str(exc), settings)}",
                file=sys.stderr,
            )
            return 1
        except (
            Exception
        ) as exc:  # ponytail: an Argilla failure of apply must stay one redacted line
            if args.command != "apply":
                raise
            print(
                "error: std release apply failed. Fix: start Argilla and check STD_ARGILLA_* in "
                f".env, then run the same command again. Detail: {type(exc).__name__}: "
                f"{redact(str(exc), settings)}",
                file=sys.stderr,
            )
            return 1
        print(f"std release {args.command}: {line}")
        return 0
    try:
        lines, code = daily.run(
            settings, settings.std_data_dir, args.now or datetime.now(UTC), args.dry_run
        )
    except (fetch.RefdataError, psycopg.Error) as exc:
        print(
            "error: std release daily failed. Fix: start docker/refdb, run `std db migrate`, and "
            f"check STD_WORK_URL and STD_DATA_DIR in .env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(redact("\n".join(lines), settings))
    return code


def run_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std run --binding ID | --db NAME [--phase P]` (P1-S06, P2-S06, P2-S08): tier 0 on a
    confirmed binding (D8: nothing runs on an unconfirmed one), or one phase of the pipeline. `--db`
    runs every confirmed binding of the database and needs a phase."""
    from standard.bindings import confirm
    from standard.match import phases, pipeline, tier3
    from standard.models import ModelError

    if args.phase in ("rerank", "tier2"):
        print(
            f"error: the phase {args.phase} is not built in this version. Fix: use --phase "
            f"{'|'.join(phases.PHASES)}",
            file=sys.stderr,
        )
        return EXIT_NOT_IMPLEMENTED
    try:
        tiers = pipeline.parse_tiers(args.tiers)
        ids = [args.binding] if args.db is None else phases.confirmed_bindings(settings, args.db)
        for binding_id in ids:
            confirm.require_confirmed(settings, binding_id)
            if args.phase is None:
                line = pipeline.run(settings, binding_id, tiers)
            else:
                line = phases.run(settings, binding_id, args.phase)
            print(f"std run: {line}")
    except phases.EndpointDown as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return EXIT_ENDPOINT_DOWN
    except (confirm.BindingError, pipeline.RunError, tier3.TierError, ModelError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except Exception as exc:  # ponytail: any failure here must stay one redacted line
        print(
            "error: std run failed. Fix: run `std db migrate`, check that the input database is "
            f"reachable and its SRC_* block in .env. Detail: {type(exc).__name__}: "
            f"{redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    return 0


def vocab_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std vocab approve` (owner-only, exit 3 without a terminal) and `std vocab load` (P0-S12)."""
    from standard import vocab  # lazy: it loads httpx through the registry
    from standard.refdata import stage

    if args.file is None:
        print(f"error: std vocab {args.command} needs --file", file=sys.stderr)
        return 2
    try:
        if args.command == "approve":
            line = vocab.approve(settings, args.file, args.actor, args.actor_type)
        else:
            line = vocab.load(settings, args.file)
    except vocab.OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return vocab.EXIT_OWNER_ONLY
    except (vocab.VocabError, stage.LoadError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            f"error: std vocab {args.command} failed. Fix: start docker/refdb, run `std db "
            "migrate`, and check STD_REF_URL, STD_WORK_URL and STD_ADMIN_URL in .env. Detail: "
            f"{redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(f"std vocab {args.command}: {line}")
    return 0


def model_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std model register` (owner-only, exit 3 without a terminal; P2-S01) and `std model send`
    (a batch to a model endpoint; failures are retried, then queued; P2-S02)."""
    from standard import models, vocab
    from standard.bindings.confirm import BindingError
    from standard.models import gpuqueue

    if args.command == "send":
        if args.role is None or args.binding is None:
            print("error: std model send needs --role and --binding", file=sys.stderr)
            return 2
        try:
            line = gpuqueue.send(settings, args.role, args.binding)
        except (models.ModelError, BindingError) as exc:
            print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
            return 1
        except psycopg.Error as exc:
            print(
                "error: std model send failed. Fix: run `std db migrate` and check STD_WORK_URL "
                f"in .env. Detail: {redact(str(exc), settings)}",
                file=sys.stderr,
            )
            return 1
        print(f"std model send: {line}")
        return 0

    needed = ("key", "role", "family", "served_name", "licence")
    if missing := [f"--{n.replace('_', '-')}" for n in needed if getattr(args, n) is None]:
        print(f"error: std model register needs {', '.join(missing)}", file=sys.stderr)
        return 2
    try:
        line = models.register(
            settings, args.key, args.role, args.family, args.served_name, args.dims,
            args.licence, args.actor, args.actor_type,
        )  # fmt: skip
    except vocab.OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return vocab.EXIT_OWNER_ONLY
    except models.ModelError as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            "error: std model register failed. Fix: run `std db migrate` and check STD_WORK_URL "
            f"in .env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(f"std model register: {line}")
    return 0


def policy_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std policy approve` (owner-only, exit 3 without a terminal; P2-S10)."""
    from standard import vocab
    from standard.bindings.confirm import BindingError
    from standard.match import policy

    if missing := [f"--{n}" for n in ("report", "type") if getattr(args, n) is None]:
        print(f"error: std policy approve needs {', '.join(missing)}", file=sys.stderr)
        return 2
    try:
        line = policy.approve(
            settings, args.report, args.type, args.error_target, args.actor, args.actor_type
        )
    except vocab.OwnerOnlyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return vocab.EXIT_OWNER_ONLY
    except (policy.PolicyError, BindingError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            "error: std policy approve failed. Fix: run `std db migrate` and check STD_WORK_URL "
            f"in .env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    print(f"std policy approve: {line}")
    return 0


def bench_command(settings: Settings, args: argparse.Namespace) -> int:
    """`std bench run --config FILE [--final]` (P2-S09): the benchmark on the ground truth."""
    from standard.bench import harness
    from standard.match import phases
    from standard.models import ModelError

    if args.config is None:
        print("error: std bench run needs --config FILE", file=sys.stderr)
        return 2
    try:
        print(f"std bench run: {harness.run(settings, args.config, args.final)}")
    except phases.EndpointDown as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return EXIT_ENDPOINT_DOWN
    except (harness.BenchError, ModelError) as exc:
        print(f"error: {redact(str(exc), settings)}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            "error: std bench run failed. Fix: run `std db migrate` and check STD_REF_URL and "
            f"STD_WORK_URL in .env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    return 0


def ops_command(settings: Settings, command: str) -> int:
    """`std ops <command>` (P3-S08, P3-S09). `orphan-check` prints each non-empty check; exit 1 if
    any orphan or any repaired crash window was found (cron mails it), 0 for a clean state.
    `backup` exits 6 while a run is active; `restore-test` exits 1 when a check failed."""
    from standard.ops import backup, orphans

    try:
        if command == "backup":
            return backup.backup(settings)
        if command == "restore-test":
            return backup.restore_test(settings)
        report, event_id = orphans.check(settings)
    except backup.OpsError as exc:
        print(f"error: std ops {command} failed. {exc}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(
            f"error: std ops {command} failed. Fix: start docker/refdb, run `std db migrate`, "
            f"and check STD_REF_URL and STD_WORK_URL in .env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    found = {name: item for name, item in report.items() if item["count"]}
    for name, item in found.items():
        print(f"{name}: {item['count']} (ids: {' '.join(map(str, item['ids']))})")
    print(f"std ops orphan-check: {'orphans found' if found else 'clean'} (event {event_id})")
    return 1 if found else 0


def status_command(settings: Settings, report: bool = False) -> int:
    """`std refdata status [--report]`: the releases of every source with their status, and with
    --report the size report of P0-S17."""
    from standard.refdata import report as size_report
    from standard.refdata import stage

    try:
        print("\n".join(stage.status_lines(settings)))
        if report:
            print(f"report written to {size_report.write(settings)}")
    except psycopg.Error as exc:
        print(
            "error: std refdata status failed. Fix: start docker/refdb, run `std db migrate`, and "
            f"check STD_REF_URL in .env. Detail: {redact(str(exc), settings)}",
            file=sys.stderr,
        )
        return 1
    return 0


# The commands that write (plan P3-S09, "Global lock"): they hold the shared lock `std.global`, so
# `std ops backup` dumps while none runs. Read-only ones (`entity at|show`, `release daily
# --dry-run`) do not. ponytail: `review push`, `bindings`, `vocab` write too; the plan omits them.
LOCKED_GROUPS = ("run", "writeback", "release")
LOCKED_COMMANDS = (
    ("events", "apply"),
    ("refdata", "load"),
    ("refdata", "seed"),
    ("review", "pull"),
    ("entity", "merge"),
    ("entity", "split"),
)


def writes(args: argparse.Namespace) -> bool:
    if (args.group, getattr(args, "command", None)) == ("release", "daily"):
        return not args.dry_run
    return (
        args.group in LOCKED_GROUPS
        or (args.group, getattr(args, "command", None)) in LOCKED_COMMANDS
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    # ponytail: leaves of unbuilt steps accept any arguments until their step defines them.
    args, rest = parser.parse_known_args(argv)
    command = getattr(args, "command", None)
    built = args.group in (
        "db",
        "events",
        "refdata",
        "profile",
        "vocab",
        "bindings",
        "model",
        "policy",
    ) and not (args.group == "refdata" and command not in REFDATA_BUILT)
    if args.group == "run":
        built = args.binding is not None or (args.db is not None and args.phase is not None)
    if args.group in ("writemode", "actions", "writeback", "audit", "review"):
        built = True
    if args.group in STARTUP_GROUPS or args.group == "console":
        built = True
    if (args.group, command) in (
        ("release", "daily"),
        ("release", "diff"),
        ("release", "impact"),
        ("release", "apply"),
        ("entity", "at"),
        ("entity", "merge"),
        ("entity", "split"),
        ("ops", "orphan-check"),
        ("ops", "backup"),
        ("ops", "restore-test"),
    ):
        built = True
    if (args.group, command) == ("bench", "run"):
        built = True
    if not built:
        print(f"std {args.group} {command or ''}".rstrip() + ": not implemented in this version")
        return EXIT_NOT_IMPLEMENTED
    if rest and args.group != "run":
        parser.error(f"unrecognized arguments: {' '.join(rest)}")
    if args.group in STARTUP_GROUPS:
        return startup_command(args)
    if args.group == "console":
        return console_command(args)  # runs before Settings too (P3-S13)
    try:
        settings = Settings()
    except (ConfigError, ValidationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if writes(args):
        from standard.ops import backup  # lazy: only the writing commands take the global lock

        with backup.writer_lock(settings):
            return dispatch(settings, args, command)
    return dispatch(settings, args, command)


def dispatch(settings: Settings, args: argparse.Namespace, command: str | None) -> int:
    if args.group == "refdata":
        return refdata_command(settings, args)
    if args.group == "profile":
        return profile_command(settings, args)
    if args.group == "vocab":
        return vocab_command(settings, args)
    if args.group == "bindings":
        return bindings_command(settings, args)
    if args.group == "model":
        return model_command(settings, args)
    if args.group == "policy":
        return policy_command(settings, args)
    if args.group == "run":
        return run_command(settings, args)
    if args.group == "bench":
        return bench_command(settings, args)
    if args.group in ("writemode", "actions", "writeback"):
        return actions_command(settings, args)
    if args.group == "audit":
        return audit_command(settings, args)
    if args.group == "review":
        return review_command(settings, args)
    if args.group == "release":
        return release_command(settings, args)
    if args.group == "entity":
        return entity_command(settings, args)
    if args.group == "ops":
        return ops_command(settings, str(command))
    return events_command(settings) if args.group == "events" else db_command(settings, args)


if __name__ == "__main__":
    sys.exit(main())
