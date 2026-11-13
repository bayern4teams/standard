"""Shared helpers of the P1-S14 contract tests (20-phase-1.md P1-S14, 5% audit, Clopper-Pearson,
pause and resume; design.md D5, D29, #68, #69, #118, #127).

Every test drives the `std` CLI in a subprocess (03 §1.1) and reads `work.*` with its own SQL as
`std_admin` (D1). The world is the one of P1-S06 (`p1_s06_world.world`: a source table, a confirmed
binding, trusted names planted in the plain `refdb`), with `resolved` values that tier 0 approves
(`mapping.method = 'tier0.alias'`). Reviewers answer through the Argilla REST API
(`p1_s13_world.Rest`, no browser: Chromium is not available on the test server). Expected
statistics come from `scipy.stats.beta.ppf` (the definition of the Clopper-Pearson bounds, a
declared dependency), never from the code under test (L2). Nothing here imports `standard.*`
(03 §2).

The readings of the plan that the tests lock are listed in evidence/P1-S14/progress.md.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from p1_s04_world import set_env
from p1_s06_world import World, out, world
from p1_s13_world import Rest
from psycopg.rows import dict_row
from scipy.stats import beta
from support.cli import run_std
from support.containers import HttpService, PgServer, WorkDb

TYPE = "skill"
DATASET = f"std_audit_{TYPE}"
TARGET = 0.01  # design.md D5: the default error target
RESUME_TEXT = f"resume tier0 {TYPE}"  # what `std audit resume` prints after `type exactly: `
WRONG_VERDICTS = ("wrong_entity", "wrong_match_type", "invalid_value")  # every one is an error
VALUE_ID_BASE = 5000  # value IDs start here, so that they cannot be mistaken for n, x or a count
INT = re.compile(r"(?<![\w.])\d+\b(?!\.\d)")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
STATUS_WORDS = ("certified", "paused", "not_yet_certified")

ITEMS_SQL = (
    "SELECT a.audit_id, a.value_id, a.mapping_id, a.entity_type, a.draw_event, a.verdict, "
    "a.reviewer, a.verdict_event, m.method, m.state, m.entity_id, m.valid_to "
    "FROM work.audit_item a JOIN work.value_mapping m USING (mapping_id) ORDER BY a.audit_id"
)
POLICY_SQL = (
    "SELECT version, audit_rate, error_target, tier0_paused, event_id "
    "FROM work.match_policy_version WHERE entity_type = %s ORDER BY version"
)


# --------------------------------------------------------------------------- the definition


def cp_upper(x: int, n: int, level: float = 0.95) -> float:
    """The one-sided upper Clopper-Pearson bound by its definition: the p at which the chance of
    at most x errors in n is 1 - level, i.e. the `level` quantile of Beta(x+1, n-x) (1 at x = n)."""
    return 1.0 if x == n else float(beta.ppf(level, x + 1, n - x))


def cp_lower(x: int, n: int, level: float = 0.95) -> float:
    """The one-sided lower bound: the `1 - level` quantile of Beta(x, n-x+1) (0 at x = 0)."""
    return 0.0 if x == 0 else float(beta.ppf(1 - level, x, n - x + 1))


def prints_number(text: str, value: float, tol: float = 5e-4) -> bool:
    """True when the text holds a number equal to `value` (as a fraction, within `tol`) or to
    `100 * value` (as a percent, within `100 * tol`): the plan fixes no format for the report."""
    return any(
        abs(float(t) - value) <= tol or abs(float(t) - 100 * value) <= 100 * tol
        for t in NUMBER.findall(text)
    )


def int_tokens(text: str) -> set[int]:
    """The whole numbers of a text (a number inside a word, a decimal or a date part is not one)."""
    return {int(t) for t in INT.findall(text)}


def status_words(text: str) -> set[str]:
    """The statuses of the plan named in a text (`certified` does not match inside
    `not_yet_certified`: the underscore is a word character)."""
    return {w for w in STATUS_WORDS if re.search(rf"\b{w}\b", text)}


# --------------------------------------------------------------------------- the stack


def argilla_stack(request: pytest.FixtureRequest) -> tuple[HttpService, Rest]:
    """The session's Argilla stack and the tests' own REST client, with every audit dataset of the
    workspace removed (the type names of the tests are fixed, so datasets of an earlier test would
    collide; they are the test's own data)."""
    svc: HttpService = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    for ds in rest.ok("GET", "/api/v1/me/datasets")["items"]:
        if ds["name"].startswith("std_audit_") and ds["workspace_id"] == rest.workspace_id():
            rest.ok("DELETE", f"/api/v1/datasets/{ds['id']}")
    return svc, rest


def dataset_records(rest: Rest) -> list[dict[str, Any]]:
    ds = rest.dataset(DATASET)
    return [] if ds is None else rest.records(ds["id"])


def record_value_ids(records: list[dict[str, Any]]) -> list[int]:
    return [int(r["metadata"]["value_id"]) for r in records]


def submit_verdicts(rest: Rest, verdict_of: dict[int, str]) -> dict[str, str]:
    """A fresh annotator answers every record whose `value_id` is a key of `verdict_of`, as a
    submitted response through the REST API. Returns the annotator (id, username, ...)."""
    reviewer = rest.new_user()
    for rec in dataset_records(rest):
        verdict = verdict_of.get(int(rec["metadata"]["value_id"]))
        if verdict is not None:
            rest.submit(reviewer, rec["id"], {"verdict": verdict}, "submitted")
    return reviewer


# --------------------------------------------------------------------------- the world


def set_audit_rate(w: World, rate: float) -> None:
    """Append a policy version of the type with another audit rate (the table is append-only)."""
    with w.work() as work:
        event = work.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id, "
            "reason) VALUES ('p1-s14', 'system', 'policy.change', 'policy', %s, 'audit rate') "
            "RETURNING event_id",
            [TYPE],
        ).fetchone()
        assert event is not None
        work.execute(
            "INSERT INTO work.match_policy_version (entity_type, version, error_target, "
            "audit_rate, enabled_tiers, tier0_paused, event_id) SELECT entity_type, version + 1, "
            "error_target, %s, enabled_tiers, tier0_paused, %s FROM work.match_policy "
            "WHERE entity_type = %s",
            [rate, event["event_id"], TYPE],
        )


def rows_of(work_db: WorkDb, query: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    with psycopg.connect(work_db.admin_url(), autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()  # type: ignore[arg-type]


def plant_pause(work_db: WorkDb, paused: bool) -> None:
    """Append a policy version with `tier0_paused` set, as the pause or the resume would (for the
    tests that need a paused policy without the whole audit)."""
    action, actor_type = ("audit.pause", "rule") if paused else ("audit.resume", "human")
    with psycopg.connect(work_db.admin_url(), autocommit=True, row_factory=dict_row) as work:
        event = work.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p1-s14', %s, %s, 'audit', %s) RETURNING event_id",
            [actor_type, action, TYPE],
        ).fetchone()
        assert event is not None
        work.execute(
            "INSERT INTO work.match_policy_version (entity_type, version, error_target, "
            "audit_rate, enabled_tiers, tier0_paused, event_id) SELECT entity_type, version + 1, "
            "error_target, audit_rate, enabled_tiers, %s, %s FROM work.match_policy "
            "WHERE entity_type = %s",
            [paused, event["event_id"], TYPE],
        )


@contextlib.contextmanager
def audit_world(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    svc: HttpService | None = None,
    *,
    resolved: int,
    ambiguous: int = 0,
    unresolved: int = 0,
    audit_rate: float | None = None,
    offset_ids: bool = False,
) -> Iterator[World]:
    """The world of P1-S06 with `resolved` tier-0 approvals (and no other value unless asked), the
    Argilla stack in its `.env` when `svc` is given, the policy audit rate when `audit_rate` is
    given, and value IDs from `VALUE_ID_BASE` when `offset_ids`."""
    with world(
        refdb, src_pg, work_db, tmp_path, resolved=resolved, ambiguous=ambiguous,
        unresolved=unresolved,
    ) as w:  # fmt: skip
        if svc is not None:
            keys = {
                "STD_ARGILLA_URL": svc.url,
                "STD_ARGILLA_API_KEY": svc.api_key,
                "STD_ARGILLA_WORKSPACE": svc.env["WORKSPACE"],
            }
            set_env(w.env, **keys)
        if audit_rate is not None:
            set_audit_rate(w, audit_rate)
        if offset_ids:
            w.scalar(
                "SELECT setval(pg_get_serial_sequence('work.observed_value', 'value_id'), %s) AS v",
                [VALUE_ID_BASE],
            )
        yield w


# --------------------------------------------------------------------------- the CLI and the rows


def std_ok(w: World, *args: str) -> str:
    r = run_std(list(args), w.env)
    assert r.returncode == 0, f"`std {' '.join(args)}` exited {r.returncode}:\n{out(r)}"
    return (r.stdout or "") + (r.stderr or "")


def draw(w: World) -> str:
    return std_ok(w, "audit", "draw", "--type", TYPE)


def pull(w: World) -> str:
    return std_ok(w, "audit", "pull")


def report(w: World) -> str:
    return std_ok(w, "audit", "report", "--type", TYPE)


def items(w: World) -> list[dict[str, Any]]:
    return w.rows(ITEMS_SQL)


def events(w: World, action: str) -> list[dict[str, Any]]:
    return w.rows("SELECT * FROM work.decision_event WHERE action = %s ORDER BY event_id", [action])


def policy(w: World | WorkDb) -> list[dict[str, Any]]:
    return rows_of(w if isinstance(w, WorkDb) else w.work_db, POLICY_SQL, [TYPE])


def event_field(event: dict[str, Any], key: str) -> Any:
    """A key of an event's `evidence`, else of its `payload` (the plan says the seed and the
    pause figures are "in the event" and does not name the column for the seed)."""
    for column in ("evidence", "payload"):
        if key in (event[column] or {}):
            return event[column][key]
    return None


def current_resolved(w: World) -> list[dict[str, Any]]:
    """The current mapping rows with state `resolved`, oldest first."""
    return w.rows(
        "SELECT m.mapping_id, m.value_id, m.entity_id, m.method FROM work.value_mapping m "
        "JOIN work.observed_value v USING (value_id) WHERE v.binding_id = %s AND "
        "m.state = 'resolved' AND m.valid_to IS NULL ORDER BY m.mapping_id",
        [w.binding_id],
    )


def plant_audit(w: World, *, correct: int, wrong: int, unsure: int = 0) -> None:
    """Audit items written straight into the tables of the plan (as a draw and a pull would), for
    the oldest current approvals: the figures of a type without a draw."""
    verdicts = ["correct"] * correct + ["wrong_entity"] * wrong + ["unsure"] * unsure
    mappings = current_resolved(w)
    assert len(mappings) >= len(verdicts), (len(mappings), len(verdicts))
    with w.work() as work:
        draw_event = work.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id, "
            "payload) VALUES ('p1-s14', 'system', 'audit.sample', 'audit', %s, '{\"seed\": 1}') "
            "RETURNING event_id",
            [TYPE],
        ).fetchone()
        assert draw_event is not None
        for m, verdict in zip(mappings, verdicts, strict=False):
            result = work.execute(
                "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
                "subject_id) VALUES ('p1-s14', 'human', 'audit.result', 'audit', %s) "
                "RETURNING event_id",
                [str(m["mapping_id"])],
            ).fetchone()
            assert result is not None
            work.execute(
                "INSERT INTO work.audit_item (value_id, mapping_id, entity_type, draw_event, "
                "verdict, reviewer, verdict_event) VALUES (%s, %s, %s, %s, %s, 'p1-s14', %s)",
                [m["value_id"], m["mapping_id"], TYPE, draw_event["event_id"], verdict,
                 result["event_id"]],
            )  # fmt: skip
