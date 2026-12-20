"""`std vocab approve` and `std vocab load` (10-phase-0.md P0-S12, gate G-VOCAB; 02 §4).

The owner approves a vocabulary file by its SHA-256: `approve` records the event `vocab.approve`
(actor type human) after a typed confirmation, and nothing else. `load` refuses a file without such
an event, copies it into the release folder `releases/std_vocab/<sha256>/` and stages it like any
release (`refdata/stage.py`, loader `refdata/loaders/vocab.py`), so a failed load leaves no concept.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Any

import psycopg

from standard import events
from standard.config import Settings
from standard.refdata import fetch, stage
from standard.refdata.loaders import LoaderError
from standard.refdata.loaders.vocab import AUTHORITY, FILE
from standard.refdata.sources import Source

EXIT_OWNER_ONLY = 3
APPROVED_SQL = (
    "SELECT 1 FROM work.decision_event WHERE action = 'vocab.approve' AND actor_type = 'human' "
    "AND subject_kind = 'vocab_file' AND subject_id = %s LIMIT 1"
)
# Not in `SOURCES`: the list is not downloaded. The texts are those of `ref.authority`.
SOURCE = Source(
    code=AUTHORITY,
    authority_code=AUTHORITY,
    files=(),
    manual=None,
    cadence="monthly",
    version_probe="last_modified",
    license="owner-approved list, no external licence",
    attribution="not applicable: the owner's own list",
)


class VocabError(Exception):
    """A command that cannot go on. The message says how to fix it (J11)."""


class OwnerOnlyError(VocabError):
    """An owner-only command run without a terminal or without `--actor-type human` (02 §4)."""


def read(file: Path) -> tuple[bytes, str]:
    try:
        data = file.read_bytes()
    except OSError as exc:
        raise VocabError(
            f"cannot read {file} ({exc.strerror}). Fix: pass the vocabulary YAML file with --file"
        ) from exc
    return data, hashlib.sha256(data).hexdigest()


def require_owner(actor_type: str | None) -> None:
    """The gate of every owner-only command (02 §4): `--actor-type human` and a terminal."""
    if actor_type != "human" or not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise OwnerOnlyError(
            "owner-only command: run it yourself in a terminal with --actor-type human"
        )


def challenge_approve(sha: str) -> str:
    """The ONE phrase of a vocab approval — the typed prompt and the web endpoint share it."""
    return f"approve vocab {sha}"


def approve(
    settings: Settings,
    file: Path,
    actor: str | None,
    actor_type: str | None,
    web: str | None = None,
) -> str:
    """Record `vocab.approve` for the file's SHA-256 after the owner types `approve vocab <sha>`.
    It checks nothing else: `load` validates the items (#264). `web` (P3-S13): the console echo,
    checked against the phrase THIS server recomputes; the token gate stands in for the TTY."""
    if web is None:
        require_owner(actor_type)
    if not actor:
        raise VocabError("std vocab approve needs --actor NAME. Fix: pass your name")
    _, sha = read(file)
    expected = challenge_approve(sha)
    if web is None:
        print(f"To approve {file.name}, type exactly: {expected}", flush=True)
        try:
            answer = input("> ")
        except EOFError:
            answer = ""
        if answer != expected:
            raise VocabError(
                f"not approved: the confirmation was not {expected!r}. Fix: run it again"
            )
    elif web != expected:
        raise VocabError(f"not approved: the confirmation was not {expected!r}. Fix: run it again")
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        events.record(
            work,
            events.Actor(actor, "human"),
            "vocab.approve",
            "vocab_file",
            sha,
            evidence={"file": file.name},
            payload={"sha256": sha, **({"via": "web"} if web is not None else {})},
        )
    return f"{file.name} approved (sha256 {sha})"


def approved(settings: Settings, sha: str) -> bool:
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        return work.execute(APPROVED_SQL, [sha]).fetchone() is not None


def missing_targets(settings: Settings, folder: Path) -> list[str]:
    """The `maps_to` targets (`authority:external_id`) that are no concept of an active release
    (#222). A file that does not parse has none here: the load rejects the release and says why."""
    try:
        parsed = stage.parse_release(AUTHORITY, folder)
    except LoaderError:
        return []
    with psycopg.connect(settings.std_ref_url.get_secret_value()) as ref:
        active = stage.active_ids(ref)
    return list(
        dict.fromkeys(
            f"{x.to_authority}:{x.to_id}"
            for x in parsed.crosswalks
            if x.to_id not in active.get(x.to_authority, ())
        )
    )


def load(settings: Settings, file: Path) -> str:
    data, sha = read(file)
    if not approved(settings, sha):
        raise VocabError(
            f"owner approval missing for {file.name} (sha256 {sha}). Fix: the owner runs "
            f"`std vocab approve --file {file}` in a terminal; a file changed after its approval "
            "needs a new approval"
        )
    if settings.std_data_dir is None:
        raise VocabError(
            "STD_DATA_DIR is not set. Fix: set STD_DATA_DIR in .env to the folder that holds "
            "releases/"
        )
    folder = settings.std_data_dir / "releases" / AUTHORITY / sha
    if not (folder / "SHA256SUMS").is_file():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / FILE).write_bytes(data)
        entry: dict[str, Any] = {
            "name": FILE,
            "url": f"local:{file.name}",
            "bytes": len(data),
            "sha256": sha,
            "last_modified": None,
            "etag": None,
        }
        fetch.write_release(folder, SOURCE, sha, [entry])
    if missing := missing_targets(settings, folder):
        raise VocabError(
            f"maps_to targets that are no loaded concept: {stage.summary(missing)}. Fix: load "
            "that authority first with `std refdata load`, or correct the target"
        )
    return stage.load_folder(settings, AUTHORITY, sha, folder)


def approved_event(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """Handler of `vocab.approve`. The action is applied to stdref by 0001_core.sql, but the
    approval lives in stdwork and `load` reads it there: nothing to write in stdref (ponytail: a
    migration setting `applies_to_ref` to false would drop this handler)."""


def register() -> None:
    events.register_handler("vocab.approve", approved_event)
