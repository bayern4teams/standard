"""P2-S06 contract tests T05 and T06 (30-phase-2.md P2-S06): the tools of tier 3.

T05: `search_reference` for an organization calls no embedder (the request log of a real HTTP
server that records every request), `get_children` caps at 50, an unknown tool name gets an error
message and no exception. T06: the same tool calls run in a container with `--network none`
against a local Unix socket that forwards to refdb give the same results as in the test process.
The data is committed to refdb with negative IDs and removed afterwards. The surface the tests use
is described in p2_s06_world.py.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg
from p2_s06_world import (
    CAP_CHILDREN,
    SocketForward,
    embed_client,
    model_server,
    planted,
    run_offline,
)
from support.containers import PgServer


def ids_of(result: dict[str, Any]) -> list[int]:
    assert "error" not in result, f"the tool answered an error: {result.get('error')}"
    return [int(item["entity_id"]) for item in result["result"]]


def test_P2_S06_T05_tools_without_embedder_capped_children_unknown_name(
    refdb: PgServer, tmp_path: Path
) -> None:
    from standard.match.tier3 import call_tool

    server = model_server(lambda method, path, body: (500, {"error": "no embedder in this test"}))
    try:
        with (
            planted(refdb) as p,
            psycopg.connect(refdb.app_url("stdref"), autocommit=True) as ref,
        ):
            client = embed_client(tmp_path, server.url)

            found = call_tool(
                ref,
                client,
                "search_reference",
                {"text": p.name, "entity_type": "organization", "limit": 5},
            )
            assert p.org in ids_of(found), "search_reference did not find the planted organization"
            assert server.requests == [], (
                f"an organization search called the embedder {len(server.requests)} times"
            )

            for arguments in ({"entity_id": p.parent, "limit": 1000}, {"entity_id": p.parent}):
                got = ids_of(call_tool(ref, client, "get_children", arguments))
                assert len(got) == CAP_CHILDREN, f"{arguments}: {len(got)} children, cap is 50"
                assert len(set(got)) == len(got), "get_children repeated a child"
                assert set(got) <= {p.org, *p.children}, "get_children returned a stranger"
            few = ids_of(
                call_tool(ref, client, "get_children", {"entity_id": p.parent, "limit": 7})
            )
            assert len(few) == 7, f"limit 7 gave {len(few)} children"

            unknown = call_tool(ref, client, "drop_all_tables", {"entity_id": p.org})
            error = unknown.get("error")
            assert isinstance(error, str) and "drop_all_tables" in error, (
                f"an unknown tool name must give an error message naming it, got {unknown}"
            )
    finally:
        server.close()


def test_P2_S06_T06_tools_give_the_same_results_without_a_network(
    refdb: PgServer, tmp_path: Path
) -> None:
    from standard.match.tier3 import call_tool

    server = model_server(lambda method, path, body: (500, {"error": "no embedder in this test"}))
    socket_dir = tmp_path / "s"
    socket_dir.mkdir()
    forward = SocketForward(socket_dir, refdb.host, refdb.port)
    try:
        with (
            planted(refdb) as p,
            psycopg.connect(refdb.app_url("stdref"), autocommit=True) as ref,
        ):
            calls = [
                {"name": "search_reference",
                 "arguments": {"text": p.name, "entity_type": "organization", "limit": 5}},
                {"name": "get_entity", "arguments": {"entity_id": p.org}},
                {"name": "get_parents", "arguments": {"entity_id": p.org}},
                {"name": "get_children", "arguments": {"entity_id": p.parent, "limit": 50}},
            ]  # fmt: skip
            client = embed_client(tmp_path, server.url)
            here = [call_tool(ref, client, c["name"], c["arguments"]) for c in calls]
            code, logs, mode = run_offline(refdb, socket_dir, calls)
    finally:
        forward.close()
        server.close()

    assert mode == "none", f"the container's network mode is {mode!r}, not 'none'"
    assert "NETWORK=none" in logs, f"the container had a network:\n{logs[-1500:]}"
    assert code == 0, f"the tools failed in the container (exit {code}):\n{logs[-3000:]}"
    lines = [ln for ln in logs.splitlines() if ln.startswith("RESULTS=")]
    assert len(lines) == 1, f"no RESULTS line in the container output:\n{logs[-1500:]}"
    there = json.loads(lines[0].removeprefix("RESULTS="))

    # The calls found what was planted (so equal empty answers cannot pass) ...
    assert p.org in ids_of(here[0]), "search_reference did not find the planted organization"
    assert here[1]["result"]["entity_id"] == p.org, "get_entity answered another entity"
    assert ids_of(here[2]) == [p.parent], "get_parents did not give the planted parent"
    assert len(ids_of(here[3])) == CAP_CHILDREN
    # ... and the container gave the same answers.
    assert json.dumps(there, sort_keys=True) == json.dumps(here, sort_keys=True), (
        "the tool results in the container differ from the results in the test process"
    )
