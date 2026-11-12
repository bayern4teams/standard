"""P1-S09 contract tests T07 and T08 (20-phase-1.md P1-S09).

T07 is a measurement on a 1,000,000-row table with N = 10,000: it records the time per chunk, the
dead tuples and the final size (a JSON file; the folder is `STD_TEST_EVIDENCE_DIR` or the test's
temporary folder, and the numbers are printed too) and passes on the equality of T01.

T08: a second process inserts 10,000 rows while `apply` runs. `apply` must not fail, every row
is either written or still NULL but never wrong, and the next `apply` writes the rest.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Any

import psycopg
from p1_s04_world import out
from p1_s09_world import (
    World,
    assert_all_written,
    compare,
    connect,
    oracle,
    scalar,
    table_size,
    world,
)
from support.containers import PgServer, WorkDb

RUNNING = "SELECT 1 FROM work.write_batch WHERE binding_id = %s AND status = 'running'"
SAMPLE_S = 1.0
INSERTS = 10_000
BATCH = 500


class Sampler(threading.Thread):
    """Samples the batch (`chunks_done`, status) and the source table (dead tuples, size) of a
    running `apply` once per `SAMPLE_S` seconds, on its own connections."""

    def __init__(self, w: World) -> None:
        super().__init__(daemon=True)
        self.w = w
        self.stop = threading.Event()
        self.samples: list[dict[str, Any]] = []
        self.error: BaseException | None = None

    def run(self) -> None:
        try:
            t0 = time.monotonic()
            with (
                psycopg.connect(self.w.work.admin_url(), autocommit=True) as work,
                connect(self.w.db, autocommit=True) as src,
            ):
                while not self.stop.is_set():
                    batch = work.execute(
                        "SELECT chunks_done, chunks_total, status FROM work.write_batch "
                        "WHERE binding_id = %s ORDER BY batch_id DESC LIMIT 1",
                        [self.w.binding_id],
                    ).fetchone()
                    stat = src.execute(
                        "SELECT n_dead_tup, pg_relation_size('public.t') FROM pg_stat_user_tables "
                        "WHERE relid = 'public.t'::regclass"
                    ).fetchone()
                    if batch and stat:
                        self.samples.append(
                            {
                                "t": round(time.monotonic() - t0, 2),
                                "chunks_done": batch[0],
                                "chunks_total": batch[1],
                                "status": batch[2],
                                "n_dead_tup": stat[0],
                                "size": stat[1],
                            }
                        )
                    self.stop.wait(SAMPLE_S)
        except BaseException as exc:  # reported by the test after join
            self.error = exc


def test_P1_S09_T07_one_million_rows_in_chunks_of_ten_thousand_match_the_oracle(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    rows = 1_000_000
    with world(refdb, src_pg, work_db, tmp_path, rng, rows=rows, values=600) as w:
        assert scalar(w.db, "SELECT count(*) FROM public.t") == rows
        want = oracle(w.work, w.binding_id)
        size_before = table_size(w.db)
        sampler = Sampler(w)
        sampler.start()
        started = time.monotonic()
        r = w.apply(chunk_rows=10_000)
        elapsed = time.monotonic() - started
        sampler.stop.set()
        sampler.join(timeout=30)
        assert r.returncode == 0, f"`apply` exited {r.returncode}:\n{out(r)}"
        assert sampler.error is None, f"the sampler failed: {sampler.error!r}"

        [batch] = w.batches()
        firsts: dict[int, float] = {}  # chunks_done -> first time it was seen
        for s in sampler.samples:
            firsts.setdefault(s["chunks_done"], s["t"])
        record = {
            "rows": rows,
            "chunk_rows": 10_000,
            "chunks_total": batch["chunks_total"],
            "seconds_total": round(elapsed, 1),
            "size_before": size_before,
            "size_after": table_size(w.db),
            "first_seen_seconds_by_chunks_done": firsts,
            "samples": sampler.samples,
        }
        folder = Path(os.environ.get("STD_TEST_EVIDENCE_DIR") or tmp_path)
        (folder / "P1-S09-T07-measurement.json").write_text(json.dumps(record), encoding="utf-8")
        print(  # the measurement goes to the log too
            f"P1-S09 T07: {rows} rows, {batch['chunks_total']} chunks, {elapsed:.0f} s, "
            f"size {size_before} -> {record['size_after']}, max dead tuples "
            f"{max((s['n_dead_tup'] for s in sampler.samples), default=None)}"
        )
        assert_all_written(compare(w, want, table_rows=rows), want, rows)


def test_P1_S09_T08_inserts_during_apply_are_written_or_null_never_wrong(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    rows = 100_000
    with world(
        refdb, src_pg, work_db, tmp_path, rng, rows=rows, values=200, companies=25, context=True
    ) as w:
        want = oracle(w.work, w.binding_id)
        with connect(w.db, autocommit=True) as conn:
            copies = conn.execute(
                "SELECT skills, company_id, country FROM public.t WHERE skills IS NOT NULL "
                "ORDER BY random() LIMIT %s",
                [INSERTS],
            ).fetchall()
        assert len(copies) == INSERTS
        applying = threading.Event()  # set when apply has returned
        report: dict[str, Any] = {"during": 0, "inserted": 0, "error": None}

        def insert_rows() -> None:
            """A second process's work: copies of existing (value, company, country) combinations,
            so that every new row has a mapping; the first batch starts when apply's batch runs."""
            try:
                with (
                    psycopg.connect(w.work.admin_url(), autocommit=True) as work,
                    connect(w.db, autocommit=True) as src,
                    src.cursor() as cur,
                ):
                    while (
                        not applying.is_set()
                        and not work.execute(
                            RUNNING,
                            [w.binding_id],
                        ).fetchone()
                    ):
                        time.sleep(0.05)
                    for i in range(0, INSERTS, BATCH):
                        running = work.execute(RUNNING, [w.binding_id]).fetchone()
                        report["during"] += bool(running)
                        cur.executemany(
                            "INSERT INTO public.t (id, skills, company_id, country, note) "
                            "VALUES (%s, %s, %s, %s, 'x')",
                            [(rows + 1 + i + j, *c) for j, c in enumerate(copies[i : i + BATCH])],
                        )
                        report["inserted"] += BATCH
                        time.sleep(0.1)
            except BaseException as exc:  # reported by the test after join
                report["error"] = exc

        inserter = threading.Thread(target=insert_rows, daemon=True)
        inserter.start()
        r = w.apply(chunk_rows=2_000)
        applying.set()
        inserter.join(timeout=600)
        assert report["error"] is None, f"the inserting process failed: {report['error']!r}"
        assert report["inserted"] == INSERTS, report

        assert r.returncode == 0, (
            f"`apply` exited {r.returncode} with concurrent inserts:\n{out(r)}"
        )
        [batch] = w.batches()
        assert batch["status"] == "done", batch
        assert report["during"] >= 1, (
            "no insert batch started while apply ran: the test proved nothing"
        )
        total = rows + INSERTS
        mid = compare(w, want, table_rows=total)
        assert mid.wrong_count == 0, f"{mid.wrong_count} wrong rows, first: {mid.wrong}"
        assert mid.written > 0, "apply wrote nothing"

        w.apply_ok(chunk_rows=2_000)  # "rows added after the run are written by the next apply"

        assert_all_written(compare(w, want, table_rows=total), want, total)
