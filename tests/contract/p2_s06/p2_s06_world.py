"""Helpers of the P2-S06 contract tests, tier 3 only (30-phase-2.md P2-S06).

Scope (owner, 2026-11-15): the decision model, the embedder and the reranker are not available, so
tier 2 (T01) is not written. Tier 3 has T02 to T06. T03, T05 and T06 need no model and run in the
cloud mode. T02 and T04 carry the `gpu` marker of the plan and fail with the 03 §5 message when
their endpoint is down (the mechanism of P2-S02); they never skip.

The plan names `match/tier3.py`, `std run --phase tier3`, the four tools, `STD_LOG_PROMPTS=1`, the
tool log and the request log. It names no function, no result shape and no log format. The surface
the tests use is the smallest one (each choice is a question to the lead, see progress.md):

- `call_tool(ref, client, name, arguments) -> dict` in `standard.match.tier3`: `ref` is a psycopg
  connection to stdref, `client` a `standard.models.client.ModelClient`, `name` one of
  `search_reference`, `get_entity`, `get_parents`, `get_children`, `arguments` the dict the model
  sends. It returns `{"result": ...}` or, for an unknown tool or bad arguments,
  `{"error": "<text>"}`, and never raises for them. A result is JSON-serializable.
  `search_reference`, `get_parents` and `get_children` give a list of dicts that each have
  `entity_id`; `get_entity` gives a dict with `entity_id`.
  `get_children` caps `limit` at 50 (default 50), `search_reference` at 20.
- Direction of the relation: `ref.entity_relation(subject_id=child, 'parent', object_id=parent)`,
  as `refdata/seed.py` writes it.
- `std run --binding ID --phase tier3|tier2` (P2-S08 gives the options; P2-S06 names the phases).
  The family refusal prints "tier 3 must use a different model family than tier 2 (D26)" and exits
  with a non-zero code. Policy keys are `work.match_policy_version.tier2_model/tier3_model`.
  #294 owner 2026-12-03: registry gate disabled, see decision-log — the tier-3 path no longer
  consults `work.model` (the model_key check and the served_name lookup are commented out), so a
  policy model needs no row and `STD_LLM_MODEL` comes straight from `.env`; the family rule still
  guards models that ARE registered, and `std model register` and its table stay.
- Evidence of a tier-3 suggestion: `evidence["transcript"]` is a list of
  `{"tool": str, "arguments": dict, "result": ...}` (calls and results as IDs).
- Logs on stderr of `std run`, one JSON object per line: `{"event": "tool_call", "value_id": int,
  "tool": str, "arguments": dict}` for each tool call executed, and, only with `STD_LOG_PROMPTS=1`,
  `{"event": "request", "phase": "tier2"|"tier3", "value_id": int, "prompt": str}` with all message
  texts of the request joined.
- The tier-3 input is read, as for tier 1, from `work.value_mapping` (current row, state not
  final) and `work.candidate_set` for the current `ref_fingerprint`
  (`standard.match.pipeline.fingerprint(ref, work, policy_version)`).

Nothing here imports `standard.*` at module level (03 §2).
"""

from __future__ import annotations

import contextlib
import json
import os
import pty
import re
import select
import socket
import subprocess
import sys
import sysconfig
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
import pytest
from support.cli import REPO, child_env
from support.containers import IMAGES, LABELS, MEM_LIMIT, PgServer, WorkDb, _ryuk, repo_env
from support.evidence import record_fact, register_secret

ROLES = ("embed", "rerank", "decision", "llm")
# 03 §5, the message of a GPU test whose endpoint is down or not configured.
ENDPOINT_DOWN = (
    "GPU endpoint {role} unreachable or not configured; owner must start the {role} model "
    "(90-owner-actions.md §5)"
)
CLOSED_PORT_URL = "http://127.0.0.1:9"  # nothing listens on the discard port
ACTOR = "test-owner"
OWNER_TIMEOUT_S = 600
# #294 owner 2026-12-03: registry gate disabled, see decision-log — the tests never answer a
# typed confirmation; EOT (Ctrl-D) closes stdin at the terminal so a command that still asks
# fails at input() instead of hanging. TYPE_EXACTLY stays as the wire text of the disabled gate.
EOT = b"\x04"
TYPE_EXACTLY = re.compile(r"type exactly: (.*?)\r?\n")
FAMILY_REFUSAL = "tier 3 must use a different model family than tier 2 (D26)"
CAP_CHILDREN = 50  # get_children cap, 30-phase-2.md P2-S06
N_CHILDREN = 60  # more than the cap
SOCKET_NAME = ".s.PGSQL.5432"
CONTAINER_HOME = "/home/std"
CONTAINER_TIMEOUT_S = 600


# --------------------------------------------------------------------------- models and clients


def model_server(answer: Callable[[str, str, Any], tuple[int, Any]]) -> Any:
    """The real HTTP server of P2-S02 (`tests/unit/model_server.py`): it records every request."""
    sys.path.insert(0, str(Path(__file__).parents[2] / "unit"))
    from model_server import ModelServer

    return ModelServer(answer)


def embed_client(folder: Path, url: str) -> Any:
    """A `ModelClient` whose embedder is at `url`. Built in `folder` (no `.env` there), so the
    owner's file is never read."""
    from standard.config import Settings
    from standard.models.client import ModelClient

    with contextlib.chdir(folder):
        return ModelClient(
            Settings(
                std_admin_url="x://x",
                std_ref_url="x://x",
                std_work_url="x://x",
                std_embed_url=url,
                std_embed_model="p2s06-embed",
            )
        )


def gpu_client(role: str) -> Any:
    """The 03 §5 check of the endpoint of `role`: the keys must be set and `/health` must answer."""
    from standard.config import Settings
    from standard.models.client import ModelClient

    owner = repo_env()
    if not owner.get(f"STD_{role.upper()}_URL") or not owner.get(f"STD_{role.upper()}_MODEL"):
        pytest.fail(ENDPOINT_DOWN.format(role=role), pytrace=False)
    register_secret(owner.get("STD_GPU_API_KEY", ""))
    keys = {
        k.lower(): v
        for k, v in owner.items()
        if k.startswith("STD_") and k.split("_")[1] in {"GPU", *(r.upper() for r in ROLES)}
    }
    client = ModelClient(
        Settings(std_admin_url="x://x", std_ref_url="x://x", std_work_url="x://x", **keys)
    )
    if not client.health(role):
        pytest.fail(ENDPOINT_DOWN.format(role=role), pytrace=False)
    record_fact("gpu_models", role, client.models(role))  # 03 §5: the model IDs go to the evidence
    return client


def served_model(role: str) -> str:
    return repo_env().get(f"STD_{role.upper()}_MODEL", "")


def set_env(env: Path, **values: str) -> None:
    """Set or replace keys of a `.env` written by `write_env` (the mode 600 stays)."""
    lines = [ln for ln in env.read_text(encoding="utf-8").splitlines() if ln]
    keys = {ln.partition("=")[0] for ln in lines}
    lines = [
        f"{ln.partition('=')[0]}={values[ln.partition('=')[0]]}"
        if ln.partition("=")[0] in values
        else ln
        for ln in lines
    ]
    lines += [f"{k}={v}" for k, v in values.items() if k not in keys]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")


def register_args(key: str, role: str, family: str) -> list[str]:
    return [
        "model", "register", "--key", key, "--role", role, "--family", family,
        "--served-name", key, "--licence", "MIT", "--actor", ACTOR, "--actor-type", "human",
    ]  # fmt: skip


def owner_run(env: Path, args: list[str]) -> tuple[int, str]:
    """Run `std <args>` under a pseudo-terminal (an owner-only command, 02 §4) and type nothing:
    while the command lives, its terminal gets EOT (#294 owner 2026-12-03: registry gate
    disabled, see decision-log — `std model register` must NOT ask; a command that still asks
    fails visibly on EOF). Returns (exit code, everything it printed)."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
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
    deadline = time.monotonic() + OWNER_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
            if proc.poll() is None:
                try:
                    os.write(master, EOT)  # never type a confirmation back (#294)
                except OSError:  # the command closed the terminal: it is exiting
                    break
        else:
            proc.kill()
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    return code, buf.decode("utf-8", "replace")


def register(env: Path, key: str, role: str, family: str) -> None:
    """`std model register` without any typed confirmation (#294 owner 2026-12-03: registry gate
    disabled, see decision-log — the command inserts the row and records the event directly)."""
    code, printed = owner_run(env, register_args(key, role, family))
    assert code == 0, f"`std model register {key}` exited {code}:\n{printed[-2000:]}"


# --------------------------------------------------------------------------- work-state planting


def plant_binding(work: WorkDb, names: list[str], entity_type: str = "organization") -> list[int]:
    """One confirmed binding with one observed value per name; returns [binding_id, *value_ids]."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p2-s06', 'system', 'binding.confirm', 'run', 'p2-s06') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('p2s06', 'postgres', "
            "'P2S06') RETURNING db_id"
        ).fetchone()
        assert ev is not None and db is not None
        binding = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, status, event_id) "
            "VALUES (%s, 'public', 't', 'c', 'text', %s, 'confirmed', %s) RETURNING binding_id",
            [db[0], entity_type, ev[0]],
        ).fetchone()
        assert binding is not None
        ids = [int(binding[0])]
        for name in names:
            row = conn.execute(
                "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                "display_value, occurrences) VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
                [binding[0], name, name],
            ).fetchone()
            assert row is not None
            ids.append(int(row[0]))
        return ids


def add_policy(
    work: WorkDb,
    version: int,
    *,
    tier2: str | None,
    tier3: str | None,
    tiers: list[int],
    entity_type: str = "organization",
) -> None:
    """A new current policy version of the type (the table is append-only)."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p2-s06', 'system', 'policy.change', 'policy', %s) RETURNING event_id",
            [entity_type],
        ).fetchone()
        assert ev is not None
        conn.execute(
            "INSERT INTO work.match_policy_version (entity_type, version, error_target, "
            "audit_rate, k, tier2_model, tier3_model, enabled_tiers, tier0_paused, event_id, "
            "tier3_band_low, tier3_band_high) VALUES (%s, %s, 0.01, 0.05, 4, %s, %s, %s, false, "
            "%s, 0.35, 0.875)",
            [entity_type, version, tier2, tier3, tiers, ev[0]],
        )


def scalar(work: WorkDb, sql: str, *args: Any) -> Any:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        row = conn.execute(sql, list(args)).fetchone()
    assert row is not None
    return row[0]


# --------------------------------------------------------------------------- stdref planting


@dataclass
class Planted:
    name: str
    org: int  # an organization with one trusted name and the country DE
    parent: int  # its parent; the parent has `org` and N_CHILDREN more children
    children: list[int] = field(default_factory=list)

    @property
    def ids(self) -> list[int]:
        return [self.org, self.parent, *self.children]


@contextlib.contextmanager
def planted(refdb: PgServer) -> Iterator[Planted]:
    """Committed organization entities with negative IDs (the sequence is never touched), removed
    at the end: one with a name, one parent and 61 children of that parent."""
    tag = uuid.uuid4().hex[:12]
    base = -(50_000_000 + int(tag[:6], 16) * 1000)
    p = Planted(f"zz p2s06 {tag}", base - 1, base - 2, [base - 10 - i for i in range(N_CHILDREN)])
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as c:
        try:
            c.execute(
                "INSERT INTO ref.entity (entity_id, entity_type, status, version, "
                "created_event_id) SELECT i, 'organization', 'active', 1, 0 "
                "FROM unnest(%s::bigint[]) AS i",
                [p.ids],
            )
            c.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
                "source_kind, trusted) VALUES (%s, 'organization', %s, %s, 'alias', 'p2s06', true)",
                [p.org, p.name, p.name],
            )
            c.execute(
                "INSERT INTO ref.entity_attribute (entity_id, key, value) VALUES (%s, 'country', "
                "'DE')",
                [p.org],
            )
            c.execute(
                "INSERT INTO ref.entity_relation (subject_id, relation_type, object_id, event_id) "
                "SELECT i, 'parent', %s, 0 FROM unnest(%s::bigint[]) AS i",
                [p.parent, [p.org, *p.children]],
            )
            yield p
        finally:
            drop_planted(c, p.ids)


DROP_SQL = (
    "DELETE FROM ref.entity_relation WHERE subject_id = ANY(%(ids)s) OR object_id = ANY(%(ids)s)",
    "DELETE FROM ref.entity_attribute WHERE entity_id = ANY(%(ids)s)",
    "DELETE FROM ref.entity_name WHERE entity_id = ANY(%(ids)s)",
    "DELETE FROM ref.entity WHERE entity_id = ANY(%(ids)s)",
)


def drop_planted(conn: psycopg.Connection[Any], ids: list[int]) -> None:
    for statement in DROP_SQL:
        conn.execute(statement, {"ids": ids})


# --------------------------------------------------------------------------- T06: no network

# Runs inside the container: argv[1] the site-packages of the venv, argv[2] the folder of the
# socket, argv[3] the tool calls as JSON. The password is in PGPASSWORD.
OFFLINE_PROGRAM = (
    "import json, os, site, socket, sys\n"
    "site.addsitedir(sys.argv[1])\n"
    "try:\n"
    "    socket.create_connection(('1.1.1.1', 53), timeout=5).close()\n"
    "    print('NETWORK=up')\n"
    "except OSError as exc:\n"
    "    print(f'NETWORK=none ({type(exc).__name__})')\n"
    "import psycopg\n"
    "from standard.config import Settings\n"
    "from standard.match.tier3 import call_tool\n"
    "from standard.models.client import ModelClient\n"
    "client = ModelClient(Settings(std_admin_url='x://x', std_ref_url='x://x', "
    "std_work_url='x://x', std_embed_url='http://127.0.0.1:9', std_embed_model='m'))\n"
    "ref = psycopg.connect(host=sys.argv[2], dbname='stdref', user='std_app', "
    "password=os.environ['PGPASSWORD'], autocommit=True)\n"
    "calls = json.loads(sys.argv[3])\n"
    "out = [call_tool(ref, client, c['name'], c['arguments']) for c in calls]\n"
    "print('RESULTS=' + json.dumps(out, sort_keys=True))\n"
)


def _shutdown(sock: socket.socket) -> bool:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:  # the peer has already closed it
        return False
    return True


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:  # a closed connection ends the copy
        return
    finally:
        _shutdown(src)
        _shutdown(dst)


class SocketForward:
    """A local Unix socket in `folder` that forwards each connection to the refdb TCP port, so a
    container without a network reaches refdb through a mounted socket (T06)."""

    def __init__(self, folder: Path, host: str, port: int) -> None:
        self.path = folder / SOCKET_NAME
        assert len(str(self.path)) < 100, f"socket path too long: {self.path}"
        self.target = (host, port)
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.path))
        self.path.chmod(0o777)
        self.server.listen()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            up = socket.create_connection(self.target)
            for a, b in ((conn, up), (up, conn)):
                threading.Thread(target=_pipe, args=(a, b), daemon=True).start()

    def close(self) -> None:
        self.server.close()


def _mounts(paths: list[Path]) -> list[str]:
    resolved = sorted({p.resolve() for p in paths})
    return [str(p) for p in resolved if not any(q != p and p.is_relative_to(q) for q in resolved)]


def run_offline(
    refdb: PgServer, folder: Path, calls: list[Any], program: str = OFFLINE_PROGRAM
) -> tuple[int, str, str]:
    """(exit code, logs, network mode) of OFFLINE_PROGRAM in a pinned container with
    `--network none`, label std.test=1 and a memory limit (03 §3), removed afterwards. The test's
    interpreter, its venv and the repository are mounted read-only (no pinned image has Python);
    `folder` holds the socket and is the only writable mount."""
    from testcontainers.core.container import DockerContainer

    interpreter = Path(os.path.realpath(sys.executable))
    base = Path(sys.base_prefix).resolve()
    purelib = Path(sysconfig.get_paths()["purelib"])
    image, digest = IMAGES["src_pg"]
    _ryuk()
    c = DockerContainer(f"{image}@{digest}")
    for path in _mounts([base, Path(sys.prefix), REPO]):
        c.with_volume_mapping(path, path, "ro")
    c.with_volume_mapping(str(folder), str(folder), "rw")
    c.with_tmpfs_mount(CONTAINER_HOME, "size=16m")
    c.with_env("HOME", CONTAINER_HOME)
    c.with_env("PGPASSWORD", refdb.app_password)
    c.with_command(["-c", program, str(purelib), str(folder), json.dumps(calls)])
    c.with_kwargs(
        labels=dict(LABELS),
        mem_limit=MEM_LIMIT["src_pg"],
        network_mode="none",
        entrypoint=[str(interpreter)],
        user=f"{os.getuid()}:{os.getgid()}",
        working_dir=str(folder),
        cap_drop=["ALL"],
    )
    try:
        c.start()
        wrapped = c.get_wrapped_container()
        status = wrapped.wait(timeout=CONTAINER_TIMEOUT_S)
        logs = wrapped.logs(stdout=True, stderr=True).decode("utf-8", "replace")
        wrapped.reload()
        mode = wrapped.attrs["HostConfig"]["NetworkMode"]
    finally:
        c.stop()
    return int(status.get("StatusCode", -1)), logs, mode


# --------------------------------------------------------------------------- gpu world (T02, T04)

TRUE_WORDS = ("alpha", "beta", "gamma")  # decoy names differ from the value in this last word


@dataclass
class GpuWorld:
    binding_id: int
    values: dict[int, str]  # value_id -> normalized value
    entity_ids: list[int]
    policy_version: int


@contextlib.contextmanager
def gpu_world(
    refdb: PgServer, work: WorkDb, env: Path, n: int, *, tiers: list[int], models: dict[str, str]
) -> Iterator[GpuWorld]:
    """`n` organization values, each with the true entity and 3 decoys in stdref (committed,
    removed at the end), a current policy (`models` gives tier2 and tier3 model keys) and, as
    tier 1 leaves them, a `needs_review` mapping and the `retrieved` and `reranked` candidate sets
    for the current fingerprint. The models of `models` are registered through `std model
    register` first."""
    from standard.match.pipeline import fingerprint

    for role, key in models.items():
        register(env, key, "llm" if role == "tier3" else "decision", f"p2s06-{role}")
    tag = uuid.uuid4().hex[:10]
    base = -(60_000_000 + int(tag[:6], 16) * 1000)
    entity_ids: list[int] = []
    sets: list[list[int]] = []  # per value: the true entity first, then the decoys
    names: list[str] = []
    for i in range(n):
        group = [base - i * 10 - j for j in range(4)]
        entity_ids += group
        sets.append(group)
        names.append(f"zz p2s06 {tag} job{i} {TRUE_WORDS[0]}")
    ref = psycopg.connect(refdb.admin_url("stdref"), autocommit=True)
    try:
        ref.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
            "SELECT i, 'organization', 'active', 1, 0 FROM unnest(%s::bigint[]) AS i",
            [entity_ids],
        )
        for group, name in zip(sets, names, strict=True):
            for j, eid in enumerate(group):
                text = name if j == 0 else name.removesuffix(TRUE_WORDS[0]) + f"decoy{j}"
                ref.execute(
                    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, "
                    "name_type, source_kind, trusted) VALUES (%s, 'organization', %s, %s, 'alias', "
                    "'p2s06', true)",
                    [eid, text, text],
                )
        binding_id, *value_ids = plant_binding(work, names)
        version = 2
        add_policy(work, version, tier2=models.get("tier2"), tier3=models["tier3"], tiers=tiers)
        with (
            psycopg.connect(refdb.app_url("stdref"), autocommit=True) as ref_app,
            psycopg.connect(work.app_url(), autocommit=True) as work_app,
            psycopg.connect(work.admin_url(), autocommit=True) as admin,
        ):
            fp = fingerprint(ref_app, work_app, version)
            ev = scalar(
                work,
                "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
                "subject_id) VALUES ('p2-s06', 'system', 'phase.end', 'run', 'p2-s06') "
                "RETURNING event_id",
            )
            for vid, group in zip(value_ids, sets, strict=True):
                candidates = [
                    {"entity_id": e, "name_id": None, "lexical": 1.0 - 0.1 * j, "vector": None,
                     "rerank": 1.0 - 0.1 * j}
                    for j, e in enumerate(group)
                ]  # fmt: skip
                admin.execute(
                    "INSERT INTO work.value_mapping (value_id, state, method, tier, candidates, "
                    "reason, ref_fingerprint, event_id) VALUES (%s, 'needs_review', 'tier0.none', "
                    "0, NULL, 'p2s06', %s, %s)",
                    [vid, fp, ev],
                )
                for stage in ("retrieved", "reranked"):
                    admin.execute(
                        "INSERT INTO work.candidate_set (value_id, ref_fingerprint, stage, "
                        "candidates) VALUES (%s, %s, %s, %s::jsonb)",
                        [vid, fp, stage, json.dumps(candidates)],
                    )
        yield GpuWorld(binding_id, dict(zip(value_ids, names, strict=True)), entity_ids, version)
    finally:
        drop_planted(ref, entity_ids)
        ref.close()


def log_lines(stderr: str, event: str) -> list[dict[str, Any]]:
    """The JSON lines of std's stderr with this `event`."""
    out = []
    for line in stderr.splitlines():
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:  # a line that only starts with a brace is not a log line
            continue
        if isinstance(obj, dict) and obj.get("event") == event:
            out.append(obj)
    return out
