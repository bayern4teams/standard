"""P2-S09 fix round 2 (REDTEAM F3, F4, F5, F8, F10, F11): what `std bench run` refuses, and when.

Spec: 30-phase-2.md P2-S09 with the round-1/2 red-team wording as the spec for the open lows
(evidence/P2-S09/REDTEAM.md; repros `redteam/test_rt_p2s09_run.py` L.*/P2-P4/C.name_long/
C.unknown_key_*/C.max_tool_calls_negative and `redteam/test_rt2_p2s09.py` N5/N7, lifted here).

- F3/F5: a label row that is not a readable row (NULL or non-text value/status, `context` that is
  not a JSON object, `candidates` that is not a JSON list of {authority, id} objects, a NUL
  character) and a `labeled` gold that maps to no current exact entity are refused at label load,
  with the line of the label file they sit on named, before any tier runs. Refusing the NULL gold
  (over silently dropping it from recall) is the choice the fix takes, consistent with F3.
- F4: the report folder is validated before the run: `benchmark/` not a directory, not writable, a
  config name too long for one folder name, all refused in seconds; a dangling symlink at a minute
  stamp is stepped over, not a crash after the whole run.
- F8: the config schema is strict: a key outside the plan's config block names the plan's keys
  nowhere, so it is refused by name; `max_tool_calls` must be a whole number of 0 or more.
- F10: step 4 asks tier-0 precision and coverage per type, language group and database, so every
  `by_lang`/`by_db` group of `metrics.json` carries `tier0.precision` and `tier0.coverage` (the
  group's own accuracy stays there too).
- F11: a k above the documented bound (1000, the house choice: the truth files hold far fewer
  candidates for one value than that, and a huge k reaches an approvable policy) is refused at
  config load; the bound is named in the error.

A refused run exits non-zero with one `error:` line carrying a `Fix:`, no traceback, no report
folder and no `benchmark.run` event.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from p2_s09_world import LABEL_SCHEMA, BenchWorld, bench_world, label_rows, printed
from p2_s10_world import event_count
from support.containers import PgServer, WorkDb

LONG_NAME = "x" * 300  # a config name the folder-name limit cannot hold (RT C.name_long)


def _cfg(
    w: BenchWorld,
    name: str,
    *,
    extra: str = "",
    t1: str = "embedders: [], rerankers: [], pool: 50",
    t2: str = "models: []",
    t3: str = "models: [], max_tool_calls: 4",
    ks: str = "[1, 5, 10]",
) -> Path:  # fmt: skip
    path = w.env.parent / f"cfg-{name}.yaml"
    path.write_text(
        f"name: {name}\nentity_types: [organization]\nsplit: calibration\n"
        f"tier1: {{{t1}}}\ntier2: {{{t2}}}\ntier3: {{{t3}}}\nk_values: {ks}\n{extra}",
        encoding="utf-8",
    )
    return path


def _refused(w: BenchWorld, work_db: WorkDb, done: Any, name: str, *needles: str) -> str:
    """A run that must be refused: one `error:` line with a Fix, no traceback,
    no folder, no event."""
    shown = printed(done)
    assert done.returncode != 0, f"{name}: accepted (exit 0):\n{shown[-1500:]}"
    assert "Traceback" not in shown, f"{name}: traceback instead of a message:\n{shown[-1500:]}"
    lines = [ln for ln in done.stderr.splitlines() if ln.strip()]
    assert len(lines) == 1 and lines[0].startswith("error:"), (
        f"{name}: expected one `error:` line, got {lines}"
    )
    assert "Fix:" in lines[0], f"{name}: the message has no Fix: {lines[0]}"
    for needle in needles:
        assert needle in lines[0], f"{name}: the message does not name {needle}: {lines[0]}"
    assert w.runs(name) == [], f"{name}: the refused run wrote a report folder {w.runs(name)}"
    assert event_count(work_db, "benchmark.run") == 0, f"{name}: a benchmark.run was recorded"
    return lines[0]


def _put_labels(w: BenchWorld, rows: list[dict[str, Any]], schema: pa.Schema | None = None) -> None:
    pq.write_table(
        pa.Table.from_pylist(rows, schema=schema or LABEL_SCHEMA),
        w.gt / "labels" / "organization.parquet",
    )


def _int_schema(*fields: str) -> pa.Schema:
    return pa.schema(
        [pa.field(f.name, pa.int64() if f.name in fields else f.type) for f in LABEL_SCHEMA]
    )


# --------------------------------------------------------------------------- F3: label rows


def test_P2_S09_T90_malformed_label_rows_are_refused_at_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F3 (RT-37: L.null_value, L.context_*, L.ambiguous_candidates_*, L.status_int, L.value_1)."""
    with bench_world(refdb, work_db, tmp_path) as w:
        base = label_rows(w.planted, "2.0")
        i0 = w.planted.items[0].value_id

        def go(
            tag: str, rows: list[dict[str, Any]], needle: str, schema: pa.Schema | None = None
        ) -> None:
            _put_labels(w, rows, schema)
            name = f"{w.name}-{tag}"
            _refused(
                w,
                work_db,
                w.bench(_cfg(w, name)),
                name,
                "labels/organization.parquet",
                "line",
                needle,
            )

        go("nullvalue", [{**r, "value": None} for r in base], "value")
        go("nullstatus", [{**r, "status": None} for r in base], "status")
        go("ctxbad", [{**r, "context": "{not json"} for r in base], "context")
        go("ctxlist", [{**r, "context": "[1,2]"} for r in base], "context")
        go("ctxnull", [{**r, "context": "null"} for r in base], "context")
        go(
            "statusint",
            [{**r, "status": 1, "context": 2} for r in base],
            "status",
            _int_schema("status", "context"),
        )
        # fmt: off
        go(
            "ambcandbad",
            [{**r, "status": "ambiguous", "candidates": "{bad"} if r["value_id"] == i0 else r
             for r in base],
            "candidates",
        )  # fmt: on
        # fmt: off
        go(
            "ambcandshape",
            [{**r, "status": "ambiguous", "candidates": json.dumps([{"authority": 1}])}
             if r["value_id"] == i0 else r for r in base],
            "candidates",
        )  # fmt: on
        go(
            "nulvalue",
            [{**r, "value": "x\x00y"} if r["value_id"] == i0 else r for r in base],
            "NUL",
        )

        # Control: the untouched labels still run.
        w.write_labels("2.0")
        name = f"{w.name}-ok"
        folder = w.only_run(w.bench(_cfg(w, name)), name)
        assert (folder / "run.json").is_file(), f"the control run wrote no report in {folder}"


# --------------------------------------------------------------------------- F5: unmappable gold


def test_P2_S09_T92_a_gold_that_maps_to_no_current_entity_is_refused_at_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F5 (RT-38: L.unmappable, A.all_labels_unmappable): no silent None in `gold_entities`."""
    with bench_world(refdb, work_db, tmp_path) as w:
        base = label_rows(w.planted, "2.0")
        cal = w.planted.items[1].value_id

        # (a) a labeled row whose authority_id maps to no current exact entity (RT L.unmappable).
        # fmt: off
        rows = [
            {**r, "authority_id": "NO-SUCH-" + r["authority_id"]}
            if r["value_id"] == cal and r["authority_id"] else r
            for r in base
        ]  # fmt: on
        _put_labels(w, rows)
        name = f"{w.name}-unmapped"
        _refused(w, work_db, w.bench(_cfg(w, name)), name, cal, "authority")

        # (b) a labeled row with no authority_id at all: the gold is unknown, not silently None.
        rows = [{**r, "authority_id": None} if r["value_id"] == cal else r for r in base]
        _put_labels(w, rows)
        name = f"{w.name}-noid"
        _refused(w, work_db, w.bench(_cfg(w, name)), name, cal, "authority")

        # Control: the untouched labels still run.
        w.write_labels("2.0")
        name = f"{w.name}-ok"
        folder = w.only_run(w.bench(_cfg(w, name)), name)
        assert (folder / "predictions.parquet").is_file(), (
            f"the control run wrote no predictions in {folder}"
        )


# --------------------------------------------------------------------------- F4: the output folder


def test_P2_S09_T91_output_folder_problems_are_refused_before_the_run(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F4 (RT-30: P2 file, P3 read-only, P4 dangling symlink, C.name_long): seconds, not hours."""
    with bench_world(refdb, work_db, tmp_path) as w:
        bench = w.gt / "benchmark"

        # benchmark/ is a regular file (P2): refused, the file untouched, nothing ran.
        bench.write_text("x")
        name = f"{w.name}-file"
        _refused(w, work_db, w.bench(_cfg(w, name)), name, "benchmark")
        assert bench.is_file(), "the refused run replaced the benchmark file"

        # benchmark/ exists but is not writable (P3): refused before the tiers, no event wasted.
        bench.unlink()
        bench.mkdir()
        bench.chmod(0o555)
        try:
            name = f"{w.name}-ro"
            _refused(w, work_db, w.bench(_cfg(w, name)), name, "writable")
        finally:
            bench.chmod(0o755)

        # A config name no folder can hold (C.name_long): refused at config load.
        name = _cfg(w, "long", ks="[1]")
        body = name.read_text(encoding="utf-8").replace("name: long\n", f"name: {LONG_NAME}\n")
        name.write_text(body, encoding="utf-8")
        _refused(w, work_db, w.bench(name), "long", "name", "characters")

        # Dangling symlinks at the next minute stamps (P4): stepped over, the report is written.
        name = f"{w.name}-dang"
        for i in range(-1, 3):
            stamp = datetime.now(UTC) + timedelta(minutes=i)
            (bench / f"{stamp:%Y%m%d-%H%M}-{name}").symlink_to(tmp_path / "does-not-exist")
        folder = w.only_run(w.bench(_cfg(w, name)), name)
        assert (folder / "run.json").is_file(), f"the stepped-over run wrote no report: {folder}"


# --------------------------------------------------------------------------- F8: strict config


def test_P2_S09_T93_unknown_config_keys_and_negative_max_tool_calls_are_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F8 (RT-33/N7: C.unknown_key_top, C.unknown_key_tier1, C.max_tool_calls_negative)."""
    with bench_world(refdb, work_db, tmp_path) as w:
        cases = {
            "toptypo": dict(extra="error_target: 0.5\nembedder: bge\n", needle="error_target"),
            "tier1typo": dict(t1="embedders: [], rerankers: [], poool: 3", needle="poool"),
            "tier2typo": dict(t2="moodels: []", needle="moodels"),
            "tier3typo": dict(t3="models: [], max_tool_callz: 4", needle="max_tool_callz"),
            "mtcneg": dict(t3="models: [], max_tool_calls: -3", needle="max_tool_calls"),
            "mtcstr": dict(t3="models: [], max_tool_calls: '4'", needle="max_tool_calls"),
            "mtcbool": dict(t3="models: [], max_tool_calls: true", needle="max_tool_calls"),
        }
        for tag, case in cases.items():
            needle = case.pop("needle")
            name = f"{w.name}-{tag}"
            _refused(w, work_db, w.bench(_cfg(w, name, **case)), name, needle)

        # Control: the smallest legal max_tool_calls (0) still runs.
        name = f"{w.name}-ok"
        folder = w.only_run(w.bench(_cfg(w, name, t3="models: [], max_tool_calls: 0")), name)
        assert (folder / "recommendation.json").is_file(), (
            f"the control run wrote no recommendation in {folder}"
        )


# --------------------------------------------------------------------------- F11: k bound


def test_P2_S09_T95_k_values_above_the_documented_bound_are_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F11 (N5: k 1e9 reaches the approvable report, k 1e30 only bites at approve)."""
    with bench_world(refdb, work_db, tmp_path) as w:
        big = "1" + "0" * 30
        for tag, ks in {
            "k1001": "[1001]",
            "k1e9": "[1000000000]",
            "k1e30": f"[{big}]",
            "kmixed": "[1, 5, 1001]",
        }.items():
            name = f"{w.name}-{tag}"
            _refused(w, work_db, w.bench(_cfg(w, name, ks=ks)), name, "k_values", "1000")

        # Control: the bound itself runs.
        name = f"{w.name}-ok"
        folder = w.only_run(w.bench(_cfg(w, name, ks="[1000]")), name)
        rec = json.loads((folder / "recommendation.json").read_text(encoding="utf-8"))
        assert rec["organization"]["k"] is not None, f"k_values [1000] produced no k in {rec}"


# --------------------------------------------------------------------------- F10: tier 0 per group


def test_P2_S09_T94_by_lang_and_by_db_carry_tier_0_precision_and_coverage(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F10 (RT-48, plan step 4): the tier-0 numbers in every breakdown, own recompute (RT-11)."""
    with bench_world(refdb, work_db, tmp_path) as w:
        name = f"{w.name}-t94"
        folder = w.only_run(w.bench(_cfg(w, name)), name)
        metrics = json.loads((folder / "metrics.json").read_text(encoding="utf-8"))["organization"]
        rows = pq.read_table(folder / "predictions.parquet").to_pylist()
        assert metrics["by_lang"] and metrics["by_db"], "the report wrote empty breakdowns"
        for key in ("lang", "db"):
            for group, systems in metrics[f"by_{key}"].items():
                assert "precision" in systems["tier0"] and "coverage" in systems["tier0"], (
                    f"by_{key}[{group}].tier0 has no precision/coverage: {systems['tier0']}"
                )
                assert "accuracy" in systems["tier0"], f"by_{key}[{group}].tier0 lost its accuracy"
                # own recompute from the raw rows of that group (tier 0, run 0)
                t0 = [
                    r for r in rows if r["system"] == "tier0" and r["run"] == 0 and r[key] == group
                ]
                decided = [r for r in t0 if r["answer_match_type"] is not None]
                own_prec = sum(r["correct"] for r in decided) / len(decided) if decided else None
                own_cov = len(decided) / len(t0) if t0 else None
                assert systems["tier0"]["precision"] == own_prec, (
                    f"by_{key}[{group}] precision {systems['tier0']['precision']} != own {own_prec}"
                )
                assert systems["tier0"]["coverage"] == own_cov, (
                    f"by_{key}[{group}] coverage {systems['tier0']['coverage']} != own {own_cov}"
                )
