"""The `std` command line (02-stack-and-layout.md §4).

One argparse program with sub-command groups. A command whose step is not built yet prints
"not implemented in this version" and exits 2. Steps remove their commands from `PLANNED` as they
implement them.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from urllib.parse import unquote

import psycopg
from pydantic import ValidationError

from standard import events
from standard.config import ConfigError, Settings
from standard.db import migrate as migrations

EXIT_NOT_IMPLEMENTED = 2

# Command groups of 02 §4. A group with no sub-commands is a command itself.
PLANNED: dict[str, tuple[str, ...]] = {
    "db": ("migrate", "status"),
    "events": ("apply",),
    "refdata": ("check", "fetch", "register-manual", "load", "seed", "status"),
    "profile": ("run",),
    "bindings": ("suggest", "list", "confirm", "reject", "set-context"),
    "writemode": ("detect", "confirm"),
    "actions": ("suggest", "confirm"),
    "run": (),
    "writeback": ("plan", "apply", "undo"),
    "review": ("push", "pull"),
    "audit": ("draw", "pull", "report", "resume"),
    "vocab": ("load",),
    "bench": ("run", "report"),
    "policy": ("approve",),
    "release": ("daily", "impact", "apply"),
    "entity": ("show", "at", "merge", "split"),
    "ops": ("orphan-check", "backup", "restore-test"),
}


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
    return parser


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
                    lines.append(f"{db}: {migrations.migrate(db, url, root)} applied")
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
    applied = skipped = 0
    try:
        with (
            psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
            psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        ):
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    # ponytail: leaves of unbuilt steps accept any arguments until their step defines them.
    args, rest = parser.parse_known_args(argv)
    command = getattr(args, "command", None)
    if args.group not in ("db", "events"):
        print(f"std {args.group} {command or ''}".rstrip() + ": not implemented in this version")
        return EXIT_NOT_IMPLEMENTED
    if rest:
        parser.error(f"unrecognized arguments: {' '.join(rest)}")
    try:
        settings = Settings()
    except (ConfigError, ValidationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return events_command(settings) if args.group == "events" else db_command(settings, args)


if __name__ == "__main__":
    sys.exit(main())
