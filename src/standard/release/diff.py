"""`std release diff --source S --version V [--delta]` (40-phase-3.md P3-S02; D23, #17): compare a
validated release with the active release of its source and write `ref.release_diff`.

A full release is the staging table that `std refdata load` left for a later release (P0-S07); a
delta release is the folder of changed records, registered here as `validated`. The diff writes
`ref.external_concept_version` rows only for added and changed concepts, and marks a removed concept
`removed`. It never changes an entity and never activates: P3-S04 applies.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from standard import events
from standard.config import Settings
from standard.db import migrate as migrations
from standard.refdata import fetch, stage
from standard.refdata.stage import ConceptRecord
from standard.release.delta import merged, read_delta

ACTOR = events.Actor("std release diff", "system")
LIST_FIELDS = ("names", "parents", "relations", "flags")
SCALAR_FIELDS = ("status", "replaced_by", "concept_type")

# The latest version of every live concept of the authority with release_id <= the active release
# ("what did concept X look like in release R", 40-phase-3.md P3-S02 Storage). `ids` limits it.
OLD_CTE = (
    "WITH old AS (SELECT DISTINCT ON (c.concept_id) c.external_id, v.content, v.content_hash "
    "FROM ref.external_concept c JOIN ref.external_concept_version v "
    "ON v.concept_id = c.concept_id AND v.release_id <= %(active)s AND v.release_id <> %(release)s "
    "WHERE c.authority_id = %(authority)s AND (c.status <> 'removed' OR EXISTS "
    "(SELECT 1 FROM ref.release_diff d WHERE d.release_id = %(release)s "
    "AND d.external_id = c.external_id AND d.change = 'removed')) "
    "AND (%(ids)s::text[] IS NULL OR c.external_id = ANY(%(ids)s)) "
    "ORDER BY c.concept_id, v.release_id DESC) "
)
FULL_SQL = (
    "{old}, new AS (SELECT external_id, record, content_hash FROM {stage} "
    "WHERE authority = %(code)s) "
    "SELECT coalesce(n.external_id, o.external_id), o.content, n.record, n.content_hash "
    "FROM old o FULL JOIN new n ON n.external_id = o.external_id "
    "WHERE o.content_hash IS DISTINCT FROM n.content_hash"
)
OLD_SQL = "{old} SELECT external_id, content FROM old"
ACTIVE_SQL = (
    "SELECT release_id FROM ref.authority_release WHERE authority_id = %s AND status = 'active'"
)
CLEAR_SQL = (
    "DELETE FROM ref.release_diff WHERE release_id = %(release)s",
    "DELETE FROM ref.external_concept_version WHERE release_id = %(release)s",
)
INSERT_DIFF_SQL = (
    "INSERT INTO ref.release_diff (release_id, external_id, change, detail) VALUES (%s, %s, %s, %s)"
)
INSERT_CONCEPT_SQL = (
    "INSERT INTO ref.external_concept (authority_id, external_id, concept_type, status) "
    "VALUES (%s, %s, %s, %s) ON CONFLICT (authority_id, external_id) "
    "DO UPDATE SET status = excluded.status"
)
INSERT_VERSION_SQL = (
    "INSERT INTO ref.external_concept_version (concept_id, release_id, content, content_hash) "
    "SELECT concept_id, %s, %s, %s FROM ref.external_concept WHERE authority_id = %s "
    "AND external_id = %s"
)
REMOVE_SQL = (
    "UPDATE ref.external_concept SET status = 'removed' "
    "WHERE authority_id = %s AND external_id = %s"
)
COUNTS_SQL = "UPDATE ref.authority_release SET counts = counts || %s WHERE release_id = %s"

# (external_id, change, detail, new record or None, its hash or None)
Row = tuple[str, str, dict[str, Any], dict[str, Any] | None, str | None]


def side(old: list[Any], new: list[Any]) -> dict[str, list[Any]]:
    """The items only the new list has (`added`) and only the old one has (`removed`)."""
    return {
        "added": [x for x in new if x not in old],
        "removed": [x for x in old if x not in new],
    }


def compare(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """The field-level diff of two ConceptRecords (as JSON): per list field the added and removed
    items, for the attributes the changed keys with their new and old value, for the scalar fields
    `{"from", "to"}`. A field that did not change is absent.
    ponytail: a name whose trust changed shows as one removed and one added name (kind changed)."""
    detail: dict[str, Any] = {}
    for key in LIST_FIELDS:
        changed = side(old[key], new[key])
        if changed["added"] or changed["removed"]:
            detail[key] = changed
    attributes = {
        "added": {k: v for k, v in new["attributes"].items() if old["attributes"].get(k) != v},
        "removed": {k: v for k, v in old["attributes"].items() if new["attributes"].get(k) != v},
    }
    if any(attributes.values()):
        detail["attributes"] = attributes
    for key in SCALAR_FIELDS:
        if old[key] != new[key]:
            detail[key] = {"from": old[key], "to": new[key]}
    return detail


def classify(
    release_id: int,
    changes: Iterable[tuple[str, dict[str, Any] | None, dict[str, Any] | None, str | None]],
) -> list[Row]:
    """(external_id, old, new, new hash) -> the rows to write: `added` (no old), `removed` (no new)
    or `changed`. Unchanged concepts have no row (`same` is the absence of a row)."""
    rows: list[Row] = []
    for external_id, old, new, new_hash in changes:
        if new is None:
            rows.append((external_id, "removed", {"release_id": release_id}, None, None))
        elif old is None:
            rows.append((external_id, "added", {"release_id": release_id}, new, new_hash))
        else:
            rows.append((external_id, "changed", compare(old, new), new, new_hash))
    return rows


def full_changes(
    ref: psycopg.Connection[Any], release_id: int, authority_id: int, code: str, active: int
) -> list[Row]:
    """The staging table of the validated release against the active versions, joined in SQL."""
    stage_table, _ = stage.stage_names(release_id)
    params = {"active": active, "release": release_id, "authority": authority_id, "code": code}
    try:
        found = ref.execute(
            sql.SQL(FULL_SQL).format(old=sql.SQL(OLD_CTE), stage=stage_table),
            {**params, "ids": None},
        ).fetchall()
    except psycopg.errors.UndefinedTable as exc:
        raise stage.LoadError(
            f"the staging table of release {release_id} is gone. Fix: run `std refdata load` for "
            "this version again"
        ) from exc
    return classify(release_id, ((e, o, n, h) for e, o, n, h in found))


def delta_changes(
    ref: psycopg.Connection[Any],
    release_id: int,
    authority_id: int,
    source: str,
    folder: Path,
    active: int,
) -> list[Row]:
    """The delta folder against the active versions of the ids it names."""
    delta = read_delta(source, folder)
    by_id = {r.external_id: r for r in delta.records}
    deleted = set(delta.deleted)
    ids = sorted(set(by_id) | set(delta.names_added) | set(delta.names_deleted) | deleted)
    params = {"active": active, "release": release_id, "authority": authority_id, "ids": ids}
    old = {
        e: ConceptRecord.model_validate(c)
        for e, c in ref.execute(sql.SQL(OLD_SQL).format(old=sql.SQL(OLD_CTE)), params).fetchall()
    }
    changes: list[tuple[str, dict[str, Any] | None, dict[str, Any] | None, str | None]] = []
    for external_id in ids:
        was = old.get(external_id)
        if external_id in deleted:  # ponytail: a delete of an unknown id is ignored
            if was is not None:
                changes.append((external_id, was.model_dump(mode="json"), None, None))
        elif was is not None or external_id in by_id:
            now = merged(was, by_id.get(external_id), delta)
            if was is None or stage.content_hash(now) != stage.content_hash(was):
                changes.append(
                    (
                        external_id,
                        was.model_dump(mode="json") if was else None,
                        now.model_dump(mode="json"),
                        stage.content_hash(now),
                    )
                )
    return classify(release_id, changes)


def write(
    ref: psycopg.Connection[Any],
    admin: psycopg.Connection[Any],
    release_id: int,
    authority_id: int,
    rows: list[Row],
    counts: dict[str, int],
) -> None:
    """Replace the release's diff rows and version rows (a diff can be run again). Removed concepts
    keep every row they have and get the status `removed`.
    ponytail: a run again does not undo the `removed` status of a concept the new run keeps; reload
    the release (restage) and ask the owner if that case appears."""
    for statement in CLEAR_SQL:
        admin.execute(statement, {"release": release_id})
    for external_id, change, detail, new, new_hash in rows:
        ref.execute(INSERT_DIFF_SQL, [release_id, external_id, change, Jsonb(detail)])
        if change == "removed":
            ref.execute(REMOVE_SQL, [authority_id, external_id])
        if new is not None:
            if change == "added":
                ref.execute(
                    INSERT_CONCEPT_SQL,
                    [authority_id, external_id, new["concept_type"], new["status"]],
                )
            ref.execute(
                INSERT_VERSION_SQL, [release_id, Jsonb(new), new_hash, authority_id, external_id]
            )
    ref.execute(COUNTS_SQL, [Jsonb({"diff": counts}), release_id])


def diff_release(
    settings: Settings, data_dir: Path | None, source: str, version: str, delta: bool
) -> str:
    """`std release diff`. Returns the one-line summary; raises `stage.LoadError` (exit 1) when the
    release cannot be diffed; the message names the fix."""
    try:
        src = fetch.get_source(source)
    except fetch.RefdataError as exc:
        raise stage.LoadError(str(exc)) from exc
    stage.register()
    ref_url = settings.std_ref_url.get_secret_value()
    admin_url = migrations.database_url(settings.std_admin_url.get_secret_value(), ref_url)
    label = f"{source} {version}"
    with (
        psycopg.connect(ref_url) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        psycopg.connect(admin_url, autocommit=True) as admin,
    ):
        authority = ref.execute(stage.AUTHORITY_SQL, [src.authority_code]).fetchone()
        active = ref.execute(ACTIVE_SQL, [authority[0] if authority else None]).fetchone()
        if authority is None or active is None:
            raise stage.LoadError(
                f"{source} has no active release to compare with. Fix: run `std refdata load "
                f"--source {source} --version <first version>` first"
            )
        authority_id = int(authority[0])
        if delta:
            if data_dir is None:
                raise stage.LoadError(
                    "STD_DATA_DIR is not set. Fix: set STD_DATA_DIR in .env to the folder that "
                    "holds releases/"
                )
            folder = fetch.release_dir(data_dir, src, version)
            stage.verify(folder)
            staged = stage.start_release(ref, work, admin, src.authority_code, version, folder)
            release_id = staged.release_id
            rows = delta_changes(ref, release_id, authority_id, source, folder, active[0])
        else:
            row = ref.execute(stage.RELEASE_ROW_SQL, [authority_id, version]).fetchone()
            if row is None or row[1] != "validated":
                raise stage.LoadError(
                    f"{label} is {row[1] if row else 'not loaded'}, not validated. Fix: run "
                    f"`std refdata load --source {source} --version {version}` (a second release "
                    "of a source stops at validated), then diff it"
                )
            release_id = row[0]
            rows = full_changes(ref, release_id, authority_id, src.authority_code, active[0])
        counts = {c: sum(r[1] == c for r in rows) for c in ("added", "removed", "changed")}
        events.record(
            work, ACTOR, "release.validate", "release", str(release_id),
            evidence={"diff": counts}, payload={"diff": True, "delta": delta},
        )  # fmt: skip
        work.commit()
        write(ref, admin, release_id, authority_id, rows, counts)
        if delta:
            ref.execute(
                stage.SET_STATUS_SQL,
                ["validated", Jsonb({"diff": counts, "delta": True}), release_id],
            )
        ref.commit()
    listed = ", ".join(f"{n} {change}" for change, n in counts.items())
    return f"{label}: {listed}"
