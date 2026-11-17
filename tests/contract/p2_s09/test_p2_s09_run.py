"""P2-S09 contract tests T02, T03 and T06, and X01 to X03 (30-phase-2.md P2-S09): the harness end to
end on a planted organization world (p2_s09_world.py). X01 to X03 are the rules the table does not
name: the tier-0 numbers against the planted truth, the split of a run, and the report format that
P2-S10 reads (`std policy approve` accepts it).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import psycopg
import pyarrow.parquet as pq
from p2_s09_world import (
    POLICY_COLUMNS,
    SENTINEL_ANSWER,
    SENTINEL_MODEL,
    TIER0_CALIBRATION,
    bench_world,
    printed,
)
from p2_s10_world import approve_args, event_count, owner_run, policy_rows
from pytest import approx
from support.cli import REPO
from support.containers import PgServer, WorkDb


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def predictions(folder: Path) -> list[dict]:
    return pq.read_table(folder / "predictions.parquet").to_pylist()


def test_P2_S09_T02_a_label_version_mismatch_stops_with_the_message(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with bench_world(refdb, work_db, tmp_path, label_version="1.0", active_version="2.0") as w:
        done = w.bench(w.config())

        message = "ground truth was labelled against 1.0; active is 2.0"
        assert done.returncode != 0, f"a version mismatch was not refused:\n{printed(done)[-2000:]}"
        assert message in printed(done), f"'{message}' is missing:\n{printed(done)[-2000:]}"
        assert not list(w.gt.glob("benchmark/*/predictions.parquet")), "a stopped run wrote results"

        w.write_labels("2.0")  # control: the same world with matching versions runs
        w.only_run(w.bench(w.config()))


def test_P2_S09_T03_the_suggestions_of_blind_items_are_in_no_output_and_no_log(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        done = w.bench(w.config())
        folder = w.only_run(done)

        seen = {r["value_id"] for r in predictions(folder)}
        assert seen == set(w.calibration_ids), (
            f"the run did not cover the calibration items (the blind ones are benchmarked, only "
            f"their suggestions are not used): {sorted(seen)}"
        )
        texts = [printed(done)]
        for path in sorted(w.gt.rglob("*")):
            if path.is_file() and "labels" not in path.relative_to(w.gt).parts:
                raw = path.read_bytes()
                texts.append(raw.decode("utf-8", "replace"))
                if path.suffix == ".parquet":
                    texts.append(str(pq.read_table(path).to_pylist()))
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            texts += [
                r[0]
                for r in conn.execute(
                    "SELECT coalesce(payload::text, '') || coalesce(evidence::text, '') || "
                    "coalesce(reason, '') FROM work.decision_event"
                )
            ]
        everything = "\n".join(texts)

        for sentinel in (SENTINEL_MODEL, SENTINEL_ANSWER):
            assert sentinel not in everything, (
                f"{sentinel} of a blind item reached an output or log"
            )


def test_P2_S09_T06_run_json_has_the_git_commit_and_prompts_with_their_hashes(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    head = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    with bench_world(refdb, work_db, tmp_path, llm=True) as w:
        assert w.llm is not None
        folder = w.only_run(w.bench(w.config(tier3=True)))

        run = read_json(folder / "run.json")
        assert run.get("git_commit") == head, f"git_commit {run.get('git_commit')!r}, HEAD {head}"
        prompts = run.get("prompts")
        assert isinstance(prompts, dict) and prompts, "run.json has no prompts of the tier 3 model"
        for name, prompt in prompts.items():
            digest = hashlib.sha256(prompt["text"].encode("utf-8")).hexdigest()
            assert digest == prompt["sha256"], f"prompt {name}: SHA-256 of the text is {digest}"
        sent = [c["body"]["messages"][0]["content"] for c in w.llm.calls()]
        assert sent, "tier 3 made no model call, so no prompt was used"
        texts = "\n".join(p["text"] for p in prompts.values())
        assert sent[0] in texts, "the system prompt the model received is not in run.json"


def test_P2_S09_X01_tier_0_precision_and_coverage_match_the_planted_labels(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    # Calibration items 0, 1, 3, 4, 5: tier 0 decides 0, 1 and 3 (coverage 3/5); its answers for 0
    # and 1 equal the entity the label maps to, for 3 it does not (precision 2/3). Item 5 is
    # `invalid` and tier 0 does not decide it; item 4 has no entity of its name.
    with bench_world(refdb, work_db, tmp_path) as w:
        folder = w.only_run(w.bench(w.config()))

        tier0 = read_json(folder / "metrics.json")["organization"]["tier0"]
        assert tier0["precision"] == approx(TIER0_CALIBRATION["precision"])
        assert tier0["coverage"] == approx(TIER0_CALIBRATION["coverage"])


def test_P2_S09_X02_a_run_uses_the_split_of_its_config_and_final_uses_the_test_split(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        normal = w.only_run(w.bench(w.config(name=f"{w.name}-n")), f"{w.name}-n")
        final = w.only_run(w.bench(w.config(name=f"{w.name}-f"), "--final"), f"{w.name}-f")

        assert {r["value_id"] for r in predictions(normal)} == set(w.calibration_ids)
        assert {r["value_id"] for r in predictions(final)} == set(w.final_ids)


def test_P2_S09_X03_the_report_is_the_folder_that_std_policy_approve_reads(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        folder = w.only_run(w.bench(w.config()))

        assert event_count(work_db, "benchmark.run") == 1, "the run recorded no benchmark.run"
        run = read_json(folder / "run.json")
        files = ("metrics.json", "recommendation.json")
        assert run["sha256"] == {
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in files
        }, "run.json does not hold the SHA-256 of metrics.json and recommendation.json"
        assert "organization" in read_json(folder / "metrics.json")
        rec = read_json(folder / "recommendation.json")["organization"]
        assert set(POLICY_COLUMNS) <= set(rec), (
            f"recommendation lacks {set(POLICY_COLUMNS) - set(rec)}"
        )

        sha8 = run["sha256"]["recommendation.json"][:8]
        code, shown = owner_run(w.env, approve_args(folder, "organization"))
        assert code == 0, f"`std policy approve` exited {code}:\n{shown[-2000:]}"
        assert f"approve policy organization {sha8}" in shown, "the typed text is not <report sha8>"
        row = max((r for r in policy_rows(work_db) if r[0] == "organization"), key=lambda r: r[1])
        assert row[1] == 2, f"expected policy version 2 after the approval, got {row[1]}"
        stored = dict(
            zip(POLICY_COLUMNS, (row[4], list(row[5]), *row[6:10], *row[10:13]), strict=True)
        )
        for column in POLICY_COLUMNS:
            want = rec[column]
            have = stored[column]
            if column.startswith("tier3_band") and want is not None:
                have, want = float(have), approx(want)
            assert have == want, f"policy {column} is {have!r}, the recommendation says {want!r}"
