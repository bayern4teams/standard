"""Helpers of the P2-S09 contract tests (30-phase-2.md P2-S09, the benchmark harness).

Scope (owner, 2026-11-15): the embedder, the reranker and the decision model are not available.
T01, T02, T03, T04 and T06 are written; none needs a real model, so none is marked blocked-owner
(T06 uses the fake LLM of `tests/unit/model_server.py` at the network boundary, L5). T05 (gpu,
G-GT, a tier-0 + tier-1 baseline on the real calibration split) is skipped, nothing is written.
C5: reason: T05 needs the embedder and the reranker. Approval: owner 2026-11-15: embedding/reranker/
decision model not available for now. Review date: 2026-11-30.

The plan names `std bench run --config FILE [--final]`, `std bench report --run DIR`, the files of
the report folder and the metrics, not the code surface, the column names or the keys. The surface
the tests use is the smallest one; every choice is listed in evidence/P2-S09/progress.md:

- Metrics: `standard.bench.metrics.compute(rows, k_values) -> dict`. `rows` is a list of dicts, one
  per item x system x run, with the columns of `predictions.parquet`: `value_id`, `entity_type`,
  `db`, `lang`, `split`, `system`, `run` (0, or 1 for the shuffled second pass), `candidates`
  (entity IDs, best first), `gold_entities` and `gold_match_types` (parallel lists, one per label
  row), `gold_status` (`labeled`), `answer_entity`, `answer_match_type`, `answer_candidates`,
  `confidence` (p(correct) before calibration), `correct` (bool) and `latency_s`. The result is
  `{"systems": {<system>: {"recall_at_k": {"<k>": float}, "smallest_k": int | None,
  "cap": {"k": int, "recall": float} | None, "ece": float | None, "flip_rate": float | None}},
  "pairs": {"<system A>|<system B>": {"error_correlation": float, "kappa": float}}}`; the names
  of a pair are sorted. `metrics.json` holds this per entity type, plus `tier0` with `precision` and
  `coverage` (P2-S10 reads the same shape).
- The end-to-end tests run the benchmark on an `organization` world (not a vector type, so tier 1
  is lexical and needs no embedder). Empty `embedders` and `rerankers` lists mean the lexical
  configuration alone.
- Labels carry `authority_version`; it is checked against the active release of the authority.
  Splits are `splits/<entity_type>.json`: `{"calibration": [value_id, ...], "test": [...]}`.
- The report folder is `STD_GROUND_TRUTH_DIR/benchmark/<YYYYMMDD-HHMM>-<name>/`. `run.json` has
  `git_commit` and `prompts` = `{<name>: {"sha256": hex, "text": str}}`, and `sha256` as in
  p2_s10_world.py. `predictions.parquet` has the column names above.
- `--final` runs the test split; a second `--final` with the same config file content is refused
  with a non-zero exit code and a message that names `--final`.

Nothing here imports `standard.*` (03 §2).
"""

from __future__ import annotations

import contextlib
import json
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
from p2_s06_world import drop_planted, register, set_env
from p2_s08_world import FakeLlm
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env

COUNTRY = "DE"
LABEL_SCHEMA = pa.schema(
    [
        ("value_id", pa.string()), ("value", pa.string()), ("binding", pa.string()),
        ("entity_type", pa.string()), ("context", pa.string()), ("part_index", pa.int64()),
        ("status", pa.string()), ("authority", pa.string()), ("authority_version", pa.string()),
        ("authority_id", pa.string()), ("match_type", pa.string()), ("candidates", pa.string()),
        ("proposed_new_name", pa.string()), ("labeler", pa.string()),
        ("labeled_at", pa.timestamp("us", tz="UTC")), ("blind", pa.bool_()),
        ("suggested_by_model", pa.string()), ("suggested_answer", pa.string()),
        ("notes", pa.string()),
    ]
)  # fmt: skip
SENTINEL_MODEL = "BLIND-SENTINEL-MODEL"
SENTINEL_ANSWER = "BLIND-SENTINEL-ANSWER"
POLICY_COLUMNS = (
    "k", "enabled_tiers", "tier2_model", "tier3_model", "embedder_model", "reranker_model",
    "tier3_band_low", "tier3_band_high", "calibration",
)  # fmt: skip


def printed(done: Any) -> str:
    return done.stdout + done.stderr


# --------------------------------------------------------------------------- stdref

# Six items (see `Item`). Entity i has the trusted name of item i (i = 0..3) and the country DE, so
# tier 0 resolves items 0..3 to entity i. Item 3's label points at another entity (the decoy), so
# tier 0 is wrong there. Item 4 has no entity of its name (tier 0 does not decide); its label points
# at entity 4. Item 5 is junk labelled `invalid`. The calibration split is items 0, 1, 3, 4, 5; the
# test split is item 2. Blind items: 1 and 4.
CALIBRATION = (0, 1, 3, 4, 5)
TEST = (2,)
BLIND = (1, 4)
TIER0_CALIBRATION = {"precision": 2 / 3, "coverage": 3 / 5}  # decided 0, 1, 3; right 0 and 1


@dataclass
class Item:
    index: int
    value_id: str
    value: str
    status: str  # `labeled` or `invalid`
    concept: str | None  # authority_id of the label


@dataclass
class Planted:
    authority: str
    version: str
    items: list[Item]


@contextlib.contextmanager
def planted_ref(refdb: PgServer, tag: str, version: str) -> Iterator[Planted]:
    """One authority with an active release of `version`, six organization entities, five concepts
    mapped (exact, current) as the `Item` text says; committed, removed at the end."""
    code = f"p2s09{tag}"
    authority_id = 20_000 + int(tag[:4], 16) % 10_000
    base = -(80_000_000 + int(tag[:6], 16) * 1000)
    ids = [base - i for i in range(6)]
    names = [
        *(f"zz p2s09 {tag} name {i}" for i in range(4)),
        f"zz p2s09 {tag} target four",
        f"zz p2s09 {tag} decoy five",
    ]
    items = [Item(i, f"p2s09-{tag}-{i}", names[i], "labeled", f"C{i}-{tag}") for i in range(4)] + [
        Item(4, f"p2s09-{tag}-4", f"zz p2s09 {tag} four unlisted", "labeled", f"C4-{tag}"),
        Item(5, f"p2s09-{tag}-5", f"zz p2s09 {tag} ???", "invalid", None),
    ]
    mapped = {0: 0, 1: 1, 2: 2, 3: 5, 4: 4}  # item -> index of the entity its concept maps to
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as c:
        concepts: list[int] = []
        try:
            c.execute(
                "INSERT INTO ref.authority (authority_id, code, name, license, attribution) "
                "VALUES (%s, %s, 'p2s09', 'test', 'test')",
                [authority_id, code],
            )
            c.execute(
                "INSERT INTO ref.authority_release (authority_id, version, retrieved_at, "
                "local_path, sha256, status) VALUES (%s, %s, now(), '/p2s09', 'x', 'active')",
                [authority_id, version],
            )
            c.execute(
                "INSERT INTO ref.entity (entity_id, entity_type, status, version, "
                "created_event_id) SELECT i, 'organization', 'active', 1, 0 "
                "FROM unnest(%s::bigint[]) AS i",
                [ids],
            )
            for eid, name in zip(ids, names, strict=True):
                c.execute(
                    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, "
                    "name_type, source_kind, trusted) VALUES (%s, 'organization', %s, %s, "
                    "'alias', 'p2s09', true)",
                    [eid, name, name],
                )
                c.execute(
                    "INSERT INTO ref.entity_attribute (entity_id, key, value) "
                    "VALUES (%s, 'country', %s)",
                    [eid, COUNTRY],
                )
            for item in items:
                if item.concept is None:
                    continue
                row = c.execute(
                    "INSERT INTO ref.external_concept (authority_id, external_id, concept_type, "
                    "status) VALUES (%s, %s, 'organization', 'active') RETURNING concept_id",
                    [authority_id, item.concept],
                ).fetchone()
                assert row is not None
                concepts.append(int(row[0]))
                c.execute(
                    "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, "
                    "event_id) VALUES (%s, %s, 'exact', 'seed', 0)",
                    [ids[mapped[item.index]], row[0]],
                )
            yield Planted(code, version, items)
        finally:
            c.execute("DELETE FROM ref.entity_external_map WHERE concept_id = ANY(%s)", [concepts])
            drop_planted(c, ids)
            c.execute("DELETE FROM ref.external_concept WHERE authority_id = %s", [authority_id])
            c.execute("DELETE FROM ref.authority_release WHERE authority_id = %s", [authority_id])
            c.execute("DELETE FROM ref.authority WHERE authority_id = %s", [authority_id])


# --------------------------------------------------------------------------- ground truth


def label_rows(planted: Planted, label_version: str) -> list[dict[str, Any]]:
    rows = []
    for item in planted.items:
        blind = item.index in BLIND
        rows.append(
            {
                "value_id": item.value_id,
                "value": item.value,
                "binding": "p2s09.db.t.c",
                "entity_type": "organization",
                "context": json.dumps({"country": COUNTRY}),
                "part_index": 0,
                "status": item.status,
                "authority": planted.authority if item.concept else None,
                "authority_version": label_version if item.concept else None,
                "authority_id": item.concept,
                "match_type": "exact" if item.concept else None,
                "candidates": None,
                "proposed_new_name": None,
                "labeler": "p2s09",
                "labeled_at": datetime(2026, 11, 1, tzinfo=UTC),
                "blind": blind,
                "suggested_by_model": SENTINEL_MODEL if blind else None,
                "suggested_answer": json.dumps({"note": SENTINEL_ANSWER}) if blind else None,
                "notes": "junk" if item.status == "invalid" else None,
            }
        )
    return rows


@dataclass
class BenchWorld:
    env: Path
    gt: Path
    planted: Planted
    llm: FakeLlm | None
    name: str

    @property
    def calibration_ids(self) -> list[str]:
        return [self.planted.items[i].value_id for i in CALIBRATION]

    @property
    def final_ids(self) -> list[str]:
        return [self.planted.items[i].value_id for i in TEST]

    @property
    def value_ids(self) -> list[str]:
        return [i.value_id for i in self.planted.items]

    def write_labels(self, label_version: str) -> None:
        (self.gt / "labels").mkdir(parents=True, exist_ok=True)
        rows = label_rows(self.planted, label_version)
        table = pa.Table.from_pylist(rows, schema=LABEL_SCHEMA)
        pq.write_table(table, self.gt / "labels" / "organization.parquet")

    def config(
        self, *, name: str | None = None, k_values: str = "[1, 5, 10, 20, 50]", tier3: bool = False
    ) -> Path:
        name = name or self.name
        models = f"[{self.llm.model}]" if tier3 and self.llm else "[]"
        path = self.env.parent / f"{name}.yaml"
        path.write_text(
            f"name: {name}\n"
            "entity_types: [organization]\n"
            "split: calibration\n"
            "tier1: {embedders: [], rerankers: [], pool: 50}\n"
            "tier2: {models: []}\n"
            f"tier3: {{models: {models}, max_tool_calls: 4}}\n"
            f"k_values: {k_values}\n",
            encoding="utf-8",
        )
        return path

    def bench(self, config: Path, *extra: str) -> Any:
        return run_std(["bench", "run", "--config", str(config), *extra], self.env)

    def runs(self, name: str | None = None) -> list[Path]:
        """The report folders of the benchmark named `name`, oldest first."""
        pattern = re.compile(rf"^\d{{8}}-\d{{4}}-{re.escape(name or self.name)}$")
        folder = self.gt / "benchmark"
        if not folder.is_dir():
            return []
        return sorted(p for p in folder.iterdir() if p.is_dir() and pattern.match(p.name))

    def only_run(self, done: Any, name: str | None = None) -> Path:
        assert done.returncode == 0, (
            f"std bench run exited {done.returncode}:\n{printed(done)[-2000:]}"
        )
        runs = self.runs(name)
        assert len(runs) == 1, (
            f"expected one report folder <YYYYMMDD-HHMM>-<name> in benchmark/, found {runs}"
        )
        return runs[0]


@contextlib.contextmanager
def bench_world(
    refdb: PgServer,
    work: WorkDb,
    tmp_path: Path,
    *,
    label_version: str = "2.0",
    active_version: str = "2.0",
    llm: bool = False,
) -> Iterator[BenchWorld]:
    """The planted organization world with ground truth in a folder of `tmp_path`, an `.env` that
    points at it, and, with `llm`, a fake reasoning LLM registered as a model."""
    tag = uuid.uuid4().hex[:8]
    fake = FakeLlm() if llm else None
    try:
        with planted_ref(refdb, tag, active_version) as planted:
            gt = tmp_path / "ground-truth"
            (gt / "splits").mkdir(parents=True)
            world_env = write_env(tmp_path / "env", refdb=refdb, work_db=work.name)
            set_env(world_env, STD_GROUND_TRUTH_DIR=str(gt))
            if fake:
                set_env(
                    world_env,
                    STD_LLM_URL=fake.server.url,
                    STD_LLM_MODEL=fake.model,
                    STD_GPU_MAX_RETRIES="0",
                    STD_GPU_CONNECT_TIMEOUT_S="2",
                )
                register(world_env, fake.model, "llm", "p2s09-llm")
            world = BenchWorld(world_env, gt, planted, fake, f"p2s09-{tag}")
            world.write_labels(label_version)
            (gt / "splits" / "organization.json").write_text(
                json.dumps({"calibration": world.calibration_ids, "test": world.final_ids}),
                encoding="utf-8",
            )
            yield world
    finally:
        if fake:
            fake.server.close()
