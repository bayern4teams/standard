"""The probe test of the mutation spike (03-test-strategy.md §6, P0-S01-T09).

Not collected by a normal run (the file name does not match test_*.py); `mutation_gate.py --probe`
passes it to mutmut explicitly. It opens a real PostgreSQL connection through the session-scoped
`src_pg` fixture (plain pinned PostgreSQL 16.15; `refdb` needs P0-S02 and P0-S04, #136), so the run
proves that forked mutants work with a database fixture.

It imports the probe as `tests.support.mutation_probe`: mutmut names mutants after the file path,
and the trampoline records the module name, so the two must match.

With STD_PROBE_PLUGIN_REPORT set, it writes what the pytest run it is part of loaded to that file
as JSON (#148, P0-S01-T09): the PYTEST_DISABLE_PLUGIN_AUTOLOAD value, and for every installed
pytest11 entry point its distribution and whether it is registered in this run.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg
import pytest

from tests.support.mutation_probe import add

if TYPE_CHECKING:
    from support.containers import PgServer


def write_plugin_report(path: str, pm: pytest.PytestPluginManager) -> None:
    modules = {getattr(plugin, "__name__", None) for plugin in pm.get_plugins()}
    entry_points = []
    for ep in importlib.metadata.entry_points(group="pytest11"):
        registered = pm.get_plugin(ep.name) is not None or ep.module in modules
        dist = ep.dist.name if ep.dist else ""
        entry_points.append({"dist": dist, "name": ep.name, "registered": registered})
    report = {
        "autoload_disabled": os.environ.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD"),
        "entry_points": entry_points,
    }
    Path(path).write_text(json.dumps(report, sort_keys=True), encoding="utf-8")


def test_probe_add(src_pg: PgServer, request: pytest.FixtureRequest) -> None:
    report = os.environ.get("STD_PROBE_PLUGIN_REPORT")
    if report:
        write_plugin_report(report, request.config.pluginmanager)
    with psycopg.connect(src_pg.admin_url("src"), connect_timeout=10) as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)
    assert add(2, 3) == 5
