"""`std run`: tier 0 over one binding, with the mapping history (20-phase-1.md P1-S06; D18, D33,
D35, X1.1).

A run streams the binding (P1-S02), then evaluates only the values that need it: values with no
current mapping, and values in `needs_review`, `ambiguous` or `unresolved` whose mapping carries a
different `ref_fingerprint`. `resolved` and `invalid` values are reused, and so are the
`needs_review` values of a split (reason `entity_split`): only a review reassigns them (P3-S06).
A decision that differs from the current one closes the current `work.value_mapping` row and
inserts the new one, with one event per value (`mapping.auto_approve` for `resolved`,
`suggestion.record` for the rest).

The fingerprint says "the reference side is the same as when this value was last decided": the
active release IDs, the newest applied alias, entity or merge event, the policy version of the
type and the code version.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Iterator
from dataclasses import asdict
from typing import Any

import clickhouse_connect
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from standard import __version__, events
from standard.bindings import confirm
from standard.config import Settings
from standard.match import recovery, tier0
from standard.values.stream import stream_binding

BATCH = 5_000  # values evaluated and written per transaction
NON_FINAL = ("needs_review", "ambiguous", "unresolved")  # step 5: re-evaluated on a new fingerprint
APPLIED_ACTIONS = ("alias", "entity", "merge")  # step 3: the action families that change the names
SYSTEM = events.Actor("std", "system")

LOCK_SQL = "SELECT pg_try_advisory_lock(hashtext('std.run'), %s::int)"
RELEASES_SQL = "SELECT release_id FROM ref.authority_release WHERE status = 'active' ORDER BY 1"
APPLIED_SQL = (
    "SELECT event_id FROM ref.applied_event WHERE event_id < %s ORDER BY event_id DESC LIMIT 1000"
)
NEWEST_SQL = (
    "SELECT max(event_id) FROM work.decision_event "
    "WHERE event_id = ANY(%s) AND split_part(action, '.', 1) = ANY(%s)"
)
POLICY_SQL = "SELECT * FROM work.match_policy WHERE entity_type = %s"
INSERT_RUN_SQL = (
    "INSERT INTO work.run (binding_id, status, tiers, ref_fingerprint) "
    "VALUES (%s, 'running', %s, %s) RETURNING run_id"
)
FINISH_SQL = (
    "UPDATE work.run SET status = %s, finished_at = now(), counts = %s, matcher_calls = %s, "
    "error = %s WHERE run_id = %s"
)
# Values to evaluate (step 5), after `value_id > last`: the keyset keeps a batch from being read
# twice when its decision did not change.
SELECT_SQL = (
    "SELECT o.value_id, o.norm_value, o.display_value, o.context, m.mapping_id, m.state, "
    "m.entity_id, m.method, m.candidates FROM work.observed_value o "
    "LEFT JOIN work.value_mapping m ON m.value_id = o.value_id AND m.valid_to IS NULL "
    "WHERE o.binding_id = %s AND o.value_id > %s AND (m.mapping_id IS NULL "
    "OR (m.state = ANY(%s) AND m.ref_fingerprint <> %s "
    "AND m.reason IS DISTINCT FROM 'entity_split')) ORDER BY o.value_id LIMIT %s"
)
TEMP_SQL = (
    "CREATE TEMP TABLE run_decisions (value_id bigint, state text, entity_id bigint, "
    "match_type text, method text, candidates jsonb, reason text, event_id bigint) ON COMMIT DROP"
)
COPY_SQL = (
    "COPY run_decisions (value_id, state, entity_id, match_type, method, candidates, reason, "
    "event_id) FROM STDIN"
)
CLOSE_SQL = (
    "UPDATE work.value_mapping m SET valid_to = now() FROM run_decisions d "
    "WHERE m.value_id = d.value_id AND m.valid_to IS NULL"
)
INSERT_MAPPING_SQL = (
    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier, "
    "candidates, reason, ref_fingerprint, event_id) "
    "SELECT value_id, state, entity_id, match_type, method, 0, candidates, reason, %s, event_id "
    "FROM run_decisions"
)
COUNTS_SQL = (
    "SELECT m.state, count(*) FROM work.value_mapping m "
    "JOIN work.observed_value o USING (value_id) "
    "WHERE o.binding_id = %s AND m.valid_to IS NULL GROUP BY m.state"
)


class RunError(Exception):
    """A run that cannot go on. The message says how to fix it (J11)."""


def parse_tiers(text: str) -> list[int]:
    """The tiers of `--tiers` ("0" or "0,1"); only tier 0 exists before Phase 2."""
    try:
        tiers = sorted({int(t) for t in text.split(",")})
    except ValueError:
        raise RunError(f"bad --tiers '{text}'. Fix: pass tier numbers, e.g. --tiers 0") from None
    for tier in tiers:
        if tier != 0:
            raise RunError(f"tier {tier} arrives in Phase 2. Fix: run with --tiers 0")
    return tiers


def fingerprint(
    ref: psycopg.Connection[Any], work: psycopg.Connection[Any], policy_version: int
) -> str:
    """Step 3. The newest applied event is found in `ref.applied_event` (newest first, in chunks),
    and its action is read from `work.decision_event` (the table has no action column)."""
    releases = [r[0] for r in ref.execute(RELEASES_SQL).fetchall()]
    newest: int | None = None
    below = 2**62
    while newest is None and (ids := [r[0] for r in ref.execute(APPLIED_SQL, [below]).fetchall()]):
        newest = work.execute(NEWEST_SQL, [ids, list(APPLIED_ACTIONS)]).fetchone()[0]  # type: ignore[index]
        below = ids[-1]
    parts = {"releases": releases, "event": newest, "policy": policy_version, "code": __version__}
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


@contextlib.contextmanager
def _source(settings: Settings, db_name: str) -> Iterator[Any]:
    """The input database for the stream (no open transaction: the stream sets its own)."""
    src = settings.sources.get(db_name.lower())
    if src is None:
        raise RunError(
            f"no input database '{db_name}' in .env. Fix: add the SRC_{db_name.upper()}_* block"
        )
    if src.kind == "postgres":
        with psycopg.connect(
            host=src.host,
            port=src.port,
            dbname=src.database,
            user=src.user,
            password=src.password.get_secret_value(),
            autocommit=True,
        ) as conn:
            yield conn
        return
    client = clickhouse_connect.get_client(
        host=src.host,
        port=src.port,
        username=src.user,
        password=src.password.get_secret_value(),
        database=src.database,
        secure=src.secure,
    )
    try:
        yield client
    finally:
        client.close()


def _decide_batch(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    binding: dict[str, Any],
    policy: dict[str, Any],
    fp: str,
    rows: list[dict[str, Any]],
) -> tuple[int, int]:
    """Decide the rows and write what changed in one transaction: (decide calls, new values)."""
    new = 0
    changed: list[tuple[Any, ...]] = []
    with work.transaction():  # the events of the batch go with its mappings
        for row in rows:
            result = tier0.decide(
                ref,
                work,
                binding=binding,
                norm_value=row["norm_value"],
                display_value=row["display_value"],
                context=row["context"],
                policy=policy,
            )
            new += row["mapping_id"] is None
            cands = [asdict(c) for c in result.candidates]
            same = (row["state"], row["entity_id"], row["method"], row["candidates"] or []) == (
                result.state,
                result.entity_id,
                result.method,
                cands,
            )
            if row["mapping_id"] is not None and same:
                continue  # ponytail: keeps its old fingerprint, so it runs again on any new one
            resolved = result.state == "resolved"
            event = events.record(
                work,
                SYSTEM,
                "mapping.auto_approve" if resolved else "suggestion.record",
                "value",
                str(row["value_id"]),
                reason=result.reason,
                payload={"state": result.state, "method": result.method},
            )
            changed.append(
                (
                    row["value_id"],
                    result.state,
                    result.entity_id,
                    "exact" if resolved else "none",
                    result.method,
                    json.dumps(cands),
                    result.reason,
                    event,
                )
            )
        if not changed:
            return len(rows), new
        work.execute(TEMP_SQL)
        with work.cursor() as cur, cur.copy(COPY_SQL) as copy:
            for r in changed:
                copy.write_row(r)
        work.execute(CLOSE_SQL)
        work.execute(INSERT_MAPPING_SQL, [fp])
    return len(rows), new


def run(settings: Settings, binding_id: int, tiers: list[int]) -> str:
    """Run tier 0 on a confirmed binding; returns the summary line."""
    with (
        psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value(), autocommit=True) as ref,
    ):
        binding = confirm.get_binding(work, binding_id)  # the binding exists and has a database
        if work.execute(LOCK_SQL, [binding_id]).fetchone() != (True,):
            raise RunError(
                f"run already active for binding {binding_id}. Fix: wait for it to finish, "
                "then run again"
            )
        # The lock is held by this connection until it closes.
        with work.cursor(row_factory=dict_row) as cur:
            policy = cur.execute(POLICY_SQL, [binding["entity_type"]]).fetchone()
        if policy is None:
            raise RunError(
                f"no match policy for type '{binding['entity_type']}'. Fix: run `std db migrate`"
            )
        fp = fingerprint(ref, work, policy["version"])
        ((run_id,),) = work.execute(INSERT_RUN_SQL, [binding_id, tiers, fp]).fetchall()
        calls = new = 0
        try:
            with _source(settings, binding["db_name"]) as source:
                stream_binding(work, source, binding_id)
            last = 0
            while True:
                with work.cursor(row_factory=dict_row) as cur:
                    rows = cur.execute(
                        SELECT_SQL, [binding_id, last, list(NON_FINAL), fp, BATCH]
                    ).fetchall()
                if not rows:
                    break
                n, added = _decide_batch(ref, work, binding, policy, fp, rows)
                calls, new, last = calls + n, new + added, rows[-1]["value_id"]
            recovered = recovery.recover(settings, ref, work, binding, policy, run_id)
            states: dict[str, int] = dict(work.execute(COUNTS_SQL, [binding_id]).fetchall())
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            work.execute(
                FINISH_SQL,
                ["failed", Jsonb({}), Jsonb({"tier0": calls}), error, run_id],
            )
            raise
        counts = {
            "distinct_values": sum(states.values()),
            "new_values": new,
            "states": states,
            "recovery_suggestions": recovered,
        }
        work.execute(FINISH_SQL, ["done", Jsonb(counts), Jsonb({"tier0": calls}), None, run_id])
    return f"binding {binding_id}: {calls} values evaluated, {new} new; {states}"
