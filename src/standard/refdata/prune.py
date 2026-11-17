"""`std refdata prune --source S --actor-type human` (40-phase-3.md P3-S04, step 4; 02 §4, B3):
delete the release folders of a source that are older than the previous release, after a typed
confirmation.

Kept: the `active` release, the previous one (the newest `superseded` release) and every release
that is not `superseded` (a `validated` one still waits for apply). Deleted: the folders of the
other `superseded` releases. The folders and their sizes are listed first. The command is
owner-only: no terminal means exit 3 (`vocab.require_owner`).
ponytail: no decision event is written (`work.action_type` has no prune action); the list printed
before the confirmation is the record.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import psycopg

from standard import vocab
from standard.config import Settings
from standard.refdata import fetch, stage

RELEASES_SQL = (
    "SELECT r.version, r.status::text FROM ref.authority_release r WHERE r.authority_id = %s "
    "ORDER BY r.release_id"
)


def size_of(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def human(n: int) -> str:
    value = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")


def prune(settings: Settings, source: str, actor_type: str | None) -> str:
    vocab.require_owner(actor_type)
    try:
        src = fetch.get_source(source)
    except fetch.RefdataError as exc:
        raise stage.LoadError(str(exc)) from exc
    if settings.std_data_dir is None:
        raise stage.LoadError(
            "STD_DATA_DIR is not set. Fix: set STD_DATA_DIR in .env to the folder that holds "
            "releases/"
        )
    with psycopg.connect(settings.std_ref_url.get_secret_value()) as ref:
        authority = ref.execute(stage.AUTHORITY_SQL, [src.authority_code]).fetchone()
        releases = ref.execute(RELEASES_SQL, [authority[0] if authority else None]).fetchall()
    superseded = [v for v, s in releases if s == "superseded"]
    old = set(superseded[:-1])  # the newest superseded release is the previous one
    folders = [(v, s, fetch.release_dir(settings.std_data_dir, src, v)) for v, s in releases]
    folders = [(v, s, f) for v, s, f in folders if f.is_dir()]
    for version, status, folder in folders:
        verdict = "delete" if version in old else "keep"
        print(f"{version}  {human(size_of(folder))}  {status}  {verdict}")
    doomed = [(v, f) for v, _, f in folders if v in old]
    if not doomed:
        return f"{source}: nothing to prune"
    expected = f"prune {source} {len(doomed)}"
    print(f"To delete {len(doomed)} folder(s), type exactly: {expected}", flush=True)
    try:
        answer = input("> ")
    except EOFError:
        answer = ""
    if answer != expected:
        raise stage.LoadError(
            f"not pruned: the confirmation was not {expected!r}. Fix: run it again"
        )
    for _, folder in doomed:
        shutil.rmtree(folder)
    return f"{source}: deleted {len(doomed)} folder(s)"
