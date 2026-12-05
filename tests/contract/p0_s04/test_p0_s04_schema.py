"""P0-S04 contract tests T04-T08: the core schemas (10-phase-0.md P0-S04, design.md D32, D35).

The tests connect as `std_app` and as `std_admin` with their own SQL (D1). Expected values come from
the plan text: the migration SQL of P0-S04 and design.md D35 (L2).

The locked `refdb` and `work_db` fixtures run `std db migrate` in their setup, so the tests
request them in the test body (`request.getfixturevalue`): before P0-S04 a missing
`std db migrate` fails the test, not its setup (03 §2). Writes to the shared session `stdref`
(T05, T06) run inside a transaction that is rolled back; T04 writes only to its own
`stdwork_<rand>` database.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest
from psycopg import errors
from support.containers import PgServer, WorkDb
from support.evidence import save_sql

# T07: the 12 entity types of the plan's INSERT, with uses_vectors (D32, #89).
ENTITY_TYPES = {
    "skill": True,
    "occupation": True,
    "job_title": True,
    "field_of_study": True,
    "industry": True,
    "technology": True,
    "organization": False,
    "location": False,
    "country": False,
    "language": False,
    "seniority": False,
    "job_function": False,
    "employment_type": False,  # #291 owner 2026-12-03 Q3: third axis (stdref/0011), 12 -> 13
}

# T08: every action design.md D35 names, as the codes of the P0-S04 migration comment. D35 names the
# actions in prose; each group below quotes the D35 phrase it comes from.
D35_ACTIONS = {
    # column-type suggest/confirm/reject
    "binding.suggest",
    "binding.confirm",
    "binding.reject",
    # column-action and write-mode confirm
    "action.confirm",
    "writemode.confirm",
    # tier-0 auto-approve
    "mapping.auto_approve",
    # every AI suggestion of every tier
    "suggestion.record",
    # review approve/reject/edit
    "review.approve",
    "review.reject",
    "review.edit",
    # candidate rejection
    "candidate.reject",
    # alias added/retired
    "alias.add",
    "alias.retire",
    # entity proposed/approved/rejected/merged/split
    "entity.propose",
    "entity.approve",
    "entity.reject",
    "entity.merge",
    "entity.split",
    # write-back with old/new value
    "writeback.apply",
    # audit samples and results
    "audit.sample",
    "audit.result",
    # release staged/validated/activated + impact report
    "release.stage",
    "release.validate",
    "release.activate",
    "release.impact",
    # policy/threshold changes and benchmark approvals
    "policy.change",
    "benchmark.approve",
    # GPU queue/retry events
    "gpu.queue",
    "gpu.retry",
}


# --------------------------------------------------------------------------- T04


def test_P0_S04_T04_decision_event_is_append_only(request: pytest.FixtureRequest) -> None:
    work_db: WorkDb = request.getfixturevalue("work_db")
    action = f"test.p0_s04_t04_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(work_db.admin_url(), autocommit=True) as admin:
        admin.execute(
            "INSERT INTO work.action_type (code, applies_to_ref) VALUES (%s, false)", [action]
        )
        row = admin.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p0-s04-t04', 'system', %s, 'run', 't04') RETURNING event_id, reason",
            [action],
        ).fetchone()
    assert row is not None
    event_id, reason = row

    update = "UPDATE work.decision_event SET reason = 'changed' WHERE event_id = %s"
    delete = "DELETE FROM work.decision_event WHERE event_id = %s"

    with psycopg.connect(work_db.app_url(), autocommit=True) as app:
        with pytest.raises(errors.InsufficientPrivilege):
            app.execute(update, [event_id])
        with pytest.raises(errors.InsufficientPrivilege):
            app.execute(delete, [event_id])
        with pytest.raises(errors.InsufficientPrivilege):
            app.execute("TRUNCATE work.decision_event")

    with psycopg.connect(work_db.admin_url(), autocommit=True) as admin:
        is_super = admin.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        assert is_super.fetchone() == (True,), "std_admin is not a superuser"
        with pytest.raises(psycopg.Error, match="append-only"):
            admin.execute(update, [event_id])
        with pytest.raises(psycopg.Error, match="append-only"):
            admin.execute(delete, [event_id])
        # #181: TRUNCATE as the superuser fails, too. A plain TRUNCATE stops on the foreign keys
        # that reference decision_event (outbox_state, source_db) before any trigger fires, so the
        # trigger is reached only with CASCADE: that form must fail with "append-only".
        with pytest.raises(psycopg.Error):
            admin.execute("TRUNCATE work.decision_event")
        with pytest.raises(psycopg.Error, match="append-only"):
            admin.execute("TRUNCATE work.decision_event CASCADE")
        check = "SELECT count(*), max(reason) FROM work.decision_event WHERE event_id = %s"
        after = admin.execute(check, [event_id]).fetchone()
    save_sql("T04_decision_event_after", check, [after] if after else [])
    assert after == (1, reason), f"event {event_id} was changed or removed: {after}"


# --------------------------------------------------------------------------- T05


def test_P0_S04_T05_std_app_cannot_delete_entities_or_write_lookups(
    request: pytest.FixtureRequest,
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with psycopg.connect(refdb.app_url("stdref")) as app:  # one transaction, rolled back below
        try:
            with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                app.execute("DELETE FROM ref.entity")
        finally:
            app.rollback()

    # #179: the lookup tables get their rows only from migrations, so std_app may not INSERT or
    # UPDATE them. Each statement runs in its own transaction, rolled back, and every outcome is
    # collected so one run names all statements that were not denied.
    code = f"p0_s04_t05_{uuid.uuid4().hex[:8]}"
    statements: dict[str, list[tuple[str, list[object]]]] = {
        "stdref": [
            ("INSERT INTO ref.entity_type (code, uses_vectors) VALUES (%s, false)", [code]),
            ("UPDATE ref.entity_type SET uses_vectors = uses_vectors", []),
            (
                "INSERT INTO ref.authority (authority_id, code, name, license, attribution) "
                "VALUES (-1, %s, 'P0-S04-T05', 'test', 'test')",
                [code],
            ),
            ("UPDATE ref.authority SET name = name", []),
        ],
        "stdwork": [
            ("INSERT INTO work.action_type (code, applies_to_ref) VALUES (%s, false)", [code]),
            ("UPDATE work.action_type SET applies_to_ref = applies_to_ref", []),
        ],
    }
    not_denied = []
    for db, stmts in statements.items():
        with psycopg.connect(refdb.app_url(db)) as app:
            for stmt, params in stmts:
                try:
                    app.execute(stmt, params)
                    not_denied.append(f"{db}: {stmt!r} succeeded")
                except errors.InsufficientPrivilege as exc:
                    if "permission denied" not in str(exc):
                        not_denied.append(
                            f"{db}: {stmt!r} failed without 'permission denied': {exc}"
                        )
                except psycopg.Error as exc:
                    not_denied.append(f"{db}: {stmt!r} failed with {type(exc).__name__}: {exc}")
                finally:
                    app.rollback()
    assert not not_denied, "std_app may write a lookup table (#179):\n" + "\n".join(not_denied)


# --------------------------------------------------------------------------- T06


def test_P0_S04_T06_one_active_release_per_authority(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    tag = uuid.uuid4().hex[:8]
    release = (
        "INSERT INTO ref.authority_release "
        "(authority_id, version, retrieved_at, local_path, sha256, status) "
        "VALUES (%s, %s, now(), %s, %s, 'active')"
    )
    release_with_status = release.replace("'active'", "%s")
    with psycopg.connect(refdb.admin_url("stdref")) as conn:  # one transaction, rolled back below
        try:
            row = conn.execute(
                "SELECT coalesce(max(authority_id), 0) + 1 FROM ref.authority"
            ).fetchone()
            assert row is not None
            authority_id = row[0]
            conn.execute(
                "INSERT INTO ref.authority (authority_id, code, name, license, attribution) "
                "VALUES (%s, %s, %s, 'test', 'test')",
                [authority_id, f"p0_s04_t06_{tag}", f"P0-S04-T06 {tag}"],
            )
            conn.execute(release, [authority_id, "v1", f"releases/p0_s04_t06/{tag}/v1", "0" * 64])
            # #182: a staged and a superseded release of the same authority exist beside the
            # active one. Inserted before the failing INSERT below, which aborts the transaction.
            for version, status in (("v0", "superseded"), ("v3", "staged")):
                conn.execute(
                    release_with_status,
                    [
                        authority_id,
                        version,
                        f"releases/p0_s04_t06/{tag}/{version}",
                        "2" * 64,
                        status,
                    ],
                )
            by_status = (
                "SELECT status::text, count(*) FROM ref.authority_release "
                "WHERE authority_id = %s GROUP BY status"
            )
            statuses = dict(conn.execute(by_status, [authority_id]).fetchall())
            assert statuses == {"active": 1, "staged": 1, "superseded": 1}, (
                f"releases per status of one authority: {statuses}"
            )
            with pytest.raises(errors.UniqueViolation) as exc:
                conn.execute(
                    release, [authority_id, "v2", f"releases/p0_s04_t06/{tag}/v2", "1" * 64]
                )
            assert exc.value.diag.constraint_name == "authority_release_one_active", (
                f"the second active release failed on {exc.value.diag.constraint_name!r}, "
                "not on the unique index authority_release_one_active"
            )
        finally:
            conn.rollback()


# --------------------------------------------------------------------------- T07


def test_P0_S04_T07_entity_types_and_uses_vectors(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    query = "SELECT code, uses_vectors FROM ref.entity_type ORDER BY code"
    with psycopg.connect(refdb.admin_url("stdref")) as conn:
        rows = conn.execute(query).fetchall()
    save_sql(
        "T07_entity_type_counts",
        query,
        [{"rows": len(rows), "uses_vectors_true": sum(1 for _, v in rows if v)}],
    )
    assert len(rows) == len(ENTITY_TYPES), f"ref.entity_type has {len(rows)} rows, expected 12"
    assert dict(rows) == ENTITY_TYPES


# --------------------------------------------------------------------------- T08


def test_P0_S04_T08_action_types_cover_d35(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    query = "SELECT code FROM work.action_type"
    with psycopg.connect(refdb.admin_url("stdwork")) as conn:
        codes = {code for (code,) in conn.execute(query).fetchall()}
    missing = sorted(D35_ACTIONS - codes)
    save_sql(
        "T08_action_type_counts",
        query,
        [{"action_types": len(codes), "d35_actions": len(D35_ACTIONS), "missing": len(missing)}],
    )
    assert not missing, f"work.action_type lacks these D35 actions: {missing}"
