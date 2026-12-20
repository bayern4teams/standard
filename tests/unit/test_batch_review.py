"""P3-S12: batch and wizard owner confirms (`std bindings confirm-batch|review`).

Spec: docs/implementation/local/OPS-UX-2026-12-19-spec.md, decision-log draft row #302.
Suggested bindings come from the real pipeline (a fresh source database on the session `src_pg`,
`std profile run` + `std bindings suggest` — the p1_s03 world pattern, in a unit test so the
locked contract files stay untouched). Owner-only legs run under a real pseudo-terminal; the
gate itself is proven by running the same commands WITHOUT a terminal.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import os
import select
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from support.cli import REPO, child_env, run_std
from support.containers import GPU_KEYS, PgServer, WorkDb, write_env

SRC_NAME = "testpg"
OWNER_TIMEOUT_S = 600
TYPE_EXACTLY = "type exactly:"
PROMPT = "> "
BATCH_COLS = ("name", "city", "company", "title")


# --------------------------------------------------------------------------- the fixture world


@contextlib.contextmanager
def fresh_pg_src(src_pg: PgServer) -> Iterator[PgServer]:
    name = f"p3s12_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
    try:
        yield dataclasses.replace(src_pg, database=name)
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


def build_source(src: PgServer) -> None:
    """One small people table with the four suggested text columns and seeded values."""
    cols = ", ".join(BATCH_COLS)
    parts = []
    for i in range(30):
        city = "NULL" if i % 7 == 0 else f"'city {i}'"
        parts.append(f"('name {i}', {city}, 'company {i % 5}', 'title {i}')")
    stmts = [
        "CREATE TABLE public.people (" + ", ".join(f"{c} text" for c in BATCH_COLS) + ")",  # noqa: S608
        f"INSERT INTO public.people ({cols}) VALUES " + ", ".join(parts),  # noqa: S608
    ]
    with psycopg.connect(src.admin_url(src.database), autocommit=True) as conn:
        for stmt in stmts:
            conn.execute(stmt)


@dataclasses.dataclass
class S12World:
    env: Path
    work: WorkDb
    ids: dict[str, int]  # column -> binding_id (all 'suggested' at setup)

    def admin(self) -> str:
        return self.work.admin_url()

    def ref_url(self) -> str:
        for line in self.env.read_text(encoding="utf-8").splitlines():
            if line.startswith("STD_REF_URL="):
                return line[len("STD_REF_URL=") :]
        raise AssertionError("no STD_REF_URL in the test .env")

    def known_types(self) -> list[str]:
        with psycopg.connect(self.ref_url(), autocommit=True) as conn:
            return [r[0] for r in conn.execute("SELECT code FROM ref.entity_type ORDER BY 1")]


@pytest.fixture
def s12(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path) -> S12World:
    """A fresh source with a profiled, suggested people table on the test's work database."""
    with fresh_pg_src(src_pg) as src:
        build_source(src)
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name, src_pg=src)
        lines = env.read_text(encoding="utf-8").splitlines()
        # the owner's model endpoints are never used by accident (the world's rule)
        keep = [ln for ln in lines if ln.partition("=")[0] not in GPU_KEYS]
        env.write_text("\n".join(keep + [f"{k}=" for k in GPU_KEYS]) + "\n", encoding="utf-8")
        r = run_std(["profile", "run", "--db", SRC_NAME], env)
        assert r.returncode == 0, r.stdout + r.stderr
        r = run_std(["bindings", "suggest", "--db", SRC_NAME], env)
        assert r.returncode == 0, r.stdout + r.stderr
        with psycopg.connect(work_db.admin_url(), autocommit=True, row_factory=dict_row) as conn:
            rows = conn.execute(
                "SELECT binding_id, column_name, entity_type, value_format, delimiter, status"
                " FROM work.source_binding WHERE table_name = 'people'"
            ).fetchall()
        found = {r["column_name"]: r for r in rows}
        for col in BATCH_COLS:
            assert col in found, f"no suggested binding for people.{col}: {sorted(found)}"
            assert found[col]["status"] == "suggested"
        return S12World(env, work_db, {col: int(found[col]["binding_id"]) for col in BATCH_COLS})


def binding_row(world: S12World, column: str) -> dict[str, Any]:
    with psycopg.connect(world.admin(), autocommit=True, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT status, entity_type, value_format, delimiter, event_id"
            " FROM work.source_binding WHERE binding_id = %s",
            [world.ids[column]],
        ).fetchone()
    assert row is not None
    return row


def events(world: S12World, action: str) -> list[dict[str, Any]]:
    with psycopg.connect(world.admin(), autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT actor, actor_type, action, subject_kind, subject_id, reason, evidence, payload"
            " FROM work.decision_event WHERE action = %s ORDER BY event_id",
            [action],
        ).fetchall()


# --------------------------------------------------------------------------- pty driver


def pty_std(args: list[str], cwd: Path, answers: list[str]) -> tuple[int, str]:
    """Run `std <args>` under a real pseudo-terminal and answer its prompts one by one: answer
    `i` is typed when the prompt `> ` (or the challenge line) has appeared for the (i+1)-th
    time. Returns (exit code, the whole transcript)."""
    import pty

    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=cwd,
        env=child_env(),
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    buf = b""
    pending = list(answers)
    prompts_seen = 0
    deadline = time.monotonic() + OWNER_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
                while pending and buf.decode("utf-8", "replace").count(PROMPT) > prompts_seen:
                    prompts_seen += 1
                    os.write(master, (pending.pop(0) + "\n").encode())
            elif proc.poll() is not None and not pending:
                break
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    if pending:
        text = buf.decode("utf-8", "replace")
        raise AssertionError(f"these answers were never asked: {pending}\ntail:\n{text[-3000:]}")
    return code, buf.decode("utf-8", "replace")


def confirm_args(binding_id: int, entity_type: str, fmt: str) -> list[str]:
    return [
        "bindings",
        "confirm",
        "--binding",
        str(binding_id),
        "--type",
        entity_type,
        "--format",
        fmt,
        "--actor",
        "owner",
        "--actor-type",
        "human",
    ]


def write_manifest(tmp_path: Path, items: list[dict[str, Any]]) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    return path


def batch_args(file: Path) -> list[str]:
    return [
        "bindings",
        "confirm-batch",
        "--file",
        str(file),
        "--actor",
        "owner",
        "--actor-type",
        "human",
    ]


# --------------------------------------------------------------------------- batch


def test_confirm_batch_one_typed_challenge_confirms_every_item(
    s12: S12World, tmp_path: Path
) -> None:
    one = s12.known_types()[0]
    items = [
        {"binding_id": s12.ids["city"], "entity_type": one, "format": "atomic"},
        {"binding_id": s12.ids["company"], "entity_type": one, "format": "atomic"},
    ]
    file = write_manifest(tmp_path, items)
    sha = hashlib.sha256(file.read_bytes()).hexdigest()
    expected = f"confirm batch {sha[:12]} 2"
    code, transcript = pty_std(batch_args(file), s12.env.parent, [expected])
    assert code == 0, transcript[-3000:]
    assert expected in transcript
    for column in ("city", "company"):
        assert binding_row(s12, column)["status"] == "confirmed", column
    assert "testpg.public.people.city" in transcript  # the full table was printed
    evs = events(s12, "binding.confirm")
    assert {e["subject_id"] for e in evs} == {str(s12.ids["city"]), str(s12.ids["company"])}
    assert all(e["actor_type"] == "human" and e["actor"] == "owner" for e in evs)


def test_confirm_batch_challenge_mismatch_changes_nothing(s12: S12World, tmp_path: Path) -> None:
    items = [
        {"binding_id": s12.ids["city"], "entity_type": s12.known_types()[0], "format": "atomic"}
    ]
    file = write_manifest(tmp_path, items)
    code, transcript = pty_std(batch_args(file), s12.env.parent, ["wrong text"])
    assert code == 1
    assert "not confirmed" in transcript
    assert binding_row(s12, "city")["status"] == "suggested"
    assert events(s12, "binding.confirm") == []


def test_confirm_batch_bad_item_aborts_the_whole_batch(s12: S12World, tmp_path: Path) -> None:
    with psycopg.connect(s12.admin(), autocommit=True) as conn:
        row = conn.execute("SELECT max(binding_id) + 1000 FROM work.source_binding").fetchone()
    assert row is not None
    missing = int(row[0])
    one = s12.known_types()[0]
    items = [
        {"binding_id": s12.ids["city"], "entity_type": one, "format": "atomic"},
        {"binding_id": missing, "entity_type": one, "format": "atomic"},
    ]
    file = write_manifest(tmp_path, items)
    code, transcript = pty_std(batch_args(file), s12.env.parent, [])
    assert code == 1
    assert str(missing) in transcript  # the problem item is named
    assert binding_row(s12, "city")["status"] == "suggested"  # 0 rows changed
    assert events(s12, "binding.confirm") == []


def test_confirm_batch_unknown_type_aborts_without_typing(s12: S12World, tmp_path: Path) -> None:
    items = [{"binding_id": s12.ids["city"], "entity_type": "not_a_type", "format": "atomic"}]
    file = write_manifest(tmp_path, items)
    code, transcript = pty_std(batch_args(file), s12.env.parent, [])
    assert code == 1
    assert "not_a_type" in transcript
    assert binding_row(s12, "city")["status"] == "suggested"


def test_confirm_batch_duplicate_ids_refuse(s12: S12World, tmp_path: Path) -> None:
    one = {"binding_id": s12.ids["city"], "entity_type": s12.known_types()[0], "format": "atomic"}
    file = write_manifest(tmp_path, [one, dict(one)])
    code, transcript = pty_std(batch_args(file), s12.env.parent, [])
    assert code == 1
    assert "duplicate" in transcript.lower()
    assert binding_row(s12, "city")["status"] == "suggested"


def test_confirm_batch_bad_format_vocab_refuses(s12: S12World, tmp_path: Path) -> None:
    items = [
        {"binding_id": s12.ids["city"], "entity_type": s12.known_types()[0], "format": "sqoop"}
    ]
    file = write_manifest(tmp_path, items)
    code, transcript = pty_std(batch_args(file), s12.env.parent, [])
    assert code == 1
    assert "sqoop" in transcript
    assert binding_row(s12, "city")["status"] == "suggested"


def test_confirm_batch_without_a_terminal_is_owner_only(s12: S12World, tmp_path: Path) -> None:
    items = [
        {"binding_id": s12.ids["city"], "entity_type": s12.known_types()[0], "format": "atomic"}
    ]
    file = write_manifest(tmp_path, items)
    result = run_std(batch_args(file), s12.env)
    assert result.returncode == 3
    assert "owner-only" in (result.stdout + result.stderr)


def test_batch_events_are_the_single_confirm_events_byte_equal(
    s12: S12World, tmp_path: Path
) -> None:
    one = s12.known_types()[0]
    code, transcript = pty_std(
        confirm_args(s12.ids["name"], one, "atomic"),
        s12.env.parent,
        [f"confirm binding {s12.ids['name']} {one} atomic"],
    )
    assert code == 0, transcript[-2000:]
    single = events(s12, "binding.confirm")[0]
    file = write_manifest(
        tmp_path, [{"binding_id": s12.ids["city"], "entity_type": one, "format": "atomic"}]
    )
    sha = hashlib.sha256(file.read_bytes()).hexdigest()
    code, transcript = pty_std(batch_args(file), s12.env.parent, [f"confirm batch {sha[:12]} 1"])
    assert code == 0, transcript[-3000:]
    batched = [e for e in events(s12, "binding.confirm") if e["subject_id"] != single["subject_id"]]
    assert len(batched) == 1
    assert batched[0]["payload"] == single["payload"]
    assert batched[0]["evidence"] == single["evidence"]
    assert (batched[0]["action"], batched[0]["actor_type"], batched[0]["actor"]) == (
        single["action"],
        single["actor_type"],
        single["actor"],
    )


# --------------------------------------------------------------------------- wizard


def review_args(extra: list[str]) -> list[str]:
    return ["bindings", "review", "--all", "--actor", "owner", "--actor-type", "human", *extra]


def test_review_wizard_walks_items_and_applies_each_keystroke(s12: S12World) -> None:
    one = s12.known_types()[0]
    # the wizard walks `ORDER BY b.binding_id` (the `list` order): pin steps/assertions to it
    order = [c for c, _ in sorted(s12.ids.items(), key=lambda kv: kv[1])]
    first_type = binding_row(s12, order[0])["entity_type"]
    assert first_type, "the walk needs a suggested type for the first item (`y`)"
    steps = [
        "y",  # item 1: confirm the suggested type
        one,  # item 2: confirm with a typed type
        "r wrong column",  # item 3: reject with a reason
        "",  # item 4: skip
    ]
    code, transcript = pty_std(review_args([]), s12.env.parent, steps)
    assert code == 0, transcript[-4000:]
    assert binding_row(s12, order[0])["status"] == "confirmed"
    assert binding_row(s12, order[0])["entity_type"] == first_type
    assert binding_row(s12, order[1])["status"] == "confirmed"
    assert binding_row(s12, order[1])["entity_type"] == one
    assert binding_row(s12, order[2])["status"] == "rejected"
    assert binding_row(s12, order[3])["status"] == "suggested"
    assert "2 confirmed, 1 rejected, 1 skipped, 0 not walked" in transcript
    assert events(s12, "binding.reject")[0]["reason"] == "wrong column"
    assert {e["subject_id"] for e in events(s12, "binding.confirm")} == {
        str(s12.ids[order[0]]),
        str(s12.ids[order[1]]),
    }


def test_review_wizard_quit_keeps_applied_decisions(s12: S12World) -> None:
    one = s12.known_types()[0]
    code, transcript = pty_std(review_args([]), s12.env.parent, [one, "q"])
    assert code == 0, transcript[-4000:]
    statuses = {col: binding_row(s12, col)["status"] for col in BATCH_COLS}
    assert sum(1 for c in BATCH_COLS if statuses[c] == "confirmed") == 1
    assert sum(1 for c in BATCH_COLS if statuses[c] == "suggested") == 3


def test_review_wizard_bad_input_reprompts_same_item(s12: S12World) -> None:
    with psycopg.connect(s12.admin(), autocommit=True) as conn:
        conn.execute(
            "UPDATE work.source_binding SET entity_type = NULL WHERE table_name = 'people'"
        )
    steps = [
        "y",  # suggested type is NULL on the first row: refused, asked again
        "not_a_type",  # unknown type: refused, asked again
        s12.known_types()[0],  # finally confirmed
        "q",
    ]
    code, transcript = pty_std(review_args([]), s12.env.parent, steps)
    assert code == 0, transcript[-4000:]
    assert "no suggested type" in transcript and "unknown entity type" in transcript
    confirmed = [c for c in BATCH_COLS if binding_row(s12, c)["status"] == "confirmed"]
    assert len(confirmed) == 1
    assert events(s12, "binding.confirm")[0]["subject_id"] == str(s12.ids[confirmed[0]])


def test_review_wizard_shows_the_profile_stats(s12: S12World) -> None:
    with psycopg.connect(s12.admin(), autocommit=True, row_factory=dict_row) as conn:
        stats = conn.execute(
            "SELECT p.distinct_count, p.null_count, p.row_count, p.length_p50, p.length_p95"
            " FROM work.profile_column p JOIN work.profile_run r USING (run_id)"
            " WHERE r.status = 'done' AND p.table_name = 'people' AND p.column_name = 'city'"
            " ORDER BY r.run_id DESC LIMIT 1"
        ).fetchone()
    assert stats is not None
    one = s12.known_types()[0]
    code, transcript = pty_std(review_args([]), s12.env.parent, [one, "q"])
    assert code == 0, transcript[-4000:]
    assert f"distinct={stats['distinct_count']}" in transcript
    assert f"p50={stats['length_p50']}" in transcript
    assert f"p95={stats['length_p95']}" in transcript


def test_review_wizard_delimited_answer_keeps_the_delimiter(s12: S12World) -> None:
    one = s12.known_types()[0]
    code, transcript = pty_std(review_args([]), s12.env.parent, [f"{one} delimited:|", "q"])
    assert code == 0, transcript[-4000:]
    confirmed = [c for c in BATCH_COLS if binding_row(s12, c)["status"] == "confirmed"]
    assert len(confirmed) == 1
    row = binding_row(s12, confirmed[0])
    assert row["entity_type"] == one and row["value_format"] == "delimited"
    assert row["delimiter"] == "|"
    ev = events(s12, "binding.confirm")[0]
    assert ev["payload"] == {
        "entity_type": one,
        "value_format": "delimited",
        "delimiter": "|",
    }


def test_review_wizard_without_a_terminal_is_owner_only(s12: S12World) -> None:
    result = run_std(review_args([]), s12.env)
    assert result.returncode == 3
    assert "owner-only" in (result.stdout + result.stderr)


def test_review_wizard_db_filter_walks_that_database(s12: S12World) -> None:
    code, transcript = pty_std(
        ["bindings", "review", "--db", SRC_NAME, "--actor", "owner", "--actor-type", "human"],
        s12.env.parent,
        ["q"],
    )
    assert code == 0, transcript[-2000:]
    assert "people" in transcript
