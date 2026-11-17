"""Helpers of the P3-S04 contract tests (40-phase-3.md P3-S04, apply; D23, #17, X3.1).

The plan names the command `std release apply --source S --version V`, the event `release.activate`
(payload: the diff counts and the release ID), the table `work.release_impact_item` (P3-S03), the
Argilla dataset `std_release_impact_<type>` with the answers `accept_change` and `keep`, the events
`review.approve` and `review.reject` (one per value), the release status `superseded` and the
owner-only command `std refdata prune --source S`. It names no question, field or record layout of
the dataset, no output text, no payload key and no way to read a decision back. The surface the
tests use is the smallest one; every choice is an owner item in evidence/P3-S04/progress.md:

- `std release apply` runs after `std release diff` and `std release impact` (P3-S02, P3-S03) on
  a `validated` release. It applies the safe part, writes the touching items to Argilla and makes
  the release `active` (the previous one `superseded`). A release with no touching item needs no
  Argilla (the tests of the safe part run without it).
- The dataset has one label question whose labels are exactly `accept_change` and `keep` (found by
  its labels, not by its name, as the P2-S07 tests do) and one record per touching item; the
  record shows the item's `external_id`, the display values of the affected values and the current
  mapping, as text in its fields (the tests find a record by the `external_id` as a whole word).
- A decision is read back by running `std release apply --source S --version V` again (the plan
  names `release apply` impact decisions in P3-S07 as a command that changes mappings), then
  `std events apply` (idempotent).
- `accept_change` sets the item `accepted`, `keep` sets it `rejected` (the status values the plan
  names: open, accepted, rejected).
- The review event of a value has `subject_kind = 'value'` and `subject_id = <value_id>` (D29, as in
  P2-S07).
- `std refdata prune` follows 02 §4: `--actor-type human`, a terminal, and a confirmation typed
  exactly as the command prints it (`type exactly: <text>`); the tests type whatever it prints, so
  the text is not fixed here.

Nothing here imports `standard.*` (03 §2). Expected values are the test's own calculation from its
planted input (L2).
"""

from __future__ import annotations

import contextlib
import os
import pty
import re
import select
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from random import Random
from typing import Any

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import (
    fresh_stdref,
    load,
    load_first,
    out,
    release_row,
    write_cip_release,
)
from contract.p1_s06.p1_s06_world import NAME, source_database
from contract.p1_s13.p1_s13_world import Rest
from contract.p3_s02.p3_s02_world import CIP, diff_ok
from contract.p3_s03.p3_s03_world import (
    CIP_TITLE,
    NEW_TITLE,
    Case,
    Outcome,
    Plant,
    cip_rows,
    impact_ok,
    impact_world,
    nv,
)
from support.cli import REPO, child_env, run_std
from support.containers import HttpService, PgServer, WorkDb, write_env

T = CIP_TITLE
XI, OMICRON, OMEGA, PSI = (NEW_TITLE[w] for w in ("xi", "omicron", "omega", "psi"))
ENTITY_TYPE = "field_of_study"
DATASET = f"std_release_impact_{ENTITY_TYPE}"
ACCEPT, KEEP = "accept_change", "keep"
REVIEW_ACTIONS = ("review.approve", "review.reject")

# --------------------------------------------------------------------------- the cases

# Safe only: a concept added, a name added (the title of 02.0102 changes), a concept removed that
# no mapping points to. No value, so nothing touches.
SAFE = Case(
    "apply_safe",
    "cip",
    {"03.0102": "added", "02.0102": "changed", "02.0103": "removed"},
    {},
    add={"03.0102": OMEGA},
    rename={"02.0102": PSI},
    remove=("02.0103",),
)

# A division that moves to another parent (ISIC, P3-S02): a relation change, never touching.
PARENT = Case("apply_parent", "isic", {"05": "changed"}, {}, etype="industry")

# Both parts. 01.0102 loses its name `Craft Gamma`, which two values (two bindings) were matched by
# (touching, 2 affected values); 02.0104 is a new concept named like a value that tier 0 resolved
# to another entity (touching, 1 affected value); 03.0102 (added) and 02.0103 (removed, no mapping)
# are safe; `ctl` is a value no change reaches.
TOUCHING = Case(
    "apply_touching",
    "cip",
    {"01.0102": "changed", "02.0104": "added", "03.0102": "added", "02.0103": "removed"},
    {"01.0102": ["a1", "a2"], "02.0104": ["b"]},
    (
        Plant("a1", T["01.0102"], "01.0102", matched=T["01.0102"], binding="b1"),
        Plant("a2", T["01.0102"], "01.0102", matched=T["01.0102"], binding="b2"),
        Plant("b", XI, "01.0101"),
        Plant("ctl", nv("unrelated wood"), "01.0101", method="review", binding="b3"),
    ),
    add={"02.0104": XI, "03.0102": OMEGA},
    rename={"01.0102": OMICRON},
    remove=("02.0103",),
)
ITEM_A, ITEM_B = "01.0102", "02.0104"
AFFECTED = ("a1", "a2", "b")


# --------------------------------------------------------------------------- the CLI


def apply(env: Path, source: str, version: str) -> subprocess.CompletedProcess[str]:
    return run_std(["release", "apply", "--source", source, "--version", version], env)


def apply_ok(env: Path, source: str, version: str) -> subprocess.CompletedProcess[str]:
    """`apply` that must exit 0; checked at once so that a missing command stops the test here."""
    r = apply(env, source, version)
    assert r.returncode == 0, (
        f"`std release apply --source {source} --version {version}` exited {r.returncode}:\n"
        f"{out(r)[-2000:]}"
    )
    return r


def events_apply(env: Path) -> None:
    r = run_std(["events", "apply"], env)
    assert r.returncode == 0, f"`std events apply` exited {r.returncode}:\n{out(r)[-2000:]}"


# --------------------------------------------------------------------------- reading the databases


def rows(url: str, query: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    with psycopg.connect(url, autocommit=True) as conn:
        return conn.execute(query, params).fetchall()  # type: ignore[arg-type]


def mapping_rows(work_db: WorkDb) -> list[tuple[Any, ...]]:
    """Every `work.value_mapping` row (current and closed), all columns, in ID order."""
    return rows(work_db.admin_url(), "SELECT * FROM work.value_mapping ORDER BY mapping_id")


def activation_events(work_db: WorkDb, release_id: int) -> list[int]:
    """The `release.activate` events whose payload names the release."""
    found = rows(
        work_db.admin_url(),
        "SELECT event_id FROM work.decision_event WHERE action = 'release.activate' "
        "AND payload->>'release_id' = %s ORDER BY event_id",
        (str(release_id),),
    )
    return [int(r[0]) for r in found]


def release_status(ref_url: str, source: str, version: str) -> str:
    row = release_row(ref_url, source, version)
    assert row is not None, f"no release {source} {version}"
    return str(row["status"])


def current_names(ref_url: str, entity_id: int) -> list[dict[str, Any]]:
    """The current names (valid_to IS NULL) of an entity: text, norm text, trust, binding scope."""
    found = rows(
        ref_url,
        "SELECT name, norm_name, trusted, scope_binding_id FROM ref.entity_name "
        "WHERE entity_id = %s AND valid_to IS NULL",
        (entity_id,),
    )
    return [{"name": n, "norm_name": nn, "trusted": t, "scope": s} for n, nn, t, s in found]


def review_events(work_db: WorkDb, value_id: int) -> list[tuple[int, str]]:
    """(event_id, action) of the review.approve and review.reject events of one value."""
    found = rows(
        work_db.admin_url(),
        "SELECT event_id, action FROM work.decision_event WHERE subject_kind = 'value' "
        "AND subject_id = %s AND action = ANY(%s) ORDER BY event_id",
        (str(value_id), list(REVIEW_ACTIONS)),
    )
    return [(int(e), str(a)) for e, a in found]


def event_action(work_db: WorkDb, event_id: int) -> tuple[str, str, str]:
    """(action, subject_kind, subject_id) of an event."""
    (row,) = rows(
        work_db.admin_url(),
        "SELECT action, subject_kind, subject_id FROM work.decision_event WHERE event_id = %s",
        (event_id,),
    )
    return str(row[0]), str(row[1]), str(row[2])


def item_statuses(work_db: WorkDb, release_id: int) -> dict[str, str]:
    found = rows(
        work_db.admin_url(),
        "SELECT external_id, status FROM work.release_impact_item WHERE release_id = %s",
        (release_id,),
    )
    return {str(e): str(s) for e, s in found}


# --------------------------------------------------------------------------- Argilla


def add_argilla(env: Path, svc: HttpService) -> None:
    """Point the `.env` of the world at the session's Argilla stack."""
    keys = {
        "STD_ARGILLA_URL": svc.url,
        "STD_ARGILLA_API_KEY": svc.api_key,
        "STD_ARGILLA_WORKSPACE": svc.env["WORKSPACE"],
    }
    lines = []
    for line in env.read_text(encoding="utf-8").splitlines():
        key = line.split("=", 1)[0]
        lines.append(f"{key}={keys[key]}" if key in keys else line)
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")


def drop_dataset(rest: Rest) -> None:
    """The dataset name is fixed by the type: remove the one of an earlier test (its own data)."""
    ds = rest.dataset(DATASET)
    if ds is not None:
        rest.ok("DELETE", f"/api/v1/datasets/{ds['id']}")


def decision_question(rest: Rest) -> str:
    """The label question of the dataset: the one with the labels accept_change and keep."""
    ds_id = rest.must_dataset(DATASET)["id"]
    found = [
        name
        for name, q in rest.questions(ds_id).items()
        if q["settings"]["type"] == "label_selection"
        and {o["value"] for o in q["settings"]["options"]} == {ACCEPT, KEEP}
    ]
    assert len(found) == 1, f"{DATASET}: label questions with accept_change/keep: {found}"
    return found[0]


def field_text(record: dict[str, Any]) -> str:
    return "\n".join(str(v) for v in (record.get("fields") or {}).values())


def record_of(records: list[dict[str, Any]], external_id: str) -> dict[str, Any]:
    """The record whose fields name the `external_id` as a whole word."""
    pattern = re.compile(rf"(?<![\w.]){re.escape(external_id)}(?!\w|\.\d)")
    found = [r for r in records if pattern.search(field_text(r))]
    assert len(found) == 1, (
        f"{len(found)} records of {DATASET} name {external_id!r}; texts: "
        f"{[field_text(r)[:200] for r in records]}"
    )
    return found[0]


@dataclass
class Applied:
    out: Outcome
    rest: Rest
    before: list[tuple[Any, ...]]  # every value_mapping row just before `apply`

    def records(self) -> list[dict[str, Any]]:
        return self.rest.records(self.rest.must_dataset(DATASET)["id"])

    def decide(self, answers: dict[str, str]) -> None:
        """A reviewer answers the records (external_id -> label) through REST; then the decisions
        are read back (`release apply` again, `events apply`)."""
        reviewer = self.rest.new_user()
        question = decision_question(self.rest)
        records = self.records()
        for external_id, label in answers.items():
            record = record_of(records, external_id)
            self.rest.submit(reviewer, record["id"], {question: label}, "submitted")
        o = self.out
        apply_ok(o.env, o.source, o.version)
        events_apply(o.env)

    def new_mappings(self) -> list[tuple[int, int, int]]:
        """(mapping_id, value_id, event_id) of the value_mapping rows created after the snapshot."""
        top = max((int(r[0]) for r in self.before), default=0)
        found = rows(
            self.out.work_db.admin_url(),
            "SELECT mapping_id, value_id, event_id FROM work.value_mapping "
            "WHERE mapping_id > %s ORDER BY mapping_id",
            (top,),
        )
        return [(int(m), int(v), int(e)) for m, v, e in found]


@contextlib.contextmanager
def touching_world(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> Iterator[Applied]:
    """The TOUCHING case: both releases loaded, diffed, impact run, values planted; the snapshot of
    the mappings is taken, then `std release apply` runs (it must exit 0)."""
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    drop_dataset(rest)
    with impact_world(refdb, work_db, tmp_path, rng, TOUCHING) as o:
        assert set(o.items) == set(TOUCHING.touching), (
            f"`std release impact` made items {sorted(o.items)}, "
            f"planned {sorted(TOUCHING.touching)}"
        )
        add_argilla(o.env, svc)
        before = mapping_rows(work_db)
        assert before, "no planted mapping"
        apply_ok(o.env, o.source, o.version)
        yield Applied(o, rest, before)


# --------------------------------------------------------------------------- a source database


def plant_binding(work_db: WorkDb, entity_type: str) -> int:
    """A source_db row as `std profile run` writes it and a confirmed atomic binding of `t.v`."""
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p3-s04', 'system', 'binding.confirm', 'binding', 'p3-s04') RETURNING event_id"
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
            "VALUES (%s, 'public', 't', 'v', 'text', %s, 'atomic', '{}'::jsonb, 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], entity_type, ev[0]],
        ).fetchone()
    assert row is not None
    return int(row[0])


@contextlib.contextmanager
def source_with_values(
    o: Outcome, refdb: PgServer, src_pg: PgServer, tmp_path: Path, values: list[str]
) -> Iterator[int]:
    """A source database with `public.t(v)` holding `values`, its `SRC_*` block added to the
    world's `.env`, and a confirmed binding of `ENTITY_TYPE`. Yields the binding ID."""
    with source_database(src_pg) as db:
        extra = write_env(tmp_path / "src-env", refdb=refdb, work_db=o.work_db.name, src_pg=db)
        lines = [
            ln for ln in extra.read_text(encoding="utf-8").splitlines() if ln.startswith("SRC_")
        ]
        with o.env.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("CREATE TABLE public.t (id serial PRIMARY KEY, v text)")
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO public.t (v) VALUES (%s)", [(v,) for v in values])
        yield plant_binding(o.work_db, ENTITY_TYPE)


def current_mapping_of(work_db: WorkDb, binding_id: int) -> dict[str, dict[str, Any]]:
    """norm_value -> {state, entity_id} of the current mappings of a binding."""
    found = rows(
        work_db.admin_url(),
        "SELECT v.norm_value, m.state, m.entity_id FROM work.value_mapping m "
        "JOIN work.observed_value v USING (value_id) WHERE v.binding_id = %s "
        "AND m.valid_to IS NULL",
        (binding_id,),
    )
    return {str(n): {"state": s, "entity_id": e} for n, s, e in found}


# --------------------------------------------------------------------------- the prune world

PRUNE_V = ("2020-s04a", "2020-s04b", "2020-s04c")  # v0 (older), v1 (previous), v2 (active)
OWNER_TIMEOUT_S = 600
TYPE_EXACTLY = re.compile(r"type exactly: (.*?)\r?\n")


@dataclass
class Folders:
    env: Path
    ref_url: str
    data_dir: Path

    def folder(self, version: str) -> Path:
        return self.data_dir / "releases" / CIP / version

    def exists(self, version: str) -> bool:
        return self.folder(version).is_dir()


@contextlib.contextmanager
def three_releases(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> Iterator[Folders]:
    """Three CIP releases of safe changes only, each loaded, diffed, impacted and applied through
    the CLI: v0 (loaded first, ends `superseded`), v1 (`superseded`, the previous one) and v2
    (`active`)."""
    data_dir = tmp_path / "data"
    v0, v1, v2 = PRUNE_V
    write_cip_release(data_dir, v0, cip_rows({}, {}, []))
    write_cip_release(data_dir, v1, cip_rows({"02.0104": XI}, {}, []))
    write_cip_release(data_dir, v2, cip_rows({"02.0104": XI, "03.0102": OMEGA}, {}, []))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, CIP, v0)
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n{out(seeded)}"
        )
        for version in (v1, v2):
            loaded = load(env, CIP, version)
            assert loaded.returncode == 0, f"load {version}:\n{out(loaded)[-2000:]}"
            assert release_status(ref_url, CIP, version) == "validated"
            diff_ok(env, CIP, version)
            impact_ok(env, CIP, version)
            apply_ok(env, CIP, version)
        yield Folders(env, ref_url, data_dir)


def prune_args(source: str) -> list[str]:
    return ["refdata", "prune", "--source", source, "--actor-type", "human"]


def prune_under_terminal(env: Path, source: str, *, confirm: bool) -> tuple[int, str]:
    """Run `std refdata prune` under a pseudo-terminal. When it prints `type exactly: <text>`, type
    `<text>` (confirm) or `no` (decline) once. Returns (exit code, everything it printed)."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *prune_args(source)],
        cwd=env.parent,
        env=child_env(),
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    buf = b""
    typed = False
    deadline = time.monotonic() + OWNER_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
                if not typed:
                    shown = TYPE_EXACTLY.findall(buf.decode("utf-8", "replace"))
                    if shown:
                        os.write(master, ((shown[0] if confirm else "no") + "\n").encode())
                        typed = True
            elif proc.poll() is not None:
                break
        else:
            proc.kill()
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    return code, buf.decode("utf-8", "replace")
