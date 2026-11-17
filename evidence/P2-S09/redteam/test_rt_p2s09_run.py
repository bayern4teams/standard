"""Red-team probes of P2-S09, round 1, part B: `std bench run` end to end on the P2-S09 planted
organization world (real CLI, real migrated work DB, real reference DB with planted rows; the only fake
is the LLM HTTP server of the P2-S08 tests, the network boundary). Not a contract test. Small fixtures
only (never `refdb_loaded`). Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P2-S09/redteam/test_rt_p2s09_run.py -s`.
Every probe prints `RT <id> ...`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

import psycopg
import pyarrow as pa
import pyarrow.parquet as pq

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "tests"), *(str(ROOT / "tests/contract" / s) for s in ("p1_s06", "p2_s06", "p2_s08", "p2_s09", "p2_s10"))]

from p2_s09_world import LABEL_SCHEMA, BenchWorld, bench_world, label_rows  # noqa: E402
from p2_s10_world import approve_args, owner_run  # noqa: E402
from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401


def emit(rt: str, text: str) -> None:
    print(f"RT {rt} {text}", flush=True)


def tail(done: Any, n: int = 3) -> str:
    text = (done.stdout + done.stderr).strip().splitlines()
    return " | ".join(text[-n:])[:600]


def tb(done: Any) -> bool:
    return "Traceback" in (done.stdout + done.stderr)


def fix(done: Any) -> bool:
    return "Fix" in (done.stdout + done.stderr)


def folders(w: BenchWorld) -> list[str]:
    d = w.gt / "benchmark"
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def counts(url: str, schemas: tuple[str, ...]) -> dict[str, int]:
    with psycopg.connect(url, autocommit=True) as c:
        tabs = c.execute(
            "SELECT table_schema, table_name FROM information_schema.tables WHERE table_type='BASE TABLE' "
            "AND table_schema = ANY(%s) ORDER BY 1, 2", [list(schemas)]).fetchall()  # fmt: skip
        return {f"{s}.{t}": c.execute(f'SELECT count(*) FROM "{s}"."{t}"').fetchone()[0] for s, t in tabs}  # type: ignore[index]


def diff(a: dict[str, int], b: dict[str, int]) -> dict[str, tuple[int, int]]:
    return {k: (a.get(k, 0), b.get(k, 0)) for k in sorted(a | b) if a.get(k) != b.get(k)}


def write_cfg(w: BenchWorld, name: str, body: str) -> Path:
    p = w.env.parent / f"{name}.yaml"
    p.write_text(body, encoding="utf-8")
    return p


def std_cfg(name: str, *, split: str = "calibration", pool: Any = 50, ks: str = "[1, 5, 10]", extra: str = "",
            types: str = "[organization]", t1: str = "embedders: [], rerankers: []", t2: str = "models: []",
            t3: str = "models: [], max_tool_calls: 4") -> str:  # fmt: skip
    return (f"name: {name}\nentity_types: {types}\nsplit: {split}\ntier1: {{{t1}, pool: {pool}}}\n"
            f"tier2: {{{t2}}}\ntier3: {{{t3}}}\nk_values: {ks}\n{extra}")  # fmt: skip


def rjson(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def put_labels(w: BenchWorld, rows: list[dict[str, Any]], schema: pa.Schema = LABEL_SCHEMA) -> None:
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), w.gt / "labels" / "organization.parquet")


def put_split(w: BenchWorld, cal: list[str], test: list[str]) -> None:
    (w.gt / "splits" / "organization.json").write_text(json.dumps({"calibration": cal, "test": test}), encoding="utf-8")


def restore(w: BenchWorld) -> None:
    w.write_labels("2.0")
    put_split(w, w.calibration_ids, w.final_ids)


def rerun(w: BenchWorld, name: str, body: str, *extra: str) -> Any:
    return w.bench(write_cfg(w, name, body), *extra)


# --------------------------------------------------------------------------------------------------


def test_rt_baseline_independent_sql_determinism_readonly_and_approve(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        ref_url, work_url = refdb.admin_url("stdref"), work_db.admin_url()
        before = (counts(ref_url, ("ref",)), counts(work_url, ("work",)))
        d1 = w.bench(w.config(name=f"{w.name}-a"))
        after = (counts(ref_url, ("ref",)), counts(work_url, ("work",)))
        emit("R1.run", f"exit={d1.returncode} {tail(d1, 1)}")
        emit("R4.readonly.ref_tables_changed", f"{diff(before[0], after[0])}")
        emit("R4.readonly.work_tables_changed", f"{diff(before[1], after[1])}")
        f1 = w.runs(f"{w.name}-a")[0]
        emit("R4.files", f"{sorted(p.name for p in f1.iterdir())}")

        # D1 claim 1: gold entities of predictions = own SQL (label authority_id -> concept -> current exact entity)
        preds = pq.read_table(f1 / "predictions.parquet").to_pylist()
        with psycopg.connect(ref_url, autocommit=True) as c:
            bad = []
            for item in w.planted.items:
                if item.concept is None:
                    continue
                sql = c.execute(
                    "SELECT m.entity_id FROM ref.external_concept k JOIN ref.authority a USING (authority_id) "
                    "JOIN ref.entity_external_map m ON m.concept_id=k.concept_id "
                    "WHERE a.code=%s AND k.external_id=%s AND m.valid_to IS NULL AND m.match_type='exact'",
                    [w.planted.authority, item.concept]).fetchall()  # fmt: skip
                got = sorted({e for r in preds if r["value_id"] == item.value_id and r["system"] == "tier0" for e in r["gold_entities"]})
                if item.index in (0, 1, 3, 4) and got != sorted(r[0] for r in sql):
                    bad.append((item.value_id, got, sql))
            emit("R1.sql_gold_entities", f"disagreements gold vs own SQL: {bad}")
            # D1 claim 2: tier-0 answers = exact normalised-name lookup in ref.entity_name
            t0 = {r["value_id"]: r for r in preds if r["system"] == "tier0"}
            exp = {}
            for item in w.planted.items:
                hit = c.execute("SELECT entity_id FROM ref.entity_name WHERE entity_type='organization' AND norm_name=%s", [item.value.lower()]).fetchall()
                exp[item.value_id] = sorted(h[0] for h in hit)
            emit("R1.sql_tier0", " ".join(f"{k[-1]}:answer={t0[k]['answer_entity']},type={t0[k]['answer_match_type']},sql_name_hit={exp[k]}" for k in w.calibration_ids))
        # own metric recomputation from predictions.parquet (raw rows, own code)
        m = rjson(f1 / "metrics.json")["organization"]
        t0rows = [r for r in preds if r["system"] == "tier0" and r["run"] == 0]
        decided = [r for r in t0rows if r["answer_match_type"] is not None]
        own_prec = sum(1 for r in decided if r["answer_entity"] in r["gold_entities"] or (r["gold_status"] == "invalid" and r["answer_match_type"] == "invalid")) / len(decided)
        emit("R1.recompute", f"metrics.json tier0={m['tier0']}  own precision={own_prec} coverage={len(decided)/len(t0rows)}  recall={m['systems']['tier1:lexical']['recall_at_k']} smallest_k={m['systems']['tier1:lexical']['smallest_k']} cap={m['systems']['tier1:lexical']['cap']}")
        t1 = [r for r in preds if r["system"] == "tier1:lexical"]
        has = [r for r in t1 if any(e is not None for e in r["gold_entities"])]
        for k in (1, 5, 10):
            own = sum(any(e in r["gold_entities"] for e in r["candidates"][:k]) for r in has) / len(has)
            emit("R1.recompute.recall", f"k={k} own={own} file={m['systems']['tier1:lexical']['recall_at_k'][str(k)]}")

        # R2 determinism: same input, second run
        d2 = w.bench(w.config(name=f"{w.name}-a"))
        f2 = [p for p in w.runs(f"{w.name}-a") if p != f1][0]
        emit("R2.second_folder", f"{f1.name} then {f2.name}")
        for n in ("metrics.json", "recommendation.json", "report.md", "predictions.parquet", "run.json"):
            emit("R2.determinism", f"{n}: byte-identical={(f1 / n).read_bytes() == (f2 / n).read_bytes()}")
        ja, jb = rjson(f1 / "run.json"), rjson(f2 / "run.json")
        emit("R2.run_json_diff_keys", f"{[k for k in ja if ja[k] != jb[k]]}")
        ma, mb = rjson(f1 / "metrics.json")["organization"], rjson(f2 / "metrics.json")["organization"]
        emit("R2.metrics_diff", f"{[k for k in ma if ma[k] != mb[k]]} speed1={ma['speed']['tier0']} speed2={mb['speed']['tier0']}")
        raw = (f1 / "recommendation.json").read_bytes()
        emit("R2.format", f"trailing newline={raw.endswith(bytes([10]))} keys sorted={list(json.loads(raw)['organization']) == sorted(json.loads(raw)['organization'])} utf8_ascii={raw.isascii()}")
        emit("R2.sha_scope", f"recommendation sha8 f1={hashlib.sha256(raw).hexdigest()[:8]} f2={hashlib.sha256((f2/'recommendation.json').read_bytes()).hexdigest()[:8]}")

        # R2b tamper matrix on copies, then approve
        rec = rjson(f1 / "recommendation.json")["organization"]
        emit("R2.rec", f"{rec}")
        before_v = lambda: psycopg.connect(work_url, autocommit=True).execute("SELECT count(*) FROM work.match_policy_version").fetchone()[0]  # noqa: E731
        base_v = before_v()

        def tamper(tag: str, fn: Any, resign: bool = False) -> None:
            d = tmp_path / f"tamper-{tag}"
            shutil.copytree(f1, d)
            fn(d)
            if resign:
                run = rjson(d / "run.json")
                run["sha256"] = {n: hashlib.sha256((d / n).read_bytes()).hexdigest() for n in ("metrics.json", "recommendation.json")}
                (d / "run.json").write_text(json.dumps(run), encoding="utf-8")
            code, shown = owner_run(w.env, approve_args(d, "organization"))
            last = " | ".join(shown.strip().splitlines()[-2:])[:300]
            emit(f"R2.tamper.{tag}", f"exit={code} versions+{before_v() - base_v} traceback={'Traceback' in shown} fix={'Fix' in shown} :: {last}")

        def edit(name: str, f: Any) -> Any:
            def go(d: Path) -> None:
                j = json.loads((d / name).read_text(encoding="utf-8"))
                f(j)
                (d / name).write_text(json.dumps(j, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            return go

        tamper("metrics_number", edit("metrics.json", lambda j: j["organization"]["tier0"].update(precision=1.0)))
        tamper("rec_k", edit("recommendation.json", lambda j: j["organization"].update(k=999)))
        tamper("append_newline", lambda d: (d / "recommendation.json").write_bytes((d / "recommendation.json").read_bytes() + b"\n"))
        tamper("swap_shas", lambda d: (d / "run.json").write_text(json.dumps({**rjson(d / "run.json"), "sha256": {"metrics.json": rjson(d / "run.json")["sha256"]["recommendation.json"], "recommendation.json": rjson(d / "run.json")["sha256"]["metrics.json"]}}), encoding="utf-8"))
        tamper("missing_rec", lambda d: (d / "recommendation.json").unlink())
        tamper("missing_run", lambda d: (d / "run.json").unlink())
        tamper("run_not_json", lambda d: (d / "run.json").write_text("{", encoding="utf-8"))
        tamper("sha_nan_text", lambda d: (d / "run.json").write_text('{"sha256": NaN}', encoding="utf-8"))
        # a forger who also recomputes run.json (LIMIT: sha256 is an integrity check, not authentication)
        tamper("resigned_missing_type", edit("recommendation.json", lambda j: j.pop("organization")), resign=True)
        tamper("resigned_swapped_type", edit("recommendation.json", lambda j: j.update(location=j.pop("organization"))), resign=True)
        tamper("resigned_extra_keys", edit("recommendation.json", lambda j: j["organization"].update(evil="x", enabled_tiers=[0, 1, 2])), resign=True)
        tamper("resigned_k_nan", lambda d: (d / "recommendation.json").write_text((d / "recommendation.json").read_text().replace('"k":', '"k": NaN, "k_orig":')), resign=True)
        tamper("resigned_band_nan", edit("recommendation.json", lambda j: j["organization"].update(tier3_band_low=float("nan"), tier3_band_high=float("inf"))), resign=True)
        tamper("resigned_k_huge", edit("recommendation.json", lambda j: j["organization"].update(k=10**30)), resign=True)
        tamper("resigned_k_zero", edit("recommendation.json", lambda j: j["organization"].update(k=0)), resign=True)
        tamper("resigned_k_negative", edit("recommendation.json", lambda j: j["organization"].update(k=-7)), resign=True)
        tamper("resigned_tiers_empty", edit("recommendation.json", lambda j: j["organization"].update(enabled_tiers=[])), resign=True)

        # R2c end to end: the real report, approved
        code, shown = owner_run(w.env, approve_args(f1, "organization"))
        emit("R2.approve_e2e", f"exit={code} versions+{before_v() - base_v} :: {' | '.join(shown.strip().splitlines()[-2:])[:300]}")
        with psycopg.connect(work_url, autocommit=True) as c:
            row = c.execute("SELECT version, k, enabled_tiers, tier3_model, tier3_band_low FROM work.match_policy WHERE entity_type='organization'").fetchone()
            emit("R2.approve_e2e.policy_row", f"{row} recommendation_sha8={hashlib.sha256((f1/'recommendation.json').read_bytes()).hexdigest()[:8]}")
            ev = c.execute("SELECT action, payload::text FROM work.decision_event WHERE action IN ('benchmark.run','benchmark.final','benchmark.approve') ORDER BY 1").fetchall()
            emit("R1.events", f"{[(a, p[:160]) for a, p in ev]}")


def test_rt_final_and_split(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        cfg = write_cfg(w, "fin", std_cfg("fin-" + w.name[-8:]))
        d1 = w.bench(cfg, "--final")
        d2 = w.bench(cfg, "--final")
        emit("F1.final_twice", f"first exit={d1.returncode}; second exit={d2.returncode} traceback={tb(d2)} fix={fix(d2)} :: {tail(d2, 1)}")
        # same content hash after a comment / key order change = a different config hash
        cfg2 = write_cfg(w, "fin2", std_cfg("fin-" + w.name[-8:], extra="# comment only\n"))
        d3 = w.bench(cfg2, "--final")
        emit("F2.final_after_comment", f"exit={d3.returncode} (0 = the test split was used a second time for the same configuration) :: {tail(d3, 1)}")
        cfg3 = write_cfg(w, "fin3", std_cfg("fin-" + w.name[-8:], ks="[10, 1, 5]"))
        d3b = w.bench(cfg3, "--final")
        emit("F2.final_after_reorder_k_values", f"exit={d3b.returncode} (k_values order only)")
        # split: test without --final is not counted
        cfg4 = write_cfg(w, "t4", std_cfg("splittest-" + w.name[-8:], split="test"))
        r = [w.bench(cfg4).returncode for _ in range(3)]
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            n = c.execute("SELECT count(*) FILTER (WHERE action='benchmark.final'), count(*) FILTER (WHERE action='benchmark.run') FROM work.decision_event").fetchone()
        emit("F3.split_test_without_final", f"`split: test` runs without --final exit codes {r}; events final/run={n} (the once-only rule guards the flag, not the split)")
        # final with a failing run must not consume the use
        cfg5 = write_cfg(w, "f5", std_cfg("fin5-" + w.name[-8:], types="[organization, nosuchtype]"))
        d5 = w.bench(cfg5, "--final")
        d5b = w.bench(cfg5, "--final")
        emit("F4.failed_final_not_consumed", f"first exit={d5.returncode} second exit={d5b.returncode} :: {tail(d5b, 1)}")
        # concurrent finals, same config
        cfgc = write_cfg(w, "conc", std_cfg("conc-" + w.name[-8:]))
        res: list[int] = []
        ts = [threading.Thread(target=lambda: res.append(w.bench(cfgc, "--final").returncode)) for _ in range(3)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            nf = c.execute("SELECT count(*) FROM work.decision_event WHERE action='benchmark.final' AND payload->>'config_sha256'=%s", [hashlib.sha256(cfgc.read_bytes()).hexdigest()]).fetchone()[0]
        emit("F5.concurrent_finals", f"3 parallel --final of one config: exit codes {sorted(res)}, benchmark.final events for that hash={nf}")
        # --final with split calibration in the config is forced to test
        c6 = write_cfg(w, "c6", std_cfg("fin6-" + w.name[-8:], split="calibration"))
        d6 = w.bench(c6, "--final")
        fo = [p for p in folders(w) if p.endswith("fin6-" + w.name[-8:])]
        ids = {r["value_id"] for r in pq.read_table(w.gt / "benchmark" / fo[0] / "predictions.parquet").to_pylist()} if fo else set()
        emit("F6.final_forces_test_split", f"exit={d6.returncode} ids={sorted(i[-1] for i in ids)} expected test ids={sorted(i[-1] for i in w.final_ids)}")
        # S: overlap and reproducibility of the split / seed
        put_split(w, w.calibration_ids + w.final_ids, w.final_ids)
        d7 = rerun(w, "ov", std_cfg("overlap-" + w.name[-8:]))
        emit("S1.split_overlap", f"calibration list contains a test id: exit={d7.returncode} (not refused; no overlap check) :: {tail(d7, 1)}")
        put_split(w, [], [])
        d8 = rerun(w, "emp", std_cfg("emptysplit-" + w.name[-8:]))
        emit("S2.empty_split", f"exit={d8.returncode} traceback={tb(d8)} fix={fix(d8)} :: {tail(d8, 1)}")
        (w.gt / "splits" / "organization.json").write_text(json.dumps({"calibration": "abc", "test": None}), encoding="utf-8")
        d9 = rerun(w, "bad", std_cfg("splitstr-" + w.name[-8:]))
        emit("S3.split_not_list", f"exit={d9.returncode} traceback={tb(d9)} :: {tail(d9, 1)}")
        (w.gt / "splits" / "organization.json").write_text("{", encoding="utf-8")
        d9 = rerun(w, "bad2", std_cfg("splitjson-" + w.name[-8:]))
        emit("S3.split_corrupt", f"exit={d9.returncode} traceback={tb(d9)} fix={fix(d9)} :: {tail(d9, 1)}")
        restore(w)
        # case / whitespace of ids in the split
        put_split(w, [i.upper() for i in w.calibration_ids] + [" " + w.calibration_ids[0]], [])
        d10 = rerun(w, "case", std_cfg("splitcase-" + w.name[-8:]))
        emit("S4.split_id_case_ws", f"exit={d10.returncode} (ids differ in case/space: silently matches nothing?) :: {tail(d10, 1)}")
        restore(w)


def test_rt_config_and_cli(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        n = w.name[-8:]
        before = folders(w)
        cases: dict[str, str] = {
            "embedder_listed": std_cfg(f"c1-{n}", t1="embedders: [bge-m3], rerankers: []"),
            "reranker_listed": std_cfg(f"c2-{n}", t1="embedders: [], rerankers: [bge-rr]"),
            "tier2_listed": std_cfg(f"c3-{n}", t2="models: [gemma]"),
            "pool_zero": std_cfg(f"c4-{n}", pool=0),
            "pool_negative": std_cfg(f"c5-{n}", pool=-1),
            "pool_string": std_cfg(f"c6-{n}", pool="'x'"),
            "pool_huge": std_cfg(f"c7-{n}", pool=10**9),
            "pool_bool": std_cfg(f"c8-{n}", pool="true"),
            "k_zero": std_cfg(f"c9-{n}", ks="[0]"),
            "k_negative": std_cfg(f"c10-{n}", ks="[-5, 5]"),
            "k_empty": std_cfg(f"c11-{n}", ks="[]"),
            "k_dups": std_cfg(f"c12-{n}", ks="[5, 5, 1]"),
            "k_float": std_cfg(f"c13-{n}", ks="[1.9]"),
            "k_str": std_cfg(f"c14-{n}", ks="[a]"),
            "dup_types": std_cfg(f"c15-{n}", types="[organization, organization]"),
            "unknown_key_top": std_cfg(f"c16-{n}", extra="error_target: 0.5\nembedder: bge\n"),
            "unknown_key_tier1": std_cfg(f"c17-{n}", t1="embedders: [], rerankers: [], poool: 3"),
            "name_dotdot": std_cfg("..", ),
            "name_slash": std_cfg("a/b"),
            "name_long": std_cfg("x" * 300),
            "name_newline": std_cfg('"a\\nb"'),
            "name_unicode": std_cfg("über"),
            "split_bad": std_cfg(f"c18-{n}", split="train"),
            "empty_types": std_cfg(f"c19-{n}", types="[]"),
            "type_traversal": std_cfg(f"c20-{n}", types="['../labels/organization']"),
            "tier3_unregistered": std_cfg(f"c21-{n}", t3="models: [ghost], max_tool_calls: 4"),
            "max_tool_calls_negative": std_cfg(f"c22-{n}", t3="models: [], max_tool_calls: -3"),
            "yaml_list": "- a\n- b\n",
            "yaml_empty": "",
            "yaml_binary": "\x00\x01\x02",
            "yaml_anchor_bomb": "a: &a [x,x,x,x,x,x,x,x,x]\nb: &b [*a,*a,*a,*a,*a,*a,*a,*a,*a]\nc: &c [*b,*b,*b,*b,*b,*b,*b,*b,*b]\nd: &d [*c,*c,*c,*c,*c,*c,*c,*c,*c]\n" + std_cfg(f"c23-{n}"),
        }
        for tag, body in cases.items():
            p = write_cfg(w, f"cfg-{tag}", body)
            done = w.bench(p)
            new = [f for f in folders(w) if f not in before]
            before = folders(w)
            extra = ""
            if new and ("pool" in tag or "k_" in tag or tag == "dup_types"):
                try:
                    m = rjson(w.gt / "benchmark" / new[0] / "metrics.json")["organization"]["systems"]["tier1:lexical"]
                    rec = rjson(w.gt / "benchmark" / new[0] / "recommendation.json")["organization"]["k"]
                    extra = f" recall={m['recall_at_k']} smallest={m['smallest_k']} cap={m['cap']} rec_k={rec}"
                except Exception as exc:  # noqa: BLE001
                    extra = f" (no metrics: {type(exc).__name__})"
            emit(f"C.{tag}", f"exit={done.returncode} traceback={tb(done)} fix={fix(done)} new_folders={len(new)} :: {tail(done, 2)}{extra}")
        # pool: candidates really cut (negative pool slices off the last element)
        for tag in ("pool_negative", "pool_zero"):
            fo = [f for f in folders(w) if f.endswith(f"c{5 if tag == 'pool_negative' else 4}-{n}")]
            if fo:
                rows = pq.read_table(w.gt / "benchmark" / fo[0] / "predictions.parquet").to_pylist()
                emit(f"C.{tag}.candidates", f"tier1 candidate list lengths={[len(r['candidates']) for r in rows if r['system'].startswith('tier1')]}")
        base_pool = [f for f in folders(w) if f.endswith(f"c7-{n}")]
        if base_pool:
            rows = pq.read_table(w.gt / "benchmark" / base_pool[0] / "predictions.parquet").to_pylist()
            emit("C.pool_huge.candidates", f"tier1 candidate list lengths (reference, large pool)={[len(r['candidates']) for r in rows if r['system'].startswith('tier1')]}")
        # CLI surface
        cfg = write_cfg(w, "ok", std_cfg(f"cli-{n}"))
        for tag, args in {
            "no_config": ["bench", "run"],
            "config_missing_file": ["bench", "run", "--config", str(tmp_path / "nope.yaml")],
            "error_target_option": ["bench", "run", "--config", str(cfg), "--error-target", "0.5"],
            "unknown_option": ["bench", "run", "--config", str(cfg), "--bogus"],
            "bench_report": ["bench", "report", "--run", str(tmp_path)],
            "config_is_dir": ["bench", "run", "--config", str(tmp_path)],
        }.items():
            d = run_std(args, w.env)
            emit(f"C.cli.{tag}", f"exit={d.returncode} traceback={tb(d)} fix={fix(d)} :: {tail(d, 2)}")
        # STD_GROUND_TRUTH_DIR unset
        text = w.env.read_text()
        w.env.write_text("\n".join(ln for ln in text.splitlines() if not ln.startswith("STD_GROUND_TRUTH_DIR")) + "\n")
        d = w.bench(cfg)
        emit("C.cli.no_gt_dir", f"exit={d.returncode} traceback={tb(d)} fix={fix(d)} :: {tail(d, 1)}")
        w.env.write_text(text)


def test_rt_labels(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        n = w.name[-8:]
        k = [0]

        def go(tag: str, rows: list[dict[str, Any]] | None = None, schema: pa.Schema = LABEL_SCHEMA, *, raw: bytes | None = None) -> Any:
            k[0] += 1
            restore(w)
            if raw is not None:
                (w.gt / "labels" / "organization.parquet").write_bytes(raw)
            elif rows is not None:
                put_labels(w, rows, schema)
            done = rerun(w, f"l{k[0]}", std_cfg(f"l{k[0]}-{n}"))
            emit(f"L.{tag}", f"exit={done.returncode} traceback={tb(done)} fix={fix(done)} :: {tail(done, 2)}")
            fo = [f for f in folders(w) if f.endswith(f"l{k[0]}-{n}")]
            return w.gt / "benchmark" / fo[0] if fo else None

        base = label_rows(w.planted, "2.0")
        # missing columns / corrupt / wrong types
        slim = pa.schema([f for f in LABEL_SCHEMA if f.name != "authority_version"])
        go("missing_column", [{k_: v for k_, v in r.items() if k_ != "authority_version"} for r in base], slim)
        go("corrupt_parquet", raw=b"PAR1" + os.urandom(200) + b"PAR1")
        go("not_parquet", raw=b"hello")
        go("empty_file", raw=b"")
        go("zero_rows", [])
        wrong = pa.schema([pa.field(f.name, pa.string() if f.name in ("part_index", "blind") else f.type) for f in LABEL_SCHEMA])
        go("part_index_string", [{**r, "part_index": str(r["part_index"]), "blind": str(r["blind"])} for r in base], wrong)
        wrong2 = pa.schema([pa.field(f.name, pa.int64() if f.name in ("status", "context") else f.type) for f in LABEL_SCHEMA])
        go("status_int", [{**r, "status": 1, "context": 2} for r in base], wrong2)
        go("part_index_null", [{**r, "part_index": None} for r in base])
        go("part_index_negative", [{**r, "part_index": -1} for r in base])
        # NULLs
        go("null_status", [{**r, "status": None} for r in base])
        go("null_value", [{**r, "value": None} for r in base])
        go("null_value_id", [{**r, "value_id": None} for r in base])
        go("null_binding", [{**r, "binding": None} for r in base])
        go("null_context", [{**r, "context": None} for r in base])
        go("null_authority_version_with_authority", [{**r, "authority_version": None} for r in base])
        go("null_authority_with_id", [{**r, "authority": None} for r in base])
        go("null_match_type", [{**r, "match_type": None} for r in base])
        go("all_null_row", [{k_: None for k_ in base[0]}] + base)
        # hostile JSON
        go("context_bad_json", [{**r, "context": "{not json"} for r in base])
        go("context_is_list", [{**r, "context": "[1,2]"} for r in base])
        go("context_json_null_string", [{**r, "context": "null"} for r in base])
        amb = [{**r, "status": "ambiguous", "candidates": "{bad"} if r["value_id"] == w.planted.items[0].value_id else r for r in base]
        go("ambiguous_candidates_bad_json", amb)
        amb2 = [{**r, "status": "ambiguous", "candidates": json.dumps([{"authority": 1}])} if r["value_id"] == w.planted.items[0].value_id else r for r in base]
        go("ambiguous_candidates_wrong_shape", amb2)
        # unicode / hostile values
        weird = ["Straße ÄÖÜ İstanbul", "‮\u0000nul", "a" * 100_000, "'; DROP TABLE ref.entity;--", "\U0001f600 emoji ퟿", "x́́́"]
        for i, val in enumerate(weird):
            try:
                go(f"value_{i}", [{**r, "value": val} if r["value_id"] == w.planted.items[0].value_id else r for r in base])
            except Exception as exc:  # noqa: BLE001
                emit(f"L.value_{i}", f"probe could not even write the label: {type(exc).__name__}: {exc}")
        # label rows: duplicates, several truths, unmappable id, case/space in authority id
        dup = base + [dict(r) for r in base]
        fo = go("duplicate_rows", dup)
        i0, i1 = w.planted.items[0], w.planted.items[1]
        multi = [r for r in base if r["value_id"] != i0.value_id] + [r for r in base if r["value_id"] == i0.value_id] + [
            {**next(r for r in base if r["value_id"] == i0.value_id), "authority_id": i1.concept, "match_type": "value_narrower"}]
        fo = go("two_truths_one_value", multi)
        if fo:
            rows = pq.read_table(fo / "predictions.parquet").to_pylist()
            t = {(r["system"], r["value_id"]): r for r in rows if r["run"] == 0}
            r0 = t[("tier0", i0.value_id)]
            emit("L.two_truths.detail", f"gold_entities={r0['gold_entities']} gold_match_types={r0['gold_match_types']} tier0 answer=({r0['answer_entity']},{r0['answer_match_type']}) correct={r0['correct']} (own: planted item 0 -> entity of C0 exact or entity of C1 narrower; tier0 answers C0 exact -> right)")
        fo = go("unmappable_authority_id", [{**r, "authority_id": "NO-SUCH-" + r["authority_id"]} if r["value_id"] == i0.value_id and r["authority_id"] else r for r in base])
        if fo:
            rows = pq.read_table(fo / "predictions.parquet").to_pylist()
            r1 = [r for r in rows if r["system"] == "tier1:lexical" and r["value_id"] == i0.value_id][0]
            m = rjson(fo / "metrics.json")["organization"]
            emit("L.unmappable.detail", f"gold={r1['gold_entities']} recall counted over fewer items; metrics: tier1={m['systems']['tier1:lexical']['recall_at_k']} items={m['items']}; run.json mentions unresolved labels={'unres' in (fo/'run.json').read_text().lower()}; stderr silent")
        go("authority_id_case_ws", [{**r, "authority_id": (r["authority_id"] or "").lower() + " " if r["authority_id"] else None} for r in base])
        go("authority_unknown", [{**r, "authority": "nope"} if r["authority"] else r for r in base])
        go("all_invalid", [{**r, "status": "invalid", "authority": None, "authority_version": None, "authority_id": None, "match_type": None} for r in base])
        go("skip_unreadable_all", [{**r, "status": "skip_unreadable"} for r in base])
        go("match_type_none_with_id", [{**r, "match_type": "none"} for r in base])
        go("entity_type_column_other", [{**r, "entity_type": "person"} for r in base])
        # the label file of another type under the right name: not checked
        # 1 million label rows are not run here (the in-memory model is measured in part A)


def test_rt_paths_and_failure(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        n = w.name[-8:]
        bench = w.gt / "benchmark"
        cfg = lambda tag: write_cfg(w, tag, std_cfg(f"{tag}-{n}"))  # noqa: E731
        # benchmark/ is a symlink to another place
        other = tmp_path / "elsewhere"
        other.mkdir()
        bench.symlink_to(other)
        d = w.bench(cfg("sym"))
        emit("P1.benchmark_symlink", f"exit={d.returncode} folders created in the link target={sorted(p.name for p in other.iterdir())} (followed silently)")
        bench.unlink()
        # benchmark is a regular file
        bench.write_text("x")
        d = w.bench(cfg("file"))
        emit("P2.benchmark_is_file", f"exit={d.returncode} traceback={tb(d)} fix={fix(d)} :: {tail(d, 1)}")
        bench.unlink()
        # benchmark dir read-only
        bench.mkdir()
        bench.chmod(0o555)
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            ev0 = c.execute("SELECT count(*) FROM work.decision_event WHERE action='benchmark.run'").fetchone()[0]
        d = w.bench(cfg("ro"))
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            ev1 = c.execute("SELECT count(*) FROM work.decision_event WHERE action='benchmark.run'").fetchone()[0]
        emit("P3.benchmark_readonly", f"exit={d.returncode} traceback={tb(d)} fix={fix(d)} events+{ev1 - ev0} :: {tail(d, 2)}")
        bench.chmod(0o755)
        # a dangling symlink where the folder will be: pre-create for the current and next minutes
        from datetime import UTC, datetime, timedelta
        for i in range(-1, 3):
            stamp = datetime.now(UTC) + timedelta(minutes=i)
            (bench / f"{stamp:%Y%m%d-%H%M}-dang-{n}").symlink_to(tmp_path / "does-not-exist")
        d = w.bench(cfg("dang"))
        emit("P4.dangling_symlink_at_target", f"exit={d.returncode} traceback={tb(d)} fix={fix(d)} :: {tail(d, 2)}")
        # a half-written report: make predictions.parquet unwritable by placing a directory of that name? not possible
        # (the folder is created by the run); instead: the run fails in the middle of a model phase (see tier-3 down test)
        # events failure leaves the report: close the work DB role? not attempted (needs DDL on the shared server)
        # symlinked label file pointing outside the ground-truth folder
        outside = tmp_path / "outside.parquet"
        shutil.copy(w.gt / "labels" / "organization.parquet", outside)
        (w.gt / "labels" / "organization.parquet").unlink()
        (w.gt / "labels" / "organization.parquet").symlink_to(outside)
        d = w.bench(cfg("lsym"))
        emit("P5.labels_symlink_outside", f"exit={d.returncode} (followed; the owner controls the folder: LIMIT) :: {tail(d, 1)}")


def test_rt_tier3_boundary(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path, llm=True) as w:
        assert w.llm is not None
        ref_url, work_url = refdb.admin_url("stdref"), work_db.admin_url()
        before = (counts(ref_url, ("ref",)), counts(work_url, ("work",)))
        d = w.bench(w.config(tier3=True, name=f"{w.name}-t3"))
        after = (counts(ref_url, ("ref",)), counts(work_url, ("work",)))
        emit("T.run", f"exit={d.returncode} :: {tail(d, 1)}")
        emit("T.readonly.ref", f"{diff(before[0], after[0])}")
        emit("T.readonly.work", f"{diff(before[1], after[1])} (decision_event/other tables written by a tier-3 benchmark; value_mapping/suggestion untouched?)")
        folder = w.runs(f"{w.name}-t3")[0]
        rows = pq.read_table(folder / "predictions.parquet").to_pylist()
        t3 = [r for r in rows if r["system"].startswith("tier3")]
        emit("T.rows", f"tier3 rows={len(t3)} runs={sorted({r['run'] for r in t3})} items={len({r['value_id'] for r in t3})}")
        mm = rjson(folder / "metrics.json")["organization"]
        s = mm["systems"][t3[0]["system"]]
        own_acc = sum(r["correct"] for r in t3 if r["run"] == 0) / sum(1 for r in t3 if r["run"] == 0)
        emit("T.accuracy", f"metrics={s['accuracy']} own(from predictions 'correct')={own_acc} flip_rate={s['flip_rate']} confusion={s['confusion']}")
        # own recomputation of correctness from gold fields (not trusting the 'correct' column)
        wrong = []
        for r in t3:
            if r["gold_status"] == "labeled":
                ok = r["answer_match_type"] is not None and any(e == r["answer_entity"] and m == r["answer_match_type"] for e, m in zip(r["gold_entities"], r["gold_match_types"]))
            elif r["gold_status"] == "invalid":
                ok = r["answer_match_type"] == "invalid"
            else:
                ok = False
            if ok != r["correct"]:
                wrong.append(r["value_id"])
        emit("T.correct_column_vs_own", f"disagreements={wrong}")
        emit("T.invalid_item", f"tier3 on the planted `invalid` item: {[(r['answer_entity'], r['answer_match_type'], r['correct']) for r in t3 if r['gold_status'] == 'invalid']} (tier 3's schema has no `invalid` answer)")
        emit("T.recommendation", f"{rjson(folder / 'recommendation.json')['organization']}")
        run = rjson(folder / "run.json")
        emit("T.run_json", f"models={run['models']} engines={run['engines']} prompts={list(run['prompts'])} seed={run['seed']} git_commit={run['git_commit']}")
        # approve the recommendation naming the tier-3 model (registered by the world)
        code, shown = owner_run(w.env, approve_args(folder, "organization"))
        emit("T.approve", f"exit={code} :: {' | '.join(shown.strip().splitlines()[-2:])[:300]}")
        # endpoint down -> exit 5 with the start instruction? and nothing written
        from p2_s06_world import set_env
        set_env(w.env, STD_LLM_URL="http://127.0.0.1:9")
        ev0 = counts(work_url, ("work",))
        n0 = folders(w)
        d = w.bench(w.config(tier3=True, name=f"{w.name}-down"))
        emit("T.endpoint_down", f"exit={d.returncode} traceback={tb(d)} fix={fix(d)} new_folders={[f for f in folders(w) if f not in n0]} work_changed={diff(ev0, counts(work_url, ('work',)))} :: {tail(d, 2)}")
        # a final run against a down endpoint must not consume the use
        c = write_cfg(w, "fd", std_cfg(f"fd-{w.name[-8:]}", t3=f"models: [{w.llm.model}], max_tool_calls: 4"))
        d1 = w.bench(c, "--final")
        set_env(w.env, STD_LLM_URL=w.llm.server.url)
        d2 = w.bench(c, "--final")
        emit("T.final_after_endpoint_down", f"down exit={d1.returncode}, then up exit={d2.returncode} (must be 0: the failed final used nothing)")


def test_rt_approve_of_harness_output(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    """What the harness itself emits (no forged file) and `std policy approve` accepts."""
    with bench_world(refdb, work_db, tmp_path) as w:
        n = w.name[-8:]
        work_url = work_db.admin_url()

        def approve(tag: str, done: Any, name: str) -> None:
            fo = [f for f in folders(w) if f.endswith(name)]
            if done.returncode or not fo:
                emit(f"A.{tag}", f"bench exit={done.returncode} :: {tail(done, 1)}")
                return
            rec = rjson(w.gt / "benchmark" / fo[0] / "recommendation.json")["organization"]
            code, shown = owner_run(w.env, approve_args(w.gt / "benchmark" / fo[0], "organization"))
            with psycopg.connect(work_url, autocommit=True) as c:
                row = c.execute("SELECT version, k, enabled_tiers FROM work.match_policy WHERE entity_type='organization'").fetchone()
            emit(f"A.{tag}", f"recommendation k={rec['k']} tiers={rec['enabled_tiers']} -> approve exit={code}; policy row now {row} :: {' | '.join(shown.strip().splitlines()[-1:])[:200]}")

        # a --final run: its recommendation (k and the tier-3 model chosen on the TEST split) is approvable
        done = rerun(w, "afinal", std_cfg(f"afinal-{n}", split="calibration"), "--final")
        approve("final_report_approvable", done, f"afinal-{n}")
        for tag, ks, pool in (("k0", "[0]", 50), ("kneg", "[-5]", 50), ("pool0", "[1, 5]", 0)):
            done = rerun(w, f"a{tag}", std_cfg(f"a{tag}-{n}", ks=ks, pool=pool))
            approve(f"harness_{tag}", done, f"a{tag}-{n}")
        # all labels unmappable (ids in another case) -> no recall at all -> k None
        put_labels(w, [{**r, "authority_id": (r["authority_id"] or "").lower() if r["authority_id"] else None} for r in label_rows(w.planted, "2.0")])
        done = rerun(w, "aunmap", std_cfg(f"aunmap-{n}"))
        approve("all_labels_unmappable", done, f"aunmap-{n}")
        fo = [f for f in folders(w) if f.endswith(f"aunmap-{n}")]
        if fo:
            m = rjson(w.gt / "benchmark" / fo[0] / "metrics.json")["organization"]
            emit("A.all_labels_unmappable.metrics", f"tier1={m['systems']['tier1:lexical']} tier0={m['tier0']} (run exit 0, no warning)")
        restore(w)
