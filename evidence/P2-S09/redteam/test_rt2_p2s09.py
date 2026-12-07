"""Red team P2-S09 round 2, probe part A: the fixed region itself (0c30cee: `load_config` range
checks for `k_values` and `pool`, `_is_count`). Independent of the fix tests X04-X06: attacks the
validator's YAML surface (bool synonyms, int literals, scientific floats, wrong containers), the
missing upper bound, `pool < k` and what the fix does NOT cover (adjacent unchecked keys).
Emits `RT2 <id> ...` and asserts only byte-level claims about refusals (exit non-zero, one
`error:` line naming the key with a Fix, no traceback, no report folder, no benchmark.run event).
Run: pytest -q -p no:randomly -n 0 evidence/P2-S09/redteam/test_rt2_p2s09.py -s
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [
    str(ROOT / "tests"),
    *(str(ROOT / "tests/contract" / s) for s in ("p1_s06", "p2_s06", "p2_s08", "p2_s09", "p2_s10")),
]

from p2_s09_world import BenchWorld, bench_world, printed
from p2_s10_world import approve_args, event_count, owner_run
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: F401


def emit(rt: str, text: str) -> None:
    print(f"RT2 {rt} {text}", flush=True)


def std_cfg(name: str, *, pool: str = "50", ks: str = "[1, 5, 10]", extra: str = "") -> str:
    return (
        f"name: {name}\nentity_types: [organization]\nsplit: calibration\n"
        f"tier1: {{embedders: [], rerankers: [], pool: {pool}}}\ntier2: {{models: []}}\n"
        f"tier3: {{models: [], max_tool_calls: 4}}\nk_values: {ks}\n{extra}"
    )


def folders(w: BenchWorld) -> list[Path]:
    d = w.gt / "benchmark"
    return sorted(p for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def run_cfg(w: BenchWorld, work_db: WorkDb, before: list[Path], tag: str, body: str) -> dict[str, Any]:
    p = w.env.parent / f"rt2-{tag}.yaml"
    p.write_text(body, encoding="utf-8")
    done = w.bench(p)
    shown = printed(done)
    all_now = folders(w)
    new = [f for f in all_now if f not in before]
    before[:] = all_now
    info: dict[str, Any] = {"exit": done.returncode, "tb": "Traceback" in shown, "folders": new}
    lines = [ln for ln in done.stderr.splitlines() if ln.strip()]
    info["err_line"] = lines[0][:200] if lines else ""
    if new:
        m = json.loads((new[0] / "metrics.json").read_text())["organization"]["systems"]["tier1:lexical"]
        rec = json.loads((new[0] / "recommendation.json").read_text())["organization"]
        info["recall"] = m["recall_at_k"]
        info["smallest"] = m["smallest_k"]
        info["cap"] = m["cap"]
        info["rec_k"] = rec["k"]
    emit(tag, f"exit={done.returncode} traceback={info['tb']} folders+{len(new)} :: {info['err_line'][:150]}"
         + (f" | recall={info.get('recall')} smallest={info.get('smallest')} cap={info.get('cap')} rec_k={info.get('rec_k')}" if new else ""))
    return info


def refuse(w: BenchWorld, work_db: WorkDb, before: list[Path], tag: str, body: str, key: str) -> None:
    info = run_cfg(w, work_db, before, tag, body)
    assert info["exit"] != 0, f"{tag}: accepted (exit 0)"
    assert not info["tb"], f"{tag}: traceback"
    assert not info["folders"], f"{tag}: wrote a report folder {info['folders']}"
    assert "Fix:" in info["err_line"] and info["err_line"].startswith("error:"), f"{tag}: bad line {info['err_line']}"
    assert key in info["err_line"], f"{tag}: message does not name {key}: {info['err_line']}"
    assert event_count(work_db, "benchmark.run") == 0, f"{tag}: recorded benchmark.run"


def test_rt2_fixed_region_yaml_surface(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        base = w.name[-8:]
        seen: list[Path] = []
        # N1: YAML 1.1 bool synonyms in k_values and pool (bool is int in Python; _is_count must refuse).
        for tag, ks in {"n1_k_yes": "[yes]", "n1_k_no": "[no]", "n1_k_on": "[on]", "n1_k_off": "[Off]"}.items():
            refuse(w, work_db, seen, tag, std_cfg(f"n1-{base}", ks=ks), "k_values")
        refuse(w, work_db, seen, "n1_pool_on", std_cfg(f"n1p-{base}", pool="on", ks="[1]"), "pool")
        # N2: scientific / edge floats ([1.9] and [null] were the fix tests'; these are new shapes).
        for tag, ks in {"n2_e3": "[1.0e3]", "n2_dot5": "[.5]", "n2_trail": "[3.]", "n2_nan": "[.nan]"}.items():
            refuse(w, work_db, seen, tag, std_cfg(f"n2-{base}", ks=ks), "k_values")
        refuse(w, work_db, seen, "n2_pool_e1", std_cfg(f"n2p-{base}", pool="1.0e1", ks="[1]"), "pool")
        # N3: wrong containers (the fix tests use scalar shapes only).
        refuse(w, work_db, seen, "n3_ks_map", std_cfg(f"n3a-{base}", ks="{a: 1}"), "k_values")
        refuse(w, work_db, seen, "n3_ks_nested", std_cfg(f"n3b-{base}", ks="[[1, 2]]"), "k_values")
        refuse(w, work_db, seen, "n3_ks_str", std_cfg(f"n3c-{base}", ks="'1,5'"), "k_values")
        refuse(w, work_db, seen, "n3_pool_str", std_cfg(f"n3d-{base}", pool="'abc'", ks="[1]"), "pool")
        refuse(w, work_db, seen, "n3_pool_map", std_cfg(f"n3e-{base}", pool="{a: 1}", ks="[1]"), "pool")
        # N4: YAML 1.1 int literal forms accepted as the integer they mean (byte check of the value).
        i = run_cfg(w, work_db, seen, "n4_k_hex", std_cfg(f"n4a-{base}", ks="[0x2]"))
        assert i["exit"] == 0 and "2" in i["recall"], f"0x2 k not accepted as 2: {i}"
        i = run_cfg(w, work_db, seen, "n4_pool_bin", std_cfg(f"n4b-{base}", pool="0b101", ks="[1]"))
        assert i["exit"] == 0, "0b101 pool refused"
        i = run_cfg(w, work_db, seen, "n4_pool_oct", std_cfg(f"n4c-{base}", pool="010", ks="[1]"))
        assert i["exit"] == 0, "010 pool refused"
        i = run_cfg(w, work_db, seen, "n4_k_underscore", std_cfg(f"n4d-{base}", ks="[1_0]"))
        assert i["exit"] == 0 and "10" in i["recall"], f"1_0 not handled as YAML 1.1 int 10: {i}"
        i = run_cfg(w, work_db, seen, "n4_pool_under", std_cfg(f"n4e-{base}", pool="1_000", ks="[1]"))
        assert i["exit"] == 0, "1_000 pool refused"


def test_rt2_no_upper_bound_and_pool_lt_k(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        base = w.name[-8:]
        seen: list[Path] = []
        # N5: no upper bound — a huge k and a huge pool run and flow into the approvable report.
        i = run_cfg(w, work_db, seen, "n5_k_1e9", std_cfg(f"n5a-{base}", ks="[1000000000]"))
        assert i["exit"] == 0, f"huge k refused (not today): {i}"
        i = run_cfg(w, work_db, seen, "n5_pool_1e12", std_cfg(f"n5b-{base}", pool="1000000000000"))
        assert i["exit"] == 0, f"huge pool refused (not today): {i}"
        # N5b: k above the policy column's bigint range: the run still succeeds, approve must fail.
        i = run_cfg(w, work_db, seen, "n5_k_1e30", std_cfg(f"n5c-{base}", ks=f"[{'1' + '0' * 30}]"))
        assert i["exit"] == 0, f"k=1e30 refused (unexpected): {i}"
        assert i["rec_k"] == 10**30
        code, shown = owner_run(w.env, approve_args(i["folders"][0], "organization"))
        emit("n5_k_1e30.approve", f"exit={code} traceback={'Traceback' in shown} "
             f"fix={'Fix' in shown} :: {' | '.join(shown.strip().splitlines()[-2:])[:300]}")
        # N6: pool smaller than the largest k (the owner item; observation of what happens).
        i = run_cfg(w, work_db, seen, "n6_pool3_ks50", std_cfg(f"n6-{base}", pool="3", ks="[1, 5, 50]"))
        assert i["exit"] == 0, "pool < k was refused (unexpected)"
        # N7: what the fix does NOT cover (adjacent keys, F8's rest): negative max_tool_calls and
        # unknown keys are still accepted by the same validator.
        i = run_cfg(w, work_db, seen, "n7_mtc_negative", std_cfg(f"n7a-{base}", extra="")
                    .replace("max_tool_calls: 4", "max_tool_calls: -3"))
        assert i["exit"] == 0, "max_tool_calls -3 refused (unexpected)"
        i = run_cfg(w, work_db, seen, "n7_unknown_keys", std_cfg(f"n7b-{base}", extra="error_target: 0.5\npoool: 3\n"))
        assert i["exit"] == 0, "unknown keys refused (unexpected)"
