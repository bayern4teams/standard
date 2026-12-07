"""P1-S07 red-team probes (round 1). Copy into tests/contract/p1_s07/ for the run only, remove
after (the P0-S16 pattern). Five probes of the red team (cap #153), attacking the claims of
evidence/P1-S07/progress.md: re-run without repeated calls and resume where a failed run stopped
(choice 2), failure model choice 5, the log-line contract (choice 6), label extraction edges,
the migration shape (choice 8) and the run lock. Real services only (03 §4): the #296 remote
libpostal (via the fixture's counting proxy) and own plain HTTP servers (real sockets, no mock).
"""

from __future__ import annotations

import json
import re
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from p1_s06_world import out
from support.cli import run_std
from p1_s07_world import (
    model_sha256,
    parse_lines,
    recovered,
    run_checked,
    run_text,
    server_parse_calls,
    suggestions,
    unique_rows,
    world,
)
from support.containers import LOOPBACK, HttpService, PgServer, WorkDb

FAIL_EVENT_SQL = (
    "SELECT count(*) FROM work.decision_event WHERE action = 'suggestion.record' "
    "AND subject_kind = 'run' AND subject_id = %s AND reason ~* 'recovery' "
    "AND reason ~* 'fail|error|unreachable|unavailable'"
)


def point_env(w: Any, url: str) -> None:  # the .env is re-read by every `std run` (cwd file)
    text = w.env.read_text(encoding="utf-8")
    w.env.write_text(
        re.sub(r"(?m)^STD_LIBPOSTAL_URL=.*$", f"STD_LIBPOSTAL_URL={url}", text), encoding="utf-8"
    )


def run_id_of(w: Any) -> int:
    return int(w.scalar("SELECT max(run_id) FROM work.run WHERE binding_id = %s", [w.binding_id]))


def fail_events(w: Any) -> int:
    return int(w.scalar(FAIL_EVENT_SQL, [str(run_id_of(w))]))


def dup_rows(w: Any) -> int:  # choice 8: the PK (value_id, source, component) forbids these
    return int(
        w.scalar(
            "SELECT count(*) FROM (SELECT value_id, source, component "
            "FROM work.recovery_suggestion GROUP BY 1, 2, 3 HAVING count(*) > 1) d"
        )
    )


class _Server:
    """A plain threaded HTTP server on loopback (a real socket service, like the dead-port
    stopped_libpostal of the tests themselves): the caller gives per-path handlers."""

    def __init__(self, health: Any, parse: Any) -> None:
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                outer.hits["health"] += 1
                outer._reply(self, 200, outer.health())

            def do_POST(self) -> None:  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.hits["parse"] += 1
                status, payload = outer.parse(body)
                outer._reply(self, status, payload)

            def log_message(self, *a: Any) -> None:
                pass

        self.health, self.parse = health, parse
        self.hits = {"health": 0, "parse": 0}
        self.srv = ThreadingHTTPServer((LOOPBACK, 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://{LOOPBACK}:{self.srv.server_address[1]}"

    @staticmethod
    def _reply(h: BaseHTTPRequestHandler, status: int, payload: str) -> None:
        data = payload.encode()
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)

    def stop(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def __enter__(self) -> "_Server":
        return self

    def __exit__(self, *a: Any) -> None:
        self.stop()


def relay_server(upstream: str, fail_after: int) -> _Server:
    """Forwards to the real service; the parse number > fail_after is answered with 502 (the
    service dying between two batches), so only the first batch of a run reaches libpostal."""

    def health() -> str:
        with urllib.request.urlopen(f"{upstream}/health", timeout=30) as r:  # noqa: S310
            return r.read().decode()

    def parse(body: bytes) -> tuple[int, str]:
        n = _relay_n["parse"] + 1
        if n > fail_after:
            return 502, '{"error": "red-team relay: refusing after the first batch"}'
        req = urllib.request.Request(  # noqa: S310
            f"{upstream}/parse", data=body, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310
            _relay_n["parse"] = n
            return 200, r.read().decode()

    _relay_n["parse"] = 0  # the health pass-through carries the service's own sha
    return _Server(health, parse)


_relay_n: dict[str, int] = {"parse": 0}


def direct_parse(service: HttpService, addresses: list[str]) -> list[dict[str, Any]]:
    """The red team's own call to the real service (expected values from the service itself,
    never from std's code: L2)."""
    req = urllib.request.Request(  # noqa: S310
        f"{service.url}/parse",
        data=json.dumps({"addresses": addresses}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310
        return json.loads(r.read().decode())


# ------------------------------------------------------------------ RT07-01 re-run idempotence


@pytest.mark.libpostal
def test_RT07_01_rerun_makes_no_calls_and_no_duplicates(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    with world(refdb, src_pg, work_db, tmp_path, unique_rows(3, "rt01"), libpostal=libpostal) as w:
        r1 = run_checked(w)
        assert parse_lines(run_text(r1)) == 1, out(r1)
        before2 = server_parse_calls(libpostal)
        r2 = run_checked(w)  # progress.md choice 2: "a re-run does not repeat calls"
        assert parse_lines(run_text(r2)) == 0, out(r2)
        assert server_parse_calls(libpostal) == before2, "the re-run called libpostal again"
        assert len(recovered(w)) == 3 and len(suggestions(w)) == 6, suggestions(w)
        assert dup_rows(w) == 0
        # choice 8: the grant to std_app is SELECT/INSERT/UPDATE, no DELETE.
        grants = {
            g["privilege_type"]
            for g in w.rows(
                "SELECT privilege_type FROM information_schema.role_table_grants "
                "WHERE table_name = 'recovery_suggestion' AND grantee = 'std_app'"
            )
        }
        assert grants == {"SELECT", "INSERT", "UPDATE"}, grants


# ------------------------------------------------- RT07-02 batch 2 dies: keep batch 1, resume


@pytest.mark.libpostal
def test_RT07_02_second_batch_fails_then_the_run_resumes_where_it_stopped(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    n = 600  # two batches; only the first must survive the relay's 502
    with world(refdb, src_pg, work_db, tmp_path, unique_rows(n, "rt02"), libpostal=libpostal) as w:
        sha = model_sha256(libpostal)
        with relay_server(libpostal.url, fail_after=1) as relay:
            point_env(w, relay.url)
            before = server_parse_calls(libpostal)
            r = run_checked(w)  # exit 0, run done (choice 5) although batch 2 was refused
            text = run_text(r)
            assert parse_lines(text) == 2, out(r)  # both calls logged before being sent (choice 6)
            assert server_parse_calls(libpostal) - before == 1  # only batch 1 reached the service
            got = recovered(w)
            assert len(got) == 500, f"batch 1 must be kept: {len(got)} values recovered"
            assert fail_events(w) == 1, "choice 5: exactly one failure event on subject run"
            missing = w.rows(
                "SELECT count(*) AS c FROM work.observed_value o "
                "JOIN work.value_mapping m ON m.value_id = o.value_id AND m.valid_to IS NULL "
                "WHERE o.binding_id = %s AND NOT EXISTS "
                "(SELECT 1 FROM work.recovery_suggestion s WHERE s.value_id = o.value_id)",
                [w.binding_id],
            )[0]["c"]
            assert missing == 100, f"the stopped values: {missing}"

        point_env(w, libpostal.url)  # the service is back
        before = server_parse_calls(libpostal)
        r2 = run_checked(w)
        assert parse_lines(run_text(r2)) == 1, out(r2)  # "continues where it stopped": 100 left
        assert server_parse_calls(libpostal) - before == 1
        got = recovered(w)
        assert len(got) == n, f"after resume: {len(got)} of {n}"
        assert fail_events(w) == 0, "the resumed run must not write a second failure event"
        assert dup_rows(w) == 0
        assert all(c.get("country") == "canada" for c in got.values())
        sha2 = w.rows(
            "SELECT DISTINCT e.evidence->>'model_sha256' AS s FROM work.recovery_suggestion s "
            "JOIN work.decision_event e USING (event_id)",
            [],
        )
        assert [x["s"] for x in sha2] == [sha], sha2  # own SQL: the stored checksum is the service's


# ------------------------------------------- RT07-03 hostile addresses and label edges (real)


ADDRESSES = {
    "sql": "1 Main St'); DROP TABLE work.recovery_suggestion; --, Toronto, ON, Canada",
    "dollar": "$$1 Dollar St, Toronto, Canada$$",
    "cyrillic": "1 Main St, Торонто, Канада",
    "garbage": "zzz qqq wwww nothing at all here",
    "upper": "1 MAIN ST, TORONTO, ON, CANADA",
    "long": "9 " + "Long Street Apt 3 " * 400 + ", Toronto, ON, Canada",
    "newline": "1 Main St\nToronto, ON, Canada",
    "dup": "77 Dup Ave, Toronto, ON, Canada",
    "onlycountry": "Canada",
}


@pytest.mark.libpostal
def test_RT07_03_hostile_addresses_and_label_edges_vs_the_real_service(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    keys = list(ADDRESSES)
    # The expectation is the service's own answer for the same batch, taken before the run (L2).
    resp = direct_parse(libpostal, [ADDRESSES[k] for k in keys])
    assert len(resp) == len(keys)
    expected: dict[str, dict[str, str]] = {}
    for k, item in zip(keys, resp, strict=True):
        labels: dict[str, str] = {}
        for c in item.get("components", []):
            labels.setdefault(c["label"], c["value"])
        expected[k] = {c: labels[c] for c in ("country", "city") if labels.get(c)}
    rows = [(f'zz p1s07 rt03 {k}', ADDRESSES[k]) for k in keys]
    rows.append(("zz p1s07 rt03 dup2", ADDRESSES["dup"]))  # the same address, second value
    rows.append(('zz p1s07 rt03 "; drop', ADDRESSES["dup"]))  # hostile value, third duplicate
    expected["dup2"] = expected["dup"]
    expected['"; drop'] = expected["dup"]
    expected["dup"] = expected["dup"]
    # one value whose address is empty is never sent (the step's own eligibility rule)
    rows.append(("zz p1s07 rt03 emptyaddr", ""))
    with world(refdb, src_pg, work_db, tmp_path, rows, libpostal=libpostal) as w:
        before = server_parse_calls(libpostal)
        r = run_checked(w)
        assert parse_lines(run_text(r)) == 1, out(r)  # 10 sent values: one batch, one call
        assert server_parse_calls(libpostal) - before == 1
        got = recovered(w)
        for k in keys:
            assert got.get(f"zz p1s07 rt03 {k}", {}) == expected[k], (
                k,
                ADDRESSES[k],
                got.get(f"zz p1s07 rt03 {k}"),
                expected[k],
            )
        assert got.get("zz p1s07 rt03 emptyaddr", {}) == {}  # empty address: never sent
        assert got.get("zz p1s07 rt03 dup2") == expected["dup"]
        assert 'zz p1s07 rt03 "; drop' in got  # hostile value round-trips through the stream
        # the SQLi attempt is inert: the table holds exactly the suggestions this run earned
        n = w.scalar("SELECT count(*) FROM work.recovery_suggestion")
        assert n == sum(len(v) for v in got.values()), (n, got)
        assert n > 0, got  # "1 MAIN ST ... CANADA" must have been recovered
        assert dup_rows(w) == 0


# ------------------------------------------------------ RT07-04 bad service shapes (own server)


def ok_health(sha: str = "0" * 64) -> Any:
    return lambda: json.dumps({"status": "ok", "model_sha256": sha})


BAD_SHAPES = {
    "short-results": (ok_health(), lambda b: (200, "[]")),  # fewer results than addresses
    "no-components-key": (ok_health(), lambda b: (200, '[{"input": "x"}]')),
    "health-without-sha": (lambda: json.dumps({"status": "ok"}), lambda b: (200, "[]")),
    "not-json": (ok_health(), lambda b: (200, "this is not json")),
}


@pytest.mark.libpostal
@pytest.mark.parametrize("shape", sorted(BAD_SHAPES))
def test_RT07_04_bad_service_shape_fails_the_recovery_not_the_run(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    libpostal: HttpService,
    tmp_path: Path,
    shape: str,
) -> None:
    del libpostal  # this probe serves the responses itself (a real socket, no mock)
    health, parse = BAD_SHAPES[shape]
    with _Server(health, parse) as srv, world(
        refdb, src_pg, work_db, tmp_path, [("zz p1s07 rt04 bad", "1 Main St, Toronto, ON, Canada")],
        libpostal=HttpService(url=srv.url),
    ) as w:
        r = run_checked(w)  # exit 0, run `done` — progress.md choice 5: ValueError/KeyError caught
        assert suggestions(w) == [], suggestions(w)
        assert fail_events(w) == 1, f"{shape}: no single failure event; output:\n{out(r)}"


@pytest.mark.libpostal
def test_RT07_04b_duplicate_labels_store_one_row_per_component(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    del libpostal
    comps = [
        {"label": "country", "value": "alpha"},
        {"label": "country", "value": "canada"},
        {"label": "city", "value": "toronto"},
        {"label": "city", "value": "second"},
        {"label": "road", "value": "main st"},
    ]
    parse = lambda b: (200, json.dumps([{"input": "x", "components": comps}]))  # noqa: E731
    with _Server(ok_health(), parse) as srv, world(
        refdb, src_pg, work_db, tmp_path, [("zz p1s07 rt04 duplabel", "1 Main St, Toronto")]
        , libpostal=HttpService(url=srv.url)
    ) as w:
        run_checked(w)
        rows = {x["component"]: x for x in suggestions(w)}
        assert set(rows) == {"country", "city"}, rows  # the unknown label `road` ignored
        assert rows["country"]["recovered_value"] in ("alpha", "canada"), rows
        assert rows["city"]["recovered_value"] in ("toronto", "second"), rows
        assert fail_events(w) == 0
        assert isinstance(rows["country"]["tier0_result"], dict)
        assert "state" in rows["country"]["tier0_result"]


# ------------------------------------------------------------------ RT07-05 concurrent runs


@pytest.mark.libpostal
def test_RT07_05_two_concurrent_runs_same_binding(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    n = 300  # large enough that the two launches overlap
    with world(refdb, src_pg, work_db, tmp_path, unique_rows(n, "rt05"), libpostal=libpostal) as w:
        before_runs = int(w.scalar("SELECT count(*) FROM work.run"))
        before_calls = server_parse_calls(libpostal)
        results: list[Any] = [None, None]

        def go(i: int) -> None:
            results[i] = run_std(["run", "--binding", str(w.binding_id)], w.env)

        threads = [threading.Thread(target=go, args=(i,)) for i in (0, 1)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=600)
            assert not t.is_alive(), "a concurrent run hung"
        rcs = [r.returncode for r in results]
        assert sum(rc == 0 for rc in rcs) == 1, f"rcs={rcs}"
        loser = [r for r in results if r.returncode != 0][0]
        assert "already active" in (loser.stdout or "") + (loser.stderr or ""), out(loser)
        runs = w.rows("SELECT status FROM work.run WHERE run_id > %s", [before_runs])
        assert [x["status"] for x in runs] == ["done"], runs  # the refused one wrote no run row
        assert len(recovered(w)) == n
        assert server_parse_calls(libpostal) - before_calls == 1  # exactly one recovery ran
        assert dup_rows(w) == 0
