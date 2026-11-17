"""P2-S09 contract test T04 (30-phase-2.md P2-S09, step 7): `--final` runs once per configuration
hash. The hash is of the config file content (the surface is described in p2_s09_world.py)."""

from __future__ import annotations

from pathlib import Path

from p2_s09_world import bench_world, printed
from p2_s10_world import event_count
from support.containers import PgServer, WorkDb


def test_P2_S09_T04_a_second_final_with_the_same_config_is_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        config = w.config()
        w.only_run(w.bench(config, "--final"))
        assert event_count(work_db, "benchmark.final") == 1, "no benchmark.final event"

        again = w.bench(config, "--final")

        assert again.returncode != 0, f"a second --final was not refused:\n{printed(again)[-2000:]}"
        assert "final" in printed(again).lower(), (
            f"the refusal does not name --final:\n{printed(again)}"
        )
        assert len(w.runs()) == 1, "the refused run wrote a report folder"
        assert event_count(work_db, "benchmark.final") == 1, "the refused run recorded an event"

        # Controls: another configuration may run --final, and a run without --final is not limited.
        other = w.config(name=f"{w.name}-b", k_values="[1, 5]")
        w.only_run(w.bench(other, "--final"), f"{w.name}-b")
        assert w.bench(config).returncode == 0, "a normal run was refused after a final run"
