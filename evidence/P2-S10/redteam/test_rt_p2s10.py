"""Red-team probes of P2-S10 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P2-S10/redteam/test_rt_p2s10.py -s`. Every probe prints
`RT <id> ...` lines; the verdict is read from those lines (the probes assert nothing about the
verdict so that every probe runs). They use the real command under a pseudo-terminal, the real
migrated work DB and the real `audit/pause.py`; nothing is mocked. Needs only `refdb` and `work_db`.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any, Callable

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[3] / "tests"), str(HERE.parents[3] / "tests/contract/p2_s10")]

from p2_s10_world import (  # noqa: E402
    ACTOR,
    MODELS,
    RECOMMENDATION,
    TYPE,
    approve_args,
    make_env,
    owner_run,
    policy_rows,
    register_args,
    register_models,
    sha256,
    write_report,
)
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401

COLS = ("k", "enabled_tiers", "tier2_model", "tier3_model", "embedder_model", "reranker_model",
        "tier3_band_low", "tier3_band_high", "calibration", "trgm_threshold")  # fmt: skip


def emit(rt: str, text: str) -> None:
    print(f"RT {rt} {text}", flush=True)


def current(work: WorkDb, entity_type: str = TYPE) -> dict[str, Any]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        cur = conn.execute(
            f"SELECT version, error_target, audit_rate, tier0_paused, event_id, {', '.join(COLS)} "
            "FROM work.match_policy WHERE entity_type = %s",
            [entity_type],
        )
        names = [d.name for d in cur.description or []]
        row = cur.fetchone()
    return dict(zip(names, row or []))


def n_events(work: WorkDb, action: str) -> int:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        r = conn.execute("SELECT count(*) FROM work.decision_event WHERE action=%s", [action])
        return int(r.fetchone()[0])  # type: ignore[index]


def n_versions(work: WorkDb, entity_type: str = TYPE) -> int:
    return len([r for r in policy_rows(work) if r[0] == entity_type])


def report(folder: Path, mutate: Callable[[dict[str, Any]], None] | None = None,
           key: str = TYPE, keep_run: bool = False) -> Path:  # fmt: skip
    """A report folder with a changed recommendation for `key` and a consistent run.json."""
    shutil.rmtree(folder, ignore_errors=True)
    write_report(folder)
    rec = copy.deepcopy(RECOMMENDATION)
    if mutate:
        mutate(rec[TYPE])
    if key != TYPE:
        rec[key] = rec.pop(TYPE)
    (folder / "recommendation.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    if key != TYPE:
        met = json.loads((folder / "metrics.json").read_text())
        met[key] = met.pop(TYPE)
        (folder / "metrics.json").write_text(json.dumps(met, indent=2), encoding="utf-8")
    if not keep_run:
        run = json.loads((folder / "run.json").read_text())
        run["sha256"] = {n: sha256(folder / n) for n in ("metrics.json", "recommendation.json")}
        (folder / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return folder


def go(env: Path, work: WorkDb, label: str, args: list[str],
       answer: Callable[[str], str] | None = None) -> tuple[int, str, int, int]:  # fmt: skip
    """Run the command, print one line: exit code, versions added, events added, last output."""
    v0, e0, c0 = n_versions(work), n_events(work, "benchmark.approve"), n_events(work, "policy.change")
    code, printed = owner_run(env, args, answer)
    dv = n_versions(work) - v0
    de = n_events(work, "benchmark.approve") - e0 + n_events(work, "policy.change") - c0
    tail = " | ".join(printed.strip().splitlines()[-2:])[:300]
    tb = " TRACEBACK" if "Traceback" in printed else ""
    emit(label, f"exit={code} versions+{dv} events+{de}{tb} :: {tail}")
    return code, printed, dv, de


def test_rt_p2s10(refdb: PgServer, work_db: WorkDb, tmp_path: Path, monkeypatch: Any) -> None:  # noqa: F811
    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    code, _ = owner_run(env, register_args("gemma-3-12b", "decision", "gemma"))
    emit("setup", f"extra same-family model registered exit={code}")
    rep = report(tmp_path / "rep")

    # RT-7 (part 1) + RT-2 valid "1e-1": the baseline approval.
    before = policy_rows(work_db)
    go(env, work_db, "RT-2.valid_1e-1", approve_args(rep, TYPE, "--error-target", "1e-1"))
    cur = current(work_db)
    emit("RT-2.valid_1e-1.row", f"version={cur['version']} error_target={cur['error_target']}")
    after = policy_rows(work_db)
    old_same = [r for r in after if r in before]
    emit("RT-7.old_versions_unchanged", f"{len(old_same)}/{len(before)} old rows identical")
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        for ev in conn.execute(
            "SELECT action, actor, actor_type, at IS NOT NULL, subject_kind, subject_id, "
            "payload::text, reason FROM work.decision_event WHERE action IN "
            "('benchmark.approve','policy.change') AND event_id > (SELECT min(event_id) FROM "
            "work.decision_event WHERE action='benchmark.approve') - 1 ORDER BY event_id"
        ):
            emit("RT-7.event", str(ev)[:700])
        v2 = conn.execute(
            "SELECT event_id FROM work.match_policy_version WHERE entity_type=%s AND version=2",
            [TYPE]).fetchone()  # fmt: skip
        ev = conn.execute("SELECT action, payload::text FROM work.decision_event WHERE event_id=%s",
                          [v2[0]]).fetchone()  # type: ignore[index]  # fmt: skip
        emit("RT-7.v2_event_links_to", f"{ev[0]} sha8-in-payload="
             f"{sha256(rep / 'recommendation.json')[:8] in ev[1]} (full sha in payload: "
             f"{sha256(rep / 'recommendation.json') in ev[1]})")  # type: ignore[index]
    # RT-DATA-03 for the policy table as std_app.
    with psycopg.connect(work_db.app_url(), autocommit=True) as conn:
        for stmt in ("UPDATE work.match_policy_version SET k=1 WHERE version=1",
                     "DELETE FROM work.match_policy_version WHERE version=1"):  # fmt: skip
            try:
                conn.execute(stmt)
                emit("RT-7.app_write", f"ALLOWED {stmt}")
            except psycopg.Error as exc:
                emit("RT-7.app_write", f"denied: {str(exc).splitlines()[0][:90]}")

    # Named attack 1: the audit pause after an approval (real audit/pause.py).
    from standard.audit import pause as audit_pause

    monkeypatch.chdir(tmp_path)
    v2row = current(work_db)
    with psycopg.connect(work_db.admin_url()) as conn:
        audit_pause.pause(conn, TYPE, {"n": 100, "x": 9, "lower": 0.05, "upper": 0.2, "target": 0.01})
    v3row = current(work_db)
    emit("RT-1.pause", f"version {v2row['version']} -> {v3row['version']} paused={v3row['tier0_paused']}")
    lost = [c for c in COLS if v2row[c] is not None and v3row[c] is None]
    emit("RT-1.lost_columns", f"{lost}")
    for c in ("k", "tier2_model", "tier3_model", "enabled_tiers", "error_target", "audit_rate"):
        emit("RT-1.kept", f"{c}: {v2row[c]!r} -> {v3row[c]!r}")
    for c in lost:
        emit("RT-1.detail", f"{c}: {v2row[c]!r} -> {v3row[c]!r}")

    # Named attack 2: --error-target values (refused ones must add no version and no event).
    for val in ("0", "1", "-0.5", "-1e-1", "NaN", "sNaN", "Infinity", "-Infinity", "abc", "", "1e-400",
                "1.5", "0x1", "1_0", " 0.5"):  # fmt: skip
        go(env, work_db, f"RT-2.error_target[{val!r}]", approve_args(rep, TYPE, "--error-target", val))

    # Named attack 4: sha8 / run.json / missing files.
    sha_m = sha256(rep / "metrics.json")[:8]
    go(env, work_db, "RT-4.typed_sha8_of_metrics_instead", approve_args(rep),
       lambda s: s.rsplit(" ", 1)[0] + " " + sha_m)
    shown = {}

    def grab(s: str) -> str:
        shown["s"] = s
        return s

    go(env, work_db, "RT-4.prompt_is_sha8_of_recommendation", approve_args(rep), grab)
    emit("RT-4.prompt_sha8", f"{shown.get('s')} expected-sha8-of-recommendation="
         f"{sha256(rep / 'recommendation.json')[:8]} of-metrics={sha_m}")
    base = report(tmp_path / "r4")

    counter = [0]

    def run_edit(f: Callable[[dict[str, Any]], Any]) -> Path:
        counter[0] += 1
        p = report(tmp_path / f"r4x{counter[0]}")
        run = json.loads((p / "run.json").read_text())
        out = f(run)
        (p / "run.json").write_text(out if isinstance(out, str) else json.dumps(run))
        return p

    cases: dict[str, Path] = {
        "run_sha_wrong_rec": run_edit(lambda r: r["sha256"].update({"recommendation.json": "0" * 64})),
        "run_sha_wrong_metrics": run_edit(lambda r: r["sha256"].update({"metrics.json": "0" * 64})),
        "run_sha_uppercase": run_edit(lambda r: r["sha256"].update(
            {k: v.upper() for k, v in r["sha256"].items()})),  # fmt: skip
        "run_sha_missing_metrics": run_edit(lambda r: r["sha256"].pop("metrics.json")),
        "run_sha_is_list": run_edit(lambda r: r.update({"sha256": []})),
        "run_sha_is_null": run_edit(lambda r: r.update({"sha256": None})),
        "run_sha_is_string": run_edit(lambda r: r.update({"sha256": "abc"})),
        "run_no_sha_key": run_edit(lambda r: r.pop("sha256")),
        "run_json_invalid": run_edit(lambda r: "{not json"),
        "run_json_list": run_edit(lambda r: "[]"),
        "run_json_empty": run_edit(lambda r: ""),
    }
    for name, p in cases.items():
        try:
            go(env, work_db, f"RT-4.{name}", approve_args(p))
        except Exception as exc:  # the probe itself failed to write: say so
            emit(f"RT-4.{name}", f"PROBE ERROR {exc!r}")
    for victim in ("run.json", "metrics.json", "recommendation.json"):
        p = report(tmp_path / "r4m")
        (p / victim).unlink()
        go(env, work_db, f"RT-4.missing_{victim}", approve_args(p))
    go(env, work_db, "RT-4.folder_missing", approve_args(tmp_path / "nope"))
    d = report(tmp_path / "r4d")
    (d / "metrics.json").unlink()
    (d / "metrics.json").mkdir()
    go(env, work_db, "RT-4.metrics_is_a_directory", approve_args(d))
    # A report whose bytes AND run.json were both rewritten (hostile; expected LIMIT).
    forged = report(tmp_path / "r4f", lambda r: r.update({"k": 1}))
    emit("RT-4.forged_pair_consistent", "run.json is not itself signed; consistent forged pair is accepted "
         "(by design: no signature exists in the plan)")
    del base, forged

    # Named attack 5: non-owner.
    for label, extra_args in (
        ("actor_type_rule", ["policy", "approve", "--report", str(rep), "--type", TYPE,
                             "--actor", ACTOR, "--actor-type", "rule"]),
        ("actor_type_agent", ["policy", "approve", "--report", str(rep), "--type", TYPE,
                              "--actor", ACTOR, "--actor-type", "agent"]),
        ("actor_type_HUMAN", ["policy", "approve", "--report", str(rep), "--type", TYPE,
                              "--actor", ACTOR, "--actor-type", "HUMAN"]),
        ("actor_type_missing", ["policy", "approve", "--report", str(rep), "--type", TYPE,
                                "--actor", ACTOR]),
        ("actor_missing", ["policy", "approve", "--report", str(rep), "--type", TYPE,
                           "--actor-type", "human"]),
        ("actor_empty", ["policy", "approve", "--report", str(rep), "--type", TYPE,
                         "--actor", "", "--actor-type", "human"]),
        ("report_missing_arg", ["policy", "approve", "--type", TYPE, "--actor", ACTOR,
                                "--actor-type", "human"]),
    ):  # fmt: skip
        go(env, work_db, f"RT-5.{label}", extra_args)
    code_env = os.environ.copy()
    del code_env  # (no TTY case is T01 of the contract tests)

    # Named attack 6: entity type not in the policy.
    for label, key in (("type_not_in_policy", "not_a_type"),
                       ("type_hostile_sql", "x'; DROP TABLE work.decision_event; --"),
                       ("type_case_variant", "Occupation"),
                       ("type_empty", ""),
                       ("type_trailing_space", "occupation ")):  # fmt: skip
        p = report(tmp_path / "r6", key=key)
        go(env, work_db, f"RT-6.{label}", approve_args(p, key))
    go(env, work_db, "RT-6.type_in_report_skill_is_approved", approve_args(rep, "skill"))
    go(env, work_db, "RT-6.type_absent_from_report", approve_args(rep, "job_title"))
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        emit("RT-6.decision_event_table_still_there",
             str(conn.execute("SELECT count(*) FROM work.decision_event").fetchone()))

    # Named attack 3: two approvals at the same moment.
    r_a = report(tmp_path / "ra", lambda r: r.update({"k": 21}))
    r_b = report(tmp_path / "rb", lambda r: r.update({"k": 33}))
    v0, a0, c0 = n_versions(work_db), n_events(work_db, "benchmark.approve"), n_events(work_db, "policy.change")
    barrier = threading.Barrier(2, timeout=120)
    out: dict[str, tuple[int, str]] = {}

    def sync(s: str) -> str:
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass
        return s

    def worker(name: str, folder: Path) -> None:
        out[name] = owner_run(env, approve_args(folder), sync)

    ts = [threading.Thread(target=worker, args=(n, f)) for n, f in (("A", r_a), ("B", r_b))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    for n, (code, printed) in sorted(out.items()):
        emit(f"RT-3.race[{n}]", f"exit={code} TB={'Traceback' in printed} :: "
             f"{' | '.join(printed.strip().splitlines()[-2:])[:300]}")
    rows = [r for r in policy_rows(work_db) if r[0] == TYPE and r[1] > v0]
    emit("RT-3.race.result", f"versions+{n_versions(work_db) - v0} approve-events+"
         f"{n_events(work_db, 'benchmark.approve') - a0} change-events+"
         f"{n_events(work_db, 'policy.change') - c0} new (version,k)={[(r[1], r[4]) for r in rows]}")
    # run it 3 more times for a higher chance of a true race
    for i in range(3):
        v0, a0, c0 = n_versions(work_db), n_events(work_db, "benchmark.approve"), n_events(work_db, "policy.change")
        barrier = threading.Barrier(2, timeout=120)
        out = {}
        ts = [threading.Thread(target=worker, args=(n, f)) for n, f in (("A", r_a), ("B", r_b))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        emit(f"RT-3.race{i}", f"exits={[out[k][0] for k in sorted(out)]} versions+"
             f"{n_versions(work_db) - v0} approve-events+{n_events(work_db, 'benchmark.approve') - a0} "
             f"change-events+{n_events(work_db, 'policy.change') - c0} msgs="
             f"{[out[k][1].strip().splitlines()[-1][:160] for k in sorted(out)]}")

    # Own attacks: values the command writes without checking (the trust boundary is the file).
    own = {
        "own1.tier2_tier3_same_family": lambda r: r.update({"tier3_model": "gemma-3-12b"}),
        "own2.k_negative": lambda r: r.update({"k": -5}),
        "own2.k_zero": lambda r: r.update({"k": 0}),
        "own2.k_string": lambda r: r.update({"k": "20"}),
        "own2.k_float": lambda r: r.update({"k": 20.5}),
        "own3.band_inverted": lambda r: r.update({"tier3_band_low": 0.9, "tier3_band_high": 0.1}),
        "own3.band_outside_0_1": lambda r: r.update({"tier3_band_low": -3.0, "tier3_band_high": 7.0}),
        "own4.embedder_is_a_decision_model": lambda r: r.update({"embedder_model": "gemma-3-27b"}),
        "own4.tier2_is_the_embedder": lambda r: r.update({"tier2_model": "bge-m3"}),
        "own5.tier2_3_enabled_models_null": lambda r: r.update(
            {"tier2_model": None, "tier3_model": None}),  # fmt: skip
        "own5.enabled_tiers_9": lambda r: r.update({"enabled_tiers": [9]}),
        "own5.enabled_tiers_empty": lambda r: r.update({"enabled_tiers": []}),
        "own5.enabled_tiers_string": lambda r: r.update({"enabled_tiers": ["x"]}),
        "own6.calibration_not_object": lambda r: r.update({"calibration": 7}),
        "own6.unknown_model": lambda r: r.update({"tier2_model": "no-such-model"}),
    }
    for label, f in own.items():
        p = report(tmp_path / "rown", f)
        before = current(work_db)
        code, printed, dv, de = go(env, work_db, f"RT-{label}", approve_args(p))
        if dv:
            now = current(work_db)
            emit(f"RT-{label}.stored", f"v{now['version']} " + json.dumps(
                {c: now[c] for c in ("k", "enabled_tiers", "tier2_model", "tier3_model",
                                     "embedder_model", "tier3_band_low", "tier3_band_high",
                                     "calibration")}, default=str))  # fmt: skip
        del before
    emit("done", "all probes ran")
