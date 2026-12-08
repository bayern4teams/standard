"""P2-S09 fix round 3 (REDTEAM F12, F13, F14, F15): the residues of the round-2 validators.

Spec: 30-phase-2.md P2-S09 with ground-truth-guide.md §5/§6 as the label-format spec and the
round-3 red-team wording (evidence/P2-S09/REDTEAM.md; repros lifted from
`redteam/test_rt3_p2s09.py` N5/N6/N7/N9, pinned here).

- F13: a lone surrogate escape (a `\\udXXX` inside a JSON string of `context` or of a
  `candidates` id) survives `json.loads` as an unencodable character and dies mid-run in a raw
  `UnicodeEncodeError` at the first SQL dump. Like the NUL check, it is refused at label load,
  naming the file, the line and the field.
- F14: ground-truth-guide §5: `candidates` for `ambiguous` is ">=2 {authority, id}" - an
  ambiguous label with no candidates is not a valid label shape. It is refused at load naming
  the item, not benchmarked as an item that silently leaves the recall denominator (F5's class).
  One candidate stays an owner item (N8/O3); this test pins the empty and the null shape.
- F15: `status` is an enum (guide §5: `labeled`, `ambiguous`, `invalid`, `skip_unreadable`);
  anything else - a typo like `lablled`, a wrong case like `Labeled` - is refused by name, the
  same principle as the unknown config key of F8: a typo must not silently relabel gold semantics.
- F12: a dangling symlink at `benchmark/` already refuses before the run, but the Fix names the
  wrong remedy (writability). The message names the symlink; removing it lets the run write.

A refused run exits non-zero with one `error:` line carrying a `Fix:`, no traceback, no report
folder and no `benchmark.run` event.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from p2_s09_world import LABEL_SCHEMA, BenchWorld, bench_world, label_rows, printed
from p2_s10_world import event_count
from support.containers import PgServer, WorkDb


def _cfg(w: BenchWorld, name: str) -> Path:
    path = w.env.parent / f"cfg-{name}.yaml"
    path.write_text(
        f"name: {name}\nentity_types: [organization]\nsplit: calibration\n"
        "tier1: {embedders: [], rerankers: [], pool: 50}\ntier2: {models: []}\n"
        "tier3: {models: [], max_tool_calls: 4}\nk_values: [1, 5, 10]\n",
        encoding="utf-8",
    )
    return path


def _refused(w: BenchWorld, work_db: WorkDb, done: Any, name: str, *needles: str) -> str:
    """A refused run: one `error:` line with a Fix, no traceback, no folder, no event."""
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


def _put_labels(w: BenchWorld, rows: list[dict[str, Any]]) -> None:
    pq.write_table(
        pa.Table.from_pylist(rows, schema=LABEL_SCHEMA),
        w.gt / "labels" / "organization.parquet",
    )


# --------------------------------------------------------------------------- F13: lone surrogates


def test_P2_S09_T96_lone_surrogate_escapes_are_refused_at_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F13 (RT3 N5: c_surrogate_in_context, c_surrogate_candidate_id -> UnicodeEncodeError)."""
    with bench_world(refdb, work_db, tmp_path) as w:
        base = label_rows(w.planted, "2.0")
        i0 = w.planted.items[0].value_id

        # (a) a lone surrogate inside a JSON string of `context` (reaches the tier-1 SQL).
        rows = [{**r, "context": json.dumps({"note": "\ud800"})} for r in base]
        _put_labels(w, rows)
        name = f"{w.name}-surctx"
        _refused(
            w,
            work_db,
            w.bench(_cfg(w, name)),
            name,
            "labels/organization.parquet",
            "line",
            "context",
            "surrogate",
        )

        # (b) a lone surrogate in an ambiguous candidate id (reaches MAP_SQL).
        rows = [
            {
                **r,
                "status": "ambiguous",
                "match_type": None,
                "candidates": json.dumps(
                    [
                        {"authority": w.planted.authority, "id": "X\ud800"},
                        {"authority": w.planted.authority, "id": w.planted.items[1].concept},
                    ]
                ),
            }
            if r["value_id"] == i0
            else r
            for r in base
        ]
        _put_labels(w, rows)
        name = f"{w.name}-surcand"
        _refused(
            w,
            work_db,
            w.bench(_cfg(w, name)),
            name,
            "labels/organization.parquet",
            "line",
            "candidates",
            "surrogate",
        )

        # Control: the untouched labels still run.
        w.write_labels("2.0")
        name = f"{w.name}-ok"
        folder = w.only_run(w.bench(_cfg(w, name)), name)
        assert (folder / "run.json").is_file(), f"the control run wrote no report in {folder}"


# ------------------------------------------------------------------- F14: ambiguous, no candidates


def test_P2_S09_T97_ambiguous_without_candidates_is_refused_at_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F14 (RT3 N6: c_empty_candidates_list exit 0, item silently leaves the denominator)."""
    with bench_world(refdb, work_db, tmp_path) as w:
        base = label_rows(w.planted, "2.0")
        i0 = w.planted.items[0].value_id

        for tag, cands in (("empty", "[]"), ("null", None)):
            rows = [
                {**r, "status": "ambiguous", "match_type": None, "candidates": cands}
                if r["value_id"] == i0
                else r
                for r in base
            ]
            _put_labels(w, rows)
            name = f"{w.name}-nocand-{tag}"
            _refused(w, work_db, w.bench(_cfg(w, name)), name, i0, "candidates")

        # Control: an ambiguous row WITH candidates (the guide's shape) still runs, and a
        # skip_unreadable row stays outside the items without a refusal.
        rows = [
            {
                **r,
                "status": "ambiguous",
                "match_type": None,
                "candidates": json.dumps(
                    [
                        {"authority": w.planted.authority, "id": w.planted.items[1].concept},
                        {"authority": w.planted.authority, "id": w.planted.items[2].concept},
                    ]
                ),
            }
            if r["value_id"] == i0
            else r
            for r in base
        ] + [{**base[0], "status": "skip_unreadable"}]
        _put_labels(w, rows)
        name = f"{w.name}-ok"
        folder = w.only_run(w.bench(_cfg(w, name)), name)
        assert (folder / "predictions.parquet").is_file(), (
            f"the control run wrote no predictions in {folder}"
        )


# ------------------------------------------------------------------------ F15: status vocabulary


def test_P2_S09_T98_statuses_outside_the_guide_vocabulary_are_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F15 (RT3 N7: status_capital_L, status_typo benchmarked as `labeled`, exit 0)."""
    with bench_world(refdb, work_db, tmp_path) as w:
        base = label_rows(w.planted, "2.0")
        for tag, status in (("cap", "Labeled"), ("typo", "lablled"), ("empty", "")):
            rows = [{**r, "status": status} for r in base]  # authority ids stay valid
            _put_labels(w, rows)
            name = f"{w.name}-status-{tag}"
            _refused(
                w,
                work_db,
                w.bench(_cfg(w, name)),
                name,
                "labels/organization.parquet",
                "line",
                "status",
                status,
                "skip_unreadable",
            )

        # Control: `skip_unreadable` is in the vocabulary and passes (labeled, invalid and
        # ambiguous are covered by the base rows and T97's control).
        rows = base + [{**base[0], "status": "skip_unreadable"}]
        _put_labels(w, rows)
        name = f"{w.name}-ok"
        folder = w.only_run(w.bench(_cfg(w, name)), name)
        assert (folder / "run.json").is_file(), f"the control run wrote no report in {folder}"


# ------------------------------------------------------------------ F12: the dangling-symlink Fix


def test_P2_S09_T99_dangling_benchmark_symlink_refuses_naming_the_symlink(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """F12 (RT3 N9: refuse ok, but `(File exists)` + `Fix: make the ground-truth folder
    writable` - the ground truth IS writable; the link cannot be mkdir'd over)."""
    with bench_world(refdb, work_db, tmp_path) as w:
        bench = w.gt / "benchmark"
        bench.symlink_to(tmp_path / "nowhere")
        name = f"{w.name}-link"
        msg = _refused(w, work_db, w.bench(_cfg(w, name)), name, "benchmark", "symlink")
        assert "writable" not in msg, f"the Fix names the wrong remedy again: {msg}"
        assert bench.is_symlink(), "the refused run touched the symlink"
        assert not (tmp_path / "nowhere").exists(), "the run wrote through the symlink"

        # Control: with the symlink removed the same config runs and writes its report.
        bench.unlink()
        folder = w.only_run(w.bench(_cfg(w, name)), name)
        assert (folder / "run.json").is_file(), f"the control run wrote no report in {folder}"
