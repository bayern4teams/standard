"""Red team P2-S09 round 3, probe part B: attacks on the NEW validation code of 0a960db.

The fix chain (TEST 2974288 + IMPL 0a960db) closed F3/F4/F5/F8-rem/F10/F11; the byte-level
re-runs of the round-2 FAIL repros are the round-1/2 probe files re-run at head
(raw/rt3_rerun_round1.log, raw/rt3_rerun_round2.log). This file adds the new attacks:

- R3-A: the strict config schema (`_unknown_keys`): YAML-1.1 weird keys (on/off/~, int keys),
  key case, unknown keys in every tier block, wrong container types behind the unknown-key check.
- R3-B: the k bound K_MAX=1000 at 999/1000/1001/2000 and the 120-character name cap at 120/121.
- R3-C: the label validator (`_check_labels`, F5 refusals) at the shapes the T90-T95 pins miss:
  BOM, lone surrogate escapes, empty-string shapes, unknown status strings, mixed duplicate rows.
- R3-D: the early folder check: `benchmark/` a dangling symlink, a read-only ground-truth root,
  an unwritable `benchmark/` flipped DURING the run (in-process via the mutation-gate hook),
  and the 24 h bound of `_folder` with all 1440 minute stamps taken.
- R3-E: tier-0 precision/coverage of `by_lang`/`by_db` recomputed by hand from the raw rows.

Emits `RT3 <id> ...`; asserts only byte-level claims (exit shape, one `error:` line with a Fix,
no traceback, no folder, no event, number equality). Run:
`pytest -q -p no:randomly -n 0 evidence/P2-S09/redteam/test_rt3_p2s09.py -s`
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [
    str(ROOT / "tests"),
    *(str(ROOT / "tests/contract" / s) for s in ("p1_s06", "p2_s06", "p2_s08", "p2_s09", "p2_s10")),
]

import pyarrow as pa
import pyarrow.parquet as pq

from p2_s09_world import LABEL_SCHEMA, BenchWorld, bench_world, label_rows, printed
from p2_s10_world import event_count
from support.cli import run_std
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: F401


def emit(rt: str, text: str) -> None:
    print(f"RT3 {rt} {text}", flush=True)


def tb(done: Any) -> bool:
    return "Traceback" in printed(done)


def fix(done: Any) -> bool:
    return "Fix" in printed(done)


def tail(done: Any, n: int = 2) -> str:
    lines = printed(done).strip().splitlines()
    return " | ".join(lines[-n:])[:400]


def std_cfg(name: str, *, pool: Any = 50, ks: str = "[1, 5, 10]", extra: str = "",
            t1: str = "embedders: [], rerankers: []", t2: str = "models: []",
            t3: str = "models: [], max_tool_calls: 4") -> str:  # fmt: skip
    return (f"name: {name}\nentity_types: [organization]\nsplit: calibration\n"
            f"tier1: {{{t1}, pool: {pool}}}\ntier2: {{{t2}}}\ntier3: {{{t3}}}\n"
            f"k_values: {ks}\n{extra}")  # fmt: skip


def folders(w: BenchWorld) -> list[Path]:
    d = w.gt / "benchmark"
    return sorted(p for p in d.iterdir()) if d.is_dir() else []


def run_cfg(w: BenchWorld, before: list[Path], tag: str, body: str,
            ev: dict[str, int], expect_ok: bool | None = None) -> dict[str, Any]:
    p = w.env.parent / f"rt3-{tag}.yaml"
    p.write_text(body, encoding="utf-8")
    done = w.bench(p)
    now = folders(w)
    new = [f for f in now if f not in before]
    before[:] = now
    info: dict[str, Any] = {"exit": done.returncode, "tb": tb(done), "fix": fix(done), "new": new}
    lines = [ln for ln in done.stderr.splitlines() if ln.strip()]
    info["err"] = lines[0][:250] if lines else ""
    ev_now = event_count(work_db_of(w), "benchmark.run")
    info["events"] = ev_now - ev["run"]
    ev["run"] = ev_now
    metrics = None
    if new and (new[0] / "metrics.json").exists():
        metrics = json.loads((new[0] / "metrics.json").read_text())["organization"]
        rec = json.loads((new[0] / "recommendation.json").read_text())["organization"]
        info["recall"] = metrics["systems"]["tier1:lexical"]["recall_at_k"]
        info["rec_k"] = rec["k"]
    emit(tag, f"exit={done.returncode} traceback={info['tb']} fix={info['fix']} "
              f"folders+{len(new)} events+{info['events']} :: {info['err'][:180]}"
              + (f" | recall={info.get('recall')} rec_k={info.get('rec_k')}" if metrics else ""))
    if expect_ok is False:
        assert done.returncode != 0, f"{tag}: accepted (exit 0)"
        assert not info["tb"], f"{tag}: traceback instead of a refusal"
        assert info["fix"], f"{tag}: no Fix line :: {info['err']}"
        assert not new, f"{tag}: wrote folders {new}"
        assert info["events"] == 0, f"{tag}: recorded benchmark.run"
    return info


_WORK: dict[int, WorkDb] = {}


def work_db_of(w: BenchWorld) -> WorkDb:
    return _WORK[id(w)]


# ------------------------------------------------------------------------------------------ R3-A/B


def test_rt3_config_schema_and_bounds(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _WORK[id(w)] = work_db
        n = w.name[-8:]
        seen: list[Path] = []
        ev = {"run": event_count(work_db, "benchmark.run")}
        # R3-A: YAML 1.1 weird keys and key case at the strict-schema boundary.
        refuse = lambda tag, body, *names: _refuse(w, seen, tag, body, ev, *names)  # noqa: E731
        refuse("a_top_on_key", std_cfg(f"a1-{n}") + "on: 1\n", "True")
        refuse("a_top_off_key", std_cfg(f"a2-{n}") + "Off: 1\n", "False")
        refuse("a_top_null_key", std_cfg(f"a3-{n}") + "~: x\n", "None")
        refuse("a_top_int_key", std_cfg(f"a4-{n}") + "7: x\n", "7")
        refuse("a_name_case", std_cfg(f"a5-{n}").replace("name: ", "Name: "), "Name")
        refuse("a_tier1_bool_key", std_cfg(f"a6-{n}", t1="embedders: [], rerankers: [], off: 1"), "tier1")
        refuse("a_tier2_extra", std_cfg(f"a7-{n}", t2="models: [], pool: 5"), "pool", "tier2")
        refuse("a_tier3_typo", std_cfg(f"a8-{n}", t3="modelz: [], max_tool_calls: 4"), "modelz")
        refuse("a_scalar_yaml", "hello\n", "config")
        refuse("a_tier1_is_list", std_cfg(f"a9-{n}").replace(
            "tier1: {embedders: [], rerankers: [], pool: 50}", "tier1: [a]"), "config")
        refuse("a_types_scalar", std_cfg(f"a10-{n}").replace(
            "entity_types: [organization]", "entity_types: 5"), "config")
        refuse("a_k_item_map", std_cfg(f"a11-{n}", ks="[{a: 1}]"), "k_values")
        # R3-B: the K_MAX boundary — 1000 is the last legal k, 1001 refuses naming both.
        i = run_cfg(w, seen, "b_k_1000", std_cfg(f"b1-{n}", ks="[1000]"), ev)
        assert i["exit"] == 0 and "1000" in i["recall"], f"k=1000 refused: {i['err']}"
        i = run_cfg(w, seen, "b_k_1001", std_cfg(f"b2-{n}", ks="[1001]"), ev, expect_ok=False)
        assert "1001" in i["err"] and "1000" in i["err"], f"bound not named: {i['err']}"
        run_cfg(w, seen, "b_k_2000", std_cfg(f"b3-{n}", ks="[2000]"), ev, expect_ok=False)
        run_cfg(w, seen, "b_k_mixed", std_cfg(f"b4-{n}", ks="[5, 1001]"), ev, expect_ok=False)
        run_cfg(w, seen, "b_k_1000_float", std_cfg(f"b5-{n}", ks="[1000.0]"), ev, expect_ok=False)
        i = run_cfg(w, seen, "b_pool_1001_no_bound", std_cfg(f"b6-{n}", pool=1001, ks="[1]"), ev)
        assert i["exit"] == 0, f"pool 1001 refused (pool has no bound per F11 note): {i['err']}"
        # the name cap boundary: 120 legal, 121 refuses naming the cap.
        i = run_cfg(w, seen, "b_name_120", std_cfg("x" * 120, ks="[1]"), ev)
        assert i["exit"] == 0 and i["new"], "name of 120 refused or folder missing"
        i = run_cfg(w, seen, "b_name_121", std_cfg("x" * 121, ks="[1]"), ev, expect_ok=False)
        assert "121" in i["err"] and "120" in i["err"], f"name cap not named: {i['err']}"
        # duplicated YAML key: last one wins (YAML semantics; documented, not asserted against).
        i = run_cfg(w, seen, "a_dup_name_key", std_cfg(f"dup2-{n}", ks="[1]").replace(
            f"name: dup2-{n}", f"name: dup1-{n}\nname: dup2-{n}"), ev)
        emit("a_dup_name_key.note", f"YAML last-wins: run folder named by the SECOND key: "
             f"{[f.name for f in i['new']]}")


def _refuse(w: BenchWorld, seen: list[Path], tag: str, body: str, ev: dict[str, int],
            *names: str) -> None:
    i = run_cfg(w, seen, tag, body, ev, expect_ok=False)
    for key in names:
        assert key in i["err"], f"{tag}: message does not name {key}: {i['err']}"


# ------------------------------------------------------------------------------------------- R3-C


def test_rt3_label_validator_shapes(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _WORK[id(w)] = work_db
        n = w.name[-8:]
        k = [0]

        def put(rows: list[dict[str, Any]]) -> None:
            pq.write_table(pa.Table.from_pylist(rows, schema=LABEL_SCHEMA),
                           w.gt / "labels" / "organization.parquet")

        def go(tag: str, rows: list[dict[str, Any]], expect: str = "emit") -> Any:
            k[0] += 1
            w.write_labels("2.0")  # restore the planted labels first
            put(rows)
            cfg = w.env.parent / f"rt3-l{k[0]}.yaml"
            cfg.write_text(std_cfg(f"l{k[0]}-{n}"), encoding="utf-8")
            done = w.bench(cfg)
            emit(f"c_{tag}", f"exit={done.returncode} traceback={tb(done)} fix={fix(done)} "
                             f":: {tail(done)}")
            if expect == "refuse":
                assert done.returncode != 0 and not tb(done) and fix(done), f"{tag}: not a clean refusal"
            if expect == "run":
                assert done.returncode == 0, f"{tag}: exit {done.returncode} :: {tail(done)}"
            base = w.gt / "benchmark"
            fo = sorted(p for p in base.iterdir() if p.is_dir() and p.name.endswith(f"l{k[0]}-{n}")) if base.is_dir() else []
            return base / fo[-1] if fo else None

        i0 = w.planted.items[0]
        base_rows = label_rows(w.planted, "2.0")
        edit = lambda **kw: [  # noqa: E731
            {**r, **kw} if r["value_id"] == i0.value_id else r for r in base_rows]

        # BOM: in a `value` (data, must run) and in `context` (must refuse as invalid JSON).
        go("bom_value", edit(value="\ufeff" + i0.value), "emit")
        go("bom_context", edit(context="\ufeff" + json.dumps({"country": "DE"})), "refuse")
        # lone surrogate escapes: in a JSON string of context (harmless?) and of a candidate id
        # (the F5 refusal message embeds it -> a printing problem?).
        go("surrogate_in_context", edit(context=json.dumps({"note": "\ud800"})), "emit")
        amb = [
            {**r, "status": "ambiguous", "match_type": None,
             "candidates": json.dumps([{"authority": w.planted.authority, "id": "X\ud800"}])}
            if r["value_id"] == i0.value_id else r for r in base_rows
        ]
        go("surrogate_candidate_id", amb, "emit")
        # empty-string shapes the validator's `is str` checks cannot see.
        go("empty_value", edit(value=""), "emit")
        go("empty_authority_id", edit(authority_id=""), "refuse")
        go("empty_candidates_list", [
            {**r, "status": "ambiguous", "match_type": None, "candidates": "[]"}
            if r["value_id"] == i0.value_id else r for r in base_rows], "emit")
        # status vocabulary: an unknown status string is not in the validator's checks.
        go("status_capital_L", edit(status="Labeled"), "emit")
        go("status_typo", edit(status="lablled"), "emit")
        # duplicate value_id rows with MIXED statuses (priority invalid > ambiguous > labeled).
        dup = base_rows + [{**base_rows[0], "status": "ambiguous", "authority": None,
                            "authority_id": None, "authority_version": None, "match_type": None,
                            "candidates": json.dumps([{"authority": w.planted.authority,
                                                       "id": w.planted.items[1].concept}])}]
        fo = go("dup_mixed_status", dup, "emit")
        if fo:
            rows = pq.read_table(fo / "predictions.parquet").to_pylist()
            r0 = [r for r in rows if r["system"] == "tier1:lexical" and r["run"] == 0
                  and r["value_id"] == i0.value_id][0]
            emit("c_dup_mixed_status.detail",
                 f"gold of the labeled+ambiguous duplicate = {r0['gold_entities']}"
                 f" (own: the ambiguous candidate maps to the decoy; the C0 label of the same "
                 f"value_id is dropped by the status priority)")

        # the empty-candidates item: does it silently leave the recall denominator?
        fo = go("empty_candidates_metrics", [
            {**r, "status": "ambiguous", "match_type": None, "candidates": "[]"}
            if r["value_id"] == i0.value_id else r for r in base_rows], "emit")
        if fo:
            m = json.loads((fo / "metrics.json").read_text())["organization"]
            rows = pq.read_table(fo / "predictions.parquet").to_pylist()
            t1 = [r for r in rows if r["system"] == "tier1:lexical" and r["run"] == 0]
            with_gold = sum(1 for r in t1 if any(e is not None for e in r["gold_entities"]))
            emit("c_empty_candidates_metrics.detail",
                 f"items={m['items']} rows={len(t1)} with_gold={with_gold} "
                 f"recall={m['systems']['tier1:lexical']['recall_at_k']} "
                 f"(own: the empty-candidates item is dropped from the recall denominator "
                 f"silently: F5-family)" if with_gold != len(t1) else
                 f"items={m['items']} all rows have gold")


# ------------------------------------------------------------------------------------------- R3-D


def test_rt3_output_folder_attacks(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _WORK[id(w)] = work_db
        n = w.name[-8:]
        seen: list[Path] = []
        ev = {"run": event_count(work_db, "benchmark.run")}
        bench = w.gt / "benchmark"

        def cfg_body(tag: str) -> str:
            return std_cfg(f"{tag}-{n}", ks="[1]")

        # benchmark/ a DANGLING symlink: mkdir must refuse cleanly (no FileExistsError traceback).
        bench.symlink_to(tmp_path / "nowhere")
        i = run_cfg(w, seen, "d_benchmark_dangling_link", cfg_body("d1"), ev, expect_ok=False)
        emit("d_benchmark_dangling_link.msg", f"first line: {i['err'][:200]}")
        bench.unlink()

        # the ground-truth root itself read-only: benchmark/ cannot even be created.
        gt_mode = (w.gt.stat().st_mode & 0o777)
        w.gt.chmod(0o555)
        try:
            run_cfg(w, seen, "d_gt_readonly", cfg_body("d2"), ev, expect_ok=False)
        finally:
            w.gt.chmod(gt_mode)

        # permission flip DURING the run: the mutation-gate in-process hook lets the probe chmod
        # benchmark/ read-only at the exact instant before report.write (an environmental race:
        # another process or a cron chmod mid-run; the harness's own diff never schedules it).
        import standard.bench.report as rep

        orig = rep.write

        def flipper(*args: Any, **kw: Any) -> None:
            bench.chmod(0o500)
            try:
                orig(*args, **kw)
            finally:
                bench.chmod(0o755)

        rep.write = flipper  # type: ignore[assignment]
        os.environ["MUTANT_UNDER_TEST"] = "1"  # run_std's mutation-gate hook: in-process CLI
        try:
            p = w.env.parent / "rt3-d3.yaml"
            p.write_text(cfg_body("d3"), encoding="utf-8")
            done = run_std(["bench", "run", "--config", str(p)], w.env)
            emit("d_midrun_permission_flip", f"in-process; exit={done.returncode} "
                 f"traceback={tb(done)} fix={fix(done)} :: {tail(done)}")
        finally:
            os.environ.pop("MUTANT_UNDER_TEST", None)
            rep.write = orig  # type: ignore[assignment]
            bench.chmod(0o755)

        # every minute stamp taken: the 24 h bound of _folder refuses with a Fix, no traceback.
        stamps = datetime.now(UTC)
        for _ in range(1440):
            (bench / f"{stamps:%Y%m%d-%H%M}-full-{n}").mkdir()
            stamps += timedelta(minutes=1)
        seen[:] = folders(w)
        ev["run"] = event_count(work_db, "benchmark.run")
        i = run_cfg(w, seen, "d_all_stamps_taken", std_cfg(f"full-{n}", ks="[1]"), ev,
                    expect_ok=False)
        assert "24" in i["err"] or "stamp" in i["err"], f"bound message: {i['err']}"


# ------------------------------------------------------------------------------------------- R3-E


def test_rt3_tier0_group_coverage_hand(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _WORK[id(w)] = work_db
        done = w.bench(w.config(name=f"{w.name}-cov"))
        folder = w.only_run(done, name=f"{w.name}-cov")
        m = json.loads((folder / "metrics.json").read_text())["organization"]
        rows = pq.read_table(folder / "predictions.parquet").to_pylist()

        def own_tier0(sub: list[dict[str, Any]]) -> tuple[float | None, float | None]:
            items = {r["value_id"]: r for r in sub
                     if r["run"] == 0 and r["system"] == "tier0"}
            decided = [r for r in items.values() if r["answer_match_type"] is not None]

            def right(r: dict[str, Any]) -> bool:
                if r["gold_status"] == "invalid":
                    return r["answer_match_type"] == "invalid"
                pairs = zip(r["gold_entities"], r["gold_match_types"], strict=True)
                return any(e == r["answer_entity"] and mm == r["answer_match_type"]
                           for e, mm in pairs)

            return ((sum(map(right, decided)) / len(decided)) if decided else None,
                    (len(decided) / len(items)) if items else None)

        # type level (X01 pins 2/3 and 3/5; recompute anyway)
        p_own, c_own = own_tier0(rows)
        emit("e_tier0_type", f"file={m['tier0']} own=({p_own}, {c_own})")
        assert abs(m["tier0"]["precision"] - p_own) < 1e-12
        assert abs(m["tier0"]["coverage"] - c_own) < 1e-12
        # per language group and per database: the F10 claim, by own arithmetic.
        bad = []
        for key in ("lang", "db"):
            for g, systems in m[f"by_{key}"].items():
                sub = [r for r in rows if r[key] == g]
                p_own, c_own = own_tier0(sub)
                got = systems.get("tier0", {})
                emit(f"e_by_{key}", f"group={g!r} file={got} own=(precision={p_own}, coverage={c_own}) "
                     f"accuracy={got.get('accuracy')}")
                for field, want in (("precision", p_own), ("coverage", c_own)):
                    if want is None:
                        if got.get(field) is not None:
                            bad.append((key, g, field, got.get(field), want))
                    elif got.get(field) is None or abs(got[field] - want) > 1e-12:
                        bad.append((key, g, field, got.get(field), want))
        emit("e_tier0_groups", f"disagreements={bad}")
        assert not bad
