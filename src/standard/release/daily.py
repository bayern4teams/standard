"""`std release daily` (40-phase-3.md P3-S01; D23, #52, #53): check every due source, alert on a
manual download, load an automatic one, and keep going when one source fails.

The check reuses the probe of `std refdata check` (`refdata/fetch.py::probe_source`) and the fetch
and load of `std refdata fetch|load`; this module adds the due rule and the history in
`work.release_check`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg

from standard import events
from standard.config import Settings
from standard.refdata import fetch, stage
from standard.refdata.sources import CADENCE_DAYS, SOURCES, Source

ACTOR = events.Actor("std release daily", "system")
MANUAL_LINE = "MANUAL DOWNLOAD NEEDED: {} {} — see 90-owner-actions.md §2"  # plan step 3


def as_utc(moment: datetime) -> datetime:
    """A time without a zone is UTC (02 §6.5)."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def due_sources(work: psycopg.Connection[Any], now: datetime) -> list[Source]:
    """The sources with `now - last_check >= cadence`; a source never checked is due."""
    last = dict(
        work.execute("SELECT source, max(checked_at) FROM work.release_check GROUP BY source")
    )
    return [
        s
        for s in SOURCES.values()
        if s.code not in last or now - last[s.code] >= timedelta(days=CADENCE_DAYS[s.cadence])
    ]


def release_loaded(settings: Settings, source: Source, version: str) -> bool:
    """Whether `ref.authority_release` holds `version` of the source as validated, active or
    superseded. A validated release waits for apply (P3-S04): it is staged once, never again.
    ponytail: a source with no loader counts as loaded, there is nothing to retry; a rejected
    release is retried (and reported) at every run until the owner fixes it."""
    if source.code not in stage.LOADER_MODULES:
        return True
    with psycopg.connect(settings.std_ref_url.get_secret_value()) as ref:
        return (
            ref.execute(
                "SELECT 1 FROM ref.authority_release r JOIN ref.authority a "
                "ON a.authority_id = r.authority_id WHERE a.code = %s AND r.version = %s "
                "AND r.status IN ('validated', 'active', 'superseded')",
                (source.authority_code, version),
            ).fetchone()
            is not None
        )


def check_source(
    settings: Settings,
    data_dir: Path,
    work: psycopg.Connection[Any],
    http: httpx.Client,
    source: Source,
) -> str | None:
    """Check one source and record the row. Returns the stdout alert of a manual source whose
    version changed. Raises when the check, fetch or load fails; then no row is recorded, so the
    source is due again at the next run."""
    local = fetch.latest_local(data_dir, source)
    current = local[0] if local else "-"
    if source.manual:
        remote = fetch.page_version(http, source)
        changed = remote != current
    else:
        probe = fetch.probe_source(http, source, data_dir)
        # ponytail: a remote with no version (changed unknown) counts as not changed, so nothing
        # is loaded on a guess (P3); the owner can still run `std refdata fetch`.
        remote, changed = probe.latest_remote, bool(probe.changed)
        # A release that was fetched but never loaded (the load failed) is not "unchanged": the
        # manifest equals the remote, so the probe alone would never retry it.
        pending = bool(local and not release_loaded(settings, source, current))
        changed = changed or pending
    event_id, alert = None, None
    if changed and source.manual:
        event_id = events.record(
            work,
            ACTOR,
            "release.manual_needed",
            "source",
            source.code,
            payload={"source": source.code, "version": remote},
        )
        alert = MANUAL_LINE.format(source.code, remote)
    elif changed:
        # ponytail: P3-S02 to P3-S04 add diff, impact, apply and `std review push` after the load.
        # The remote did not change but the release on disk is not loaded yet: load it, never
        # download it again (resolve would name a new date version each day).
        if pending and not probe.changed:
            version = current
        else:
            version, _ = fetch.fetch_release(source.code, data_dir, None, http)
        stage.load(settings, data_dir, source.code, version)
    work.execute(
        "INSERT INTO work.release_check (source, remote_version, changed, event_id) "
        "VALUES (%s, %s, %s, %s)",
        (source.code, remote, changed, event_id),
    )
    work.commit()
    return alert


def run(
    settings: Settings, data_dir: Path | None, now: datetime, dry_run: bool
) -> tuple[list[str], int]:
    """The lines for stdout and the exit code (non-zero when a source failed)."""
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        due = due_sources(work, as_utc(now))
        if dry_run:
            return [f"DUE: {s.code}" for s in due], 0
        if data_dir is None:
            raise fetch.RefdataError(
                "STD_DATA_DIR is not set. Fix: set STD_DATA_DIR in .env to the folder that holds "
                "releases/"
            )
        lines: list[str] = []
        failed: list[str] = []
        with fetch.new_client() as http:
            for source in due:
                try:
                    alert = check_source(settings, data_dir, work, http, source)
                except Exception as exc:  # one source never stops the others (plan step 5)
                    work.rollback()
                    failed.append(f"FAILED: {source.code}: {type(exc).__name__}: {exc}")
                else:
                    lines += [alert] if alert else []
    summary = f"checked {len(due) - len(failed)} of {len(due)} due source(s)"
    if failed:
        summary += f"; {len(failed)} failed. Fix: read the lines below, then run the job again"
    return [*lines, summary, *failed], 1 if failed else 0
