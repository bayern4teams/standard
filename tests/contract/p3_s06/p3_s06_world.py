"""Helpers of the P3-S06 contract tests (40-phase-3.md P3-S06, splits; D33, #18).

The plan names `entities/split.py`, the owner-only command `std entity split --entity A --into-new
N --reason R` ("creates N new entities with names and concepts chosen interactively from A's names
and concepts"), the event `entity.split` (the new entities are created, `entity_split(A -> each
new)`, `A.status = 'split'`), the mappings of A that become `needs_review` (method `propagation`,
reason `entity_split`, with the split event, candidates exactly the new entities) and are pushed to
`std_review_<type>`. It names no prompt text, no answer format, no event payload and no exit code.
The surface the tests use is the smallest one; every choice is an owner item in
evidence/P3-S06/progress.md:

- `std entity split --entity <entity_id> --into-new <N> --reason R --actor NAME --actor-type human`
  is owner-only (02 §4, as `std entity merge`): exit 3 without a terminal, and a confirmation typed
  exactly as the command prints it (`type exactly: <text>`; the tests type back whatever it
  prints). A declined confirmation exits non-zero and changes nothing.
- The interactive choice (`split_dialogue`): a prompt is output that does not end in a newline (as
  the `> ` of `input("> ")` in `std entity merge`). For each new entity, in order, the command asks
  twice: first for its names, then for its concepts. The answer to the first is the chosen names of
  A written out, separated by ` | `; the answer to the second is the chosen external IDs of A's
  concepts, separated by a space.
- The command may or may not apply the outbox itself; the tests run `std events apply` afterwards
  (idempotent). Pushing the review items is `std review push --type <type>` (P2-S07), run by the
  test after the split; the split itself needs no Argilla (the plan marks only T02 `review`).

The world is the merge world of P3-S05 (a generated CIP release, loaded and seeded, one entity per
concept, values and current mappings planted with the test's own SQL), where A also has four more
names and two more concepts, planted with the test's own SQL, to choose from. Nothing here imports
`standard.*` (03 §2). Expected values are the test's own calculation from its planted input (L2).
"""

from __future__ import annotations

import contextlib
import os
import pty
import select
import subprocess
import termios
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
from contract.p2_s10.p2_s10_world import OWNER_TIMEOUT_S, TYPE_EXACTLY
from contract.p3_s03.p3_s03_world import nv
from contract.p3_s04.p3_s04_world import events_apply, mapping_rows, rows
from contract.p3_s05.p3_s05_world import MWorld, merge_world
from support.cli import REPO, child_env
from support.containers import PgServer, WorkDb

OWNER = "p3s06-owner"
REASON = "p3s06 concept split"
ENTITY_TYPE = "field_of_study"
DATASET = f"std_review_{ENTITY_TYPE}"
NAMES = {
    "n1": "delta craft studio",
    "n2": "delta craft atelier",
    "n3": "delta craft workshop",
    "n4": "delta craft forge",
}
EXTRA_CONCEPTS = ("01.0198", "01.0199")  # A also has the seeded concept 01.0102
SEEDED_CONCEPT = "01.0102"

# One pick per new entity: (the chosen names of A, the chosen external IDs of A's concepts).
Pick = tuple[list[str], list[str]]
TWO: list[Pick] = [
    ([NAMES["n1"]], [SEEDED_CONCEPT]),
    ([NAMES["n2"], NAMES["n3"]], ["01.0199"]),
]
THREE: list[Pick] = [
    ([NAMES["n1"]], [SEEDED_CONCEPT]),
    ([NAMES["n2"], NAMES["n3"]], ["01.0198"]),
    ([NAMES["n4"]], ["01.0199"]),
]


# --------------------------------------------------------------------------- the world


@contextlib.contextmanager
def split_world(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> Iterator[MWorld]:
    """The merge world of P3-S05 with the names and concepts of A to choose from."""
    with merge_world(refdb, work_db, tmp_path) as w:
        a = w.e["A"]
        with psycopg.connect(w.ref_url, autocommit=True) as conn:
            for text in NAMES.values():
                conn.execute(
                    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, "
                    "name_type, source_kind, trusted, event_id) "
                    "VALUES (%s, %s, %s, %s, 'alias', 'p3s06', true, 0)",
                    (a, ENTITY_TYPE, text, nv(text)),
                )
            for external_id in EXTRA_CONCEPTS:  # a concept of the same authority and type as A's
                made = conn.execute(
                    "INSERT INTO ref.external_concept (authority_id, external_id, concept_type, "
                    "status) SELECT authority_id, %s, concept_type, 'active' FROM "
                    "ref.external_concept WHERE concept_id = "
                    "(SELECT seed_concept_id FROM ref.entity WHERE entity_id = %s) "
                    "RETURNING concept_id",
                    (external_id, a),
                ).fetchone()
                assert made is not None, f"A ({a}) has no seed concept to copy the authority from"
                conn.execute(
                    "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, "
                    "event_id) VALUES (%s, %s, 'related', 'review', 0)",
                    (a, made[0]),
                )
        assert concepts_of(w, a) == {SEEDED_CONCEPT, *EXTRA_CONCEPTS}, concepts_of(w, a)
        yield w


# --------------------------------------------------------------------------- the CLI


def split_args(a: int, n: int, reason: str = REASON) -> list[str]:
    return [
        "entity", "split", "--entity", str(a), "--into-new", str(n), "--reason", reason,
        "--actor", OWNER, "--actor-type", "human",
    ]  # fmt: skip


def script_of(picks: list[Pick]) -> list[str]:
    """The answers to the prompts: per new entity its names, then its concepts."""
    return [line for names, concepts in picks for line in (" | ".join(names), " ".join(concepts))]


def split_dialogue(
    env: Path,
    args: list[str],
    script: list[str],
    confirm: Callable[[str], str] | None = None,
) -> tuple[int, str]:
    """Run `std <args>` under a pseudo-terminal (echo off, so that only the command's own output is
    read). When the output since the last answer shows `type exactly: X`, type `confirm(X)` (default
    X); when it ends in a prompt (no newline), type the next line of `script`. A prompt with no line
    left kills the command (the exit code is then non-zero and the output shows the prompt).
    Returns (exit code, everything it printed)."""
    master, slave = pty.openpty()
    attrs = termios.tcgetattr(slave)
    attrs[3] &= ~termios.ECHO
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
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
    mark = 0  # the output before this offset is answered
    used = 0
    deadline = time.monotonic() + OWNER_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the command exited and closed the terminal
                    break
                if not chunk:
                    break
                buf += chunk
                continue
            if proc.poll() is not None:
                break
            text = buf[mark:].decode("utf-8", "replace")
            if not text or text.endswith(("\n", "\r")):
                continue  # not waiting for an answer: still working
            shown = TYPE_EXACTLY.findall(text)
            if shown:
                answer = shown[-1] if confirm is None else confirm(shown[-1])
            elif used < len(script):
                answer, used = script[used], used + 1
            else:
                proc.kill()
                break
            mark = len(buf)
            os.write(master, (answer + "\n").encode())
        else:
            proc.kill()
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    return code, buf.decode("utf-8", "replace")


def split_ok(w: MWorld, a: int, picks: list[Pick]) -> str:
    """`std entity split --entity a --into-new len(picks)` under a terminal (owner-only), which
    must exit 0; then `std events apply`. Checked at once so that a missing command stops the test
    here."""
    code, printed = split_dialogue(w.env, split_args(a, len(picks)), script_of(picks))
    assert code == 0, (
        f"`std entity split --entity {a} --into-new {len(picks)}` exited {code}:\n{printed[-2000:]}"
    )
    events_apply(w.env)
    return printed


# --------------------------------------------------------------------------- reading the databases


def split_events(w: MWorld) -> list[dict[str, Any]]:
    found = rows(
        w.work_url,
        "SELECT event_id, actor, actor_type, subject_kind, subject_id, reason, evidence, payload "
        "FROM work.decision_event WHERE action = 'entity.split' ORDER BY event_id",
    )
    keys = ("event_id", "actor", "actor_type", "subject_kind", "subject_id", "reason", "evidence",
            "payload")  # fmt: skip
    return [dict(zip(keys, r, strict=True)) for r in found]


def new_entities(w: MWorld, a: int) -> list[int]:
    """The entities `entity_split` lists for A (`new_entity_id`), in ID order."""
    found = rows(
        w.ref_url,
        "SELECT new_entity_id FROM ref.entity_split WHERE old_entity_id = %s "
        "ORDER BY new_entity_id",
        (a,),
    )
    return [int(r[0]) for r in found]


def names_of(w: MWorld, entity_id: int) -> set[str]:
    found = rows(
        w.ref_url,
        "SELECT name FROM ref.entity_name WHERE entity_id = %s AND valid_to IS NULL",
        (entity_id,),
    )
    return {str(r[0]) for r in found}


def concepts_of(w: MWorld, entity_id: int) -> set[str]:
    """The external IDs of the current `entity_external_map` rows of an entity."""
    found = rows(
        w.ref_url,
        "SELECT c.external_id FROM ref.entity_external_map m JOIN ref.external_concept c "
        "ON c.concept_id = m.concept_id WHERE m.entity_id = %s AND m.valid_to IS NULL",
        (entity_id,),
    )
    return {str(r[0]) for r in found}


def current(w: MWorld, label: str) -> list[dict[str, Any]]:
    """The current `work.value_mapping` rows of a value (the plan's columns)."""
    keys = ("mapping_id", "state", "entity_id", "method", "reason", "event_id", "candidates")
    found = rows(
        w.work_url,
        "SELECT mapping_id, state, entity_id, method, reason, event_id, candidates "
        "FROM work.value_mapping WHERE value_id = %s AND valid_to IS NULL ORDER BY mapping_id",
        (w.v[label],),
    )
    return [dict(zip(keys, r, strict=True)) for r in found]


def candidate_ids(row: dict[str, Any]) -> list[int]:
    return [int(c["entity_id"]) for c in row["candidates"] or []]


def with_names(w: MWorld, new: list[int], chosen: list[str]) -> int:
    """The one new entity whose current names are exactly `chosen`."""
    found = [e for e in new if names_of(w, e) == set(chosen)]
    assert len(found) == 1, (
        f"{len(found)} of the new entities {new} have exactly the names {chosen}: "
        f"{ {e: sorted(names_of(w, e)) for e in new} }"
    )
    return found[0]


def snapshot(w: MWorld) -> dict[str, Any]:
    """Everything a split may change, read with the test's own SQL."""
    ref = w.ref_url
    return {
        "entity": rows(ref, "SELECT entity_id, status, version FROM ref.entity ORDER BY entity_id"),
        "split": rows(
            ref,
            "SELECT old_entity_id, new_entity_id, event_id FROM ref.entity_split "
            "ORDER BY old_entity_id, new_entity_id",
        ),
        "redirect": rows(
            ref, "SELECT old_entity_id, new_entity_id FROM ref.entity_redirect ORDER BY 1"
        ),
        "external": rows(
            ref,
            "SELECT entity_id, concept_id, match_type, via, valid_to FROM "
            "ref.entity_external_map ORDER BY concept_id, valid_from, entity_id",
        ),
        "names": rows(
            ref, "SELECT name_id, entity_id, valid_to FROM ref.entity_name ORDER BY name_id"
        ),
        "mapping": mapping_rows(w.work_db),
        "split_events": [e["event_id"] for e in split_events(w)],
    }
