"""Shared helpers of the P2-S07 contract tests (30-phase-2.md P2-S07: review queue, bulk confirm,
alias growth, new entities, relation suggestions; D29, #8, #15, #70, #114, #120, #129).

Scope (owner, 2026-11-15): the embedder, the reranker and the decision model are not available.
No test of this step needs them: the tier-1 candidates and the tier-2 and tier-3 suggestions that
the queue reads are rows of `work.suggestion` and `work.candidate_set`, which the tests write
with their own SQL (as the plan's "suggestions that already exist in tables"); the tier-1 output
of T05 is `standard.match.tier1.retrieve`, which is lexical. The tests therefore carry no `gpu`
marker. T03 (Playwright) needs Chromium, which the test server lacks (the state of P1-S13 T02 and
T05); it fails at `std review push` first, so it shows the missing behaviour today.

The plan names `std review push --type T` and `std review pull --type T`, the dataset
`std_review_<type>`, the datasets `std_relation_suggest` and `std_merge_suggest`, the metadata
`priority`, the table `work.review_item(value_id, dataset, record_id, pushed_event, status,
response_event)` and the actions of the events. It names no output text, no `--type` value for the
two suggestion datasets, and no question names for them. The surface the tests use (each choice
is a question to the lead, evidence/P2-S07/progress.md):

- `std review push --type relation_suggest` and `--type merge_suggest` push the `open` rows of
  `work.relation_suggestion` and `work.merge_suggestion` to `std_relation_suggest` and
  `std_merge_suggest`; `pull` takes the same `--type`. Each dataset has one label question with the
  labels `accept` and `reject` (the tests find it by its labels, not by its name) and shows the
  names of both entities as text in its fields.
- `std review pull --type T` may apply the outbox itself; the tests run `std events apply`
  afterwards (it is idempotent), so they check the state the plan promises after both.
- The candidates of a record are the lines `c<n>: <text>` of its `candidates` field, and the
  occupation candidates of a job-title record the lines `o<n>: <text>` of any field; `<text>`
  holds the entity's name. The tests find a candidate by its unique name, never by position.
- The labels of the `seniority` and `job_function` questions are the entities' names (the plan:
  "the approved vocabulary"), planted as entities of those types.
- Tier 1 candidates of a value: `work.suggestion` rows `tier = 1` with `rank`; the policy `k` cuts
  the list. Tier 2: one row per candidate with the probability of `exact` in `probability`
  (the answer is the row with the highest one); tier 3: one row per value.
- A global alias that is blocked says `global blocked: name not unique` in the reason, evidence
  or payload of an event of that value, or in the output of `std review pull`.
- The Argilla timestamps of a response (`inserted_at`, `updated_at`) are stored in the evidence or
  payload of the value's review event, or are the event's own time.

A world is the one of P1-S06 (a source database, a confirmed binding, reference data planted in
the session's plain `refdb` and removed at the end) with a binding context column `country`, so that
a twin row of a value (same text, another country) is a new decision unit (T02). Each test uses its
own entity type, so that the Argilla datasets `std_review_<type>` of tests that run side by side
never meet; the two suggestion datasets are guarded by a file lock. Nothing here imports
`standard.*` at module level (03 §2).
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import re
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest
from p1_s06_world import NAME, World, out, source_database
from p1_s13_world import Rest, escaped, utc
from psycopg.rows import dict_row
from support.cli import run_std
from support.containers import HttpService, PgServer, WorkDb, write_env

REL = "std_relation_suggest"
MERGE = "std_merge_suggest"
OWN_DATASETS = (
    "std_review_job_title",
    "std_review_skill",
    "std_review_technology",
    "std_review_industry",
    "std_review_field_of_study",
    "std_review_language",
    "std_review_country",
    "std_review_seniority",
    REL,
    MERGE,
)
RELATION_LOCK = Path(tempfile.gettempdir()) / "std-p2s07-suggestion-datasets.lock"
EVENT_GAP = 1000  # work event IDs start this far above the highest ref.applied_event ID
GLOBAL_BLOCKED = "global blocked: name not unique"
STAMP_TOLERANCE_S = 1.0
ISO = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?")

REVIEW_EVENTS_SQL = (
    "SELECT * FROM work.decision_event WHERE action LIKE 'review.%' ORDER BY event_id"
)
# One current row per value (the unique index of P1-S01).
MAPPING_SQL = "SELECT * FROM work.value_mapping WHERE value_id = %s AND valid_to IS NULL"


# --------------------------------------------------------------------------- the Argilla stack


def argilla_stack(request: pytest.FixtureRequest) -> tuple[HttpService, Rest]:
    """The session's Argilla stack and the tests' own REST client, with the datasets of this
    step's tests removed (their names are fixed by the type, so datasets of an earlier test would
    collide; they are the tests' own data, and no other step's dataset is touched)."""
    svc: HttpService = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    wid = rest.workspace_id()
    for ds in rest.ok("GET", "/api/v1/me/datasets")["items"]:
        if ds["workspace_id"] == wid and ds["name"] in OWN_DATASETS:
            rest.ok("DELETE", f"/api/v1/datasets/{ds['id']}")
    return svc, rest


@contextlib.contextmanager
def suggestion_datasets_lock() -> Iterator[None]:
    """One test at a time uses `std_relation_suggest` and `std_merge_suggest` (fixed names)."""
    with RELATION_LOCK.open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def drop_suggestion_datasets(rest: Rest) -> None:
    wid = rest.workspace_id()
    for ds in rest.ok("GET", "/api/v1/me/datasets")["items"]:
        if ds["workspace_id"] == wid and ds["name"] in (REL, MERGE):
            rest.ok("DELETE", f"/api/v1/datasets/{ds['id']}")


# --------------------------------------------------------------------------- the world


@dataclass
class RWorld(World):
    """The P1-S06 world with the values and the entity type of this step's world."""

    values: list[str] = field(default_factory=list)
    entity_type: str = ""


def build_binding(work_db: WorkDb, entity_type: str) -> int:
    """A source_db row as `std profile run` writes it and a confirmed atomic binding of `t.v` with
    the context column `country` (written with std_admin, as P1-S06 does)."""
    context = {"columns": {"country": 's."country"'}}
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p2-s07', 'system', 'binding.confirm', 'binding', 'p2-s07') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) "
            "RETURNING db_id",
            [NAME, f"SRC_{NAME.upper()}_"],
        ).fetchone()
        assert ev is not None and db is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, value_format, context, status, event_id) "
            "VALUES (%s, 'public', 't', 'v', 'text', %s, 'atomic', %s, 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], entity_type, json.dumps(context), ev[0]],
        ).fetchone()
    assert row is not None
    return int(row[0])


def set_k(w: World, entity_type: str, k: int) -> None:
    """Append a policy version of the type with `k` (the table is append-only)."""
    event = plant_event(w, "policy.change", "policy", entity_type)
    w.rows(
        "INSERT INTO work.match_policy_version (entity_type, version, error_target, audit_rate, "
        "k, enabled_tiers, tier0_paused, event_id) SELECT entity_type, version + 1, error_target, "
        "audit_rate, %s, enabled_tiers, tier0_paused, %s FROM work.match_policy "
        "WHERE entity_type = %s RETURNING version",
        [k, event, entity_type],
    )


@contextlib.contextmanager
def review_world(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    svc: HttpService,
    *,
    entity_type: str,
    count: int,
    k: int = 5,
) -> Iterator[RWorld]:
    """A world with `count` distinct values of the type, `w.values[i]` (lower case, single
    spaced, no entity has the name, so tier 0 leaves each `unresolved`), each in country `DE`. The
    work event IDs start above every ID of `ref.applied_event` (shared by the session's tests),
    so that an applied event of this world is never taken for an old one. The planted entities
    and every entity the CLI creates are removed at the end."""
    tag = f"zz{uuid.uuid4().hex[:8]}"
    with source_database(src_pg) as db:
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name, src_pg=db, argilla=svc)
        values = [f"{tag} v{i:02d} engnr" for i in range(count)]
        w = RWorld(
            refdb, db, work_db, env, build_binding(work_db, entity_type), tag, values=values,
            entity_type=entity_type,
        )  # fmt: skip
        try:
            with w.ref() as ref:
                row = ref.execute("SELECT coalesce(max(event_id), 0) FROM ref.applied_event")
                top = row.fetchone()
            assert top is not None
            w.scalar(
                "SELECT setval(pg_get_serial_sequence('work.decision_event', 'event_id'), %s) AS v",
                [int(top[0]) + EVENT_GAP],
            )
            set_k(w, entity_type, k)
            with w.source() as conn:
                conn.execute("CREATE TABLE public.t (id serial PRIMARY KEY, v text, country text)")
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO public.t (v, country) VALUES (%s, 'DE')",
                        [(v,) for v in values],
                    )
            yield w
        finally:
            remove_entities(w)


def remove_entities(w: World) -> None:
    """Delete the world's entities from stdref: the planted ones and the ones `entity.propose`
    events of this world created, with their names, relations and the applied events."""
    proposed = [
        int(r["subject_id"])
        for r in w.rows(
            "SELECT subject_id FROM work.decision_event WHERE action = 'entity.propose'"
        )
        if str(r["subject_id"]).isdigit()
    ]
    ids = sorted({*w.planted_entities, *proposed})
    events = [r["event_id"] for r in w.rows("SELECT event_id FROM work.decision_event")]
    with w.ref() as ref:
        ref.execute(
            "DELETE FROM ref.entity_relation "
            "WHERE subject_id = ANY(%(i)s) OR object_id = ANY(%(i)s)",
            {"i": ids},
        )
        ref.execute("DELETE FROM ref.entity_redirect WHERE old_entity_id = ANY(%(i)s)", {"i": ids})
        ref.execute("DELETE FROM ref.entity_attribute WHERE entity_id = ANY(%s)", [ids])
        ref.execute("DELETE FROM ref.entity_name WHERE entity_id = ANY(%s)", [ids])
        ref.execute("DELETE FROM ref.entity WHERE entity_id = ANY(%s)", [ids])
        ref.execute("DELETE FROM ref.applied_event WHERE event_id = ANY(%s)", [events])


def value_ids(w: RWorld) -> list[int]:
    """The value IDs of `w.values`, in order."""
    by_norm = {
        r["norm_value"]: int(r["value_id"])
        for r in w.rows(
            "SELECT value_id, norm_value FROM work.observed_value WHERE binding_id = %s",
            [w.binding_id],
        )
    }
    return [by_norm[v] for v in w.values]


# --------------------------------------------------------------------------- planting (SQL)


def plant_event(w: World, action: str, kind: str, subject: str, actor_type: str = "system") -> int:
    rows = w.rows(
        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
        "VALUES ('p2-s07', %s, %s, %s, %s) RETURNING event_id",
        [actor_type, action, kind, subject],
    )
    return int(rows[0]["event_id"])


def plant_entity(w: World, entity_type: str, name: str, *, trusted: bool = True) -> int:
    """An active entity with one trusted global name (name text = norm name, so `name` must be
    lower case and single spaced). IDs come from the sequence, as the plan's allocator does."""
    with w.ref() as ref:
        row = ref.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
        assert row is not None
        eid = int(row[0])
        ref.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
            "VALUES (%s, %s, 'active', 1, 0)",
            [eid, entity_type],
        )
        ref.execute(
            "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
            "source_kind, trusted) VALUES (%s, %s, %s, %s, 'common', 'p2s07', %s)",
            [eid, entity_type, name, name, trusted],
        )
    w.planted_entities.append(eid)
    return eid


def plant_model(w: World, key: str, role: str) -> None:
    event = plant_event(w, "model.register", "model", key)
    w.rows(
        "INSERT INTO work.model (model_key, role, family, served_name, licence, event_id) "
        "VALUES (%s, %s, %s, %s, 'MIT', %s) ON CONFLICT DO NOTHING RETURNING model_key",
        [key, role, key, key, event],
    )


def fingerprint_of(w: World, value_id: int) -> str:
    return str(w.rows(MAPPING_SQL, [value_id])[0]["ref_fingerprint"])


def plant_suggestion(
    w: World,
    value_id: int,
    tier: int,
    model_key: str,
    entity_id: int | None,
    match_type: str | None,
    probability: float | None,
    rank: int | None = None,
) -> None:
    event = plant_event(w, "suggestion.record", "value", str(value_id))
    w.rows(
        "INSERT INTO work.suggestion (value_id, tier, model_key, entity_id, match_type, "
        "probability, rank, ref_fingerprint, event_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
        "RETURNING suggestion_id",
        [value_id, tier, model_key, entity_id, match_type, probability, rank,
         fingerprint_of(w, value_id), event],
    )  # fmt: skip


RERANK_MODEL = "p2s07-rerank"
DECISION_MODEL = "p2s07-decision"
LLM_MODEL = "p2s07-llm"


def plant_candidates(w: World, value_id: int, entity_ids: list[int]) -> None:
    """The tier-1 output of a value: `work.suggestion` rows of tier 1 (rank 1 first, probability =
    the rerank score) and the `reranked` and `retrieved` candidate sets."""
    plant_model(w, RERANK_MODEL, "reranker")
    for rank, eid in enumerate(entity_ids, 1):
        plant_suggestion(w, value_id, 1, RERANK_MODEL, eid, None, round(1 - rank / 100, 2), rank)
    cands = [
        {"entity_id": e, "name_id": None, "lexical": 0.9, "vector": None, "rerank": 1 - i / 100}
        for i, e in enumerate(entity_ids, 1)
    ]
    fp = fingerprint_of(w, value_id)
    for stage in ("retrieved", "reranked"):
        w.rows(
            "INSERT INTO work.candidate_set (value_id, ref_fingerprint, stage, candidates) "
            "VALUES (%s, %s, %s, %s) RETURNING value_id",
            [value_id, fp, stage, json.dumps(cands)],
        )


def plant_relation_suggestion(
    w: World, subject: int, obj: int, relation_type: str, reason: str
) -> int:
    event = plant_event(w, "merge.suggest", "entity", str(subject))
    rows = w.rows(
        "INSERT INTO work.relation_suggestion (subject_id, object_id, relation_type, reason, "
        "score, evidence, event_id) VALUES (%s, %s, %s, %s, 0.9, '{}', %s) RETURNING suggestion_id",
        [subject, obj, relation_type, reason, event],
    )
    return int(rows[0]["suggestion_id"])


def plant_merge_suggestion(w: World, entity_a: int, entity_b: int) -> int:
    a, b = sorted((entity_a, entity_b))
    event = plant_event(w, "merge.suggest", "entity", str(a))
    rows = w.rows(
        "INSERT INTO work.merge_suggestion (entity_a, entity_b, reason, evidence, event_id) "
        "VALUES (%s, %s, 'identical_trusted_name', '{}', %s) RETURNING suggestion_id",
        [a, b, event],
    )
    return int(rows[0]["suggestion_id"])


def bare_world(refdb: PgServer, work_db: WorkDb, tmp_path: Path, svc: HttpService) -> RWorld:
    """A world with no source and no binding: the work database, `.env` with Argilla and the
    event-ID gap (for the suggestion datasets, which need no value)."""
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name, argilla=svc)
    w = RWorld(refdb, refdb, work_db, env, 0, f"zz{uuid.uuid4().hex[:8]}")  # type: ignore[arg-type]
    with w.ref() as ref:
        top = ref.execute("SELECT coalesce(max(event_id), 0) FROM ref.applied_event").fetchone()
    assert top is not None
    w.scalar(
        "SELECT setval(pg_get_serial_sequence('work.decision_event', 'event_id'), %s) AS v",
        [int(top[0]) + EVENT_GAP],
    )
    return w


# --------------------------------------------------------------------------- the CLI


def std_ok(w: World, *args: str) -> str:
    r = run_std(list(args), w.env)
    assert r.returncode == 0, f"`std {' '.join(args)}` exited {r.returncode}:\n{out(r)}"
    return (r.stdout or "") + (r.stderr or "")


def push(w: World, kind: str) -> str:
    return std_ok(w, "review", "push", "--type", kind)


def pull_and_apply(w: World, *kinds: str) -> str:
    """`std review pull` for each type, then `std events apply`. Returns the pull output."""
    printed = "".join(std_ok(w, "review", "pull", "--type", kind) for kind in kinds)
    std_ok(w, "events", "apply")
    return printed


# --------------------------------------------------------------------------- the Argilla side


def server_records(rest: Rest, dataset: str, *include: str) -> list[dict[str, Any]]:
    return rest.records(rest.must_dataset(dataset)["id"], *include)


def by_value(records: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    return {int(r["metadata"]["value_id"]): r for r in records}


def numbered(text: str, letter: str) -> dict[int, str]:
    """The lines `<letter><n>: <text>` of a field, by n."""
    return {int(m.group(1)): m.group(2) for m in re.finditer(rf"^{letter}(\d+):(.*)$", text, re.M)}


def label_of(record: dict[str, Any], letter: str, name: str) -> str:
    """The label (`c<n>` or `o<n>`) of the line whose text holds `name`, in any field of the
    record. Fails with the lines it saw."""
    seen: dict[str, dict[int, str]] = {}
    for fname, text in record["fields"].items():
        lines = numbered(str(text), letter)
        seen[fname] = lines
        for n, line in lines.items():
            if escaped(name) in line:
                return f"{letter}{n}"
    pytest.fail(
        f"no line `{letter}<n>:` with {name!r} in the fields of record "
        f"{record['metadata']}: {seen}",
        pytrace=False,
    )


def labels(rest: Rest, dataset: str) -> dict[str, set[str]]:
    """The option labels of each label question of a dataset, by question name."""
    ds_id = rest.must_dataset(dataset)["id"]
    return {
        name: {o["value"] for o in q["settings"]["options"]}
        for name, q in rest.questions(ds_id).items()
        if q["settings"]["type"] == "label_selection"
    }


def decision_question(rest: Rest, dataset: str) -> str:
    """The label question of a suggestion dataset: the one with the labels accept and reject."""
    found = [n for n, opts in labels(rest, dataset).items() if opts == {"accept", "reject"}]
    assert len(found) == 1, f"{dataset}: label questions with accept/reject: {found}"
    return found[0]


def submit(
    rest: Rest, reviewer: dict[str, str], record: dict[str, Any], values: dict[str, Any]
) -> None:
    rest.submit(reviewer, record["id"], values, "submitted")


def review_answer(
    choice: str,
    match_type: str = "exact",
    scope: str = "binding",
    *,
    other: str | None = None,
    note: str | None = None,
    job: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The answers of one review record. `job` holds the job-title questions (`occupation`,
    `seniority`, `job_function`); a job-title dataset gets `none` for those not given."""
    values: dict[str, Any] = {"choice": choice, "match_type": match_type, "alias_scope": scope}
    if other is not None:
        values["other_entity_id"] = other
    if note is not None:
        values["note"] = note
    if job is not None:
        values |= {"occupation": "none", "seniority": "none", "job_function": "none"} | job
    return values


# --------------------------------------------------------------------------- reading the outcome


def current_mapping(w: World, value_id: int) -> dict[str, Any]:
    rows = w.rows(MAPPING_SQL, [value_id])
    assert len(rows) == 1, f"value {value_id}: {len(rows)} current mapping rows"
    return rows[0]


def events_of(w: World, action: str) -> list[dict[str, Any]]:
    return w.rows("SELECT * FROM work.decision_event WHERE action = %s ORDER BY event_id", [action])


def event_text(event: dict[str, Any]) -> str:
    """Everything an event says, as one text (reason, evidence and payload)."""
    return json.dumps(
        [event["reason"], event["evidence"], event["payload"]], sort_keys=True, default=str
    )


def event_field(event: dict[str, Any], key: str) -> Any:
    """A key of an event's `evidence`, else of its `payload`."""
    for column in ("evidence", "payload"):
        if key in (event[column] or {}):
            return event[column][key]
    return None


def review_event_of(w: World, value_id: int) -> dict[str, Any]:
    found = [
        e
        for e in w.rows(REVIEW_EVENTS_SQL)
        if e["subject_kind"] == "value" and e["subject_id"] == str(value_id)
    ]
    assert len(found) == 1, f"value {value_id}: {len(found)} review events (D29: exactly one)"
    return found[0]


def names_of(w: World, entity_id: int) -> list[dict[str, Any]]:
    with psycopg.connect(w.refdb.admin_url("stdref"), autocommit=True, row_factory=dict_row) as ref:
        return ref.execute(
            "SELECT * FROM ref.entity_name WHERE entity_id = %s AND valid_to IS NULL "
            "ORDER BY name_id",
            [entity_id],
        ).fetchall()


def ref_rows(w: World, query: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    with psycopg.connect(w.refdb.admin_url("stdref"), autocommit=True, row_factory=dict_row) as ref:
        return ref.execute(query, params).fetchall()  # type: ignore[arg-type]


def stamps_in(value: Any) -> list[datetime]:
    """Every ISO timestamp (a string that parses) inside a JSON value."""
    found: list[datetime] = []
    if isinstance(value, str):
        if ISO.fullmatch(value):
            found.append(utc(value.replace("Z", "+00:00")))
    elif isinstance(value, dict):
        for v in value.values():
            found += stamps_in(v)
    elif isinstance(value, list):
        for v in value:
            found += stamps_in(v)
    return found


def carries_argilla_time(event: dict[str, Any], response: dict[str, Any]) -> bool:
    """True when the event has the response's `inserted_at` or `updated_at`, in its evidence or
    payload, or as its own time (within a second)."""
    wanted = [utc(response["inserted_at"]), utc(response["updated_at"])]
    have = [*stamps_in(event["evidence"]), *stamps_in(event["payload"]), utc(event["at"])]
    return any(abs((h - t).total_seconds()) <= STAMP_TOLERANCE_S for h in have for t in wanted)
