"""The probe test of the mutation spike (03-test-strategy.md §6, P0-S01-T09).

Not collected by a normal run (the file name does not match test_*.py); `mutation_gate.py --probe`
passes it to mutmut explicitly. It opens a real PostgreSQL connection through the session-scoped
`src_pg` fixture (plain pinned PostgreSQL 16.15; `refdb` needs P0-S02 and P0-S04, #136), so the run
proves that forked mutants work with a database fixture.

It imports the probe as `tests.support.mutation_probe`: mutmut names mutants after the file path,
and the trampoline records the module name, so the two must match.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import psycopg

from tests.support.mutation_probe import add

if TYPE_CHECKING:
    from support.containers import PgServer


def test_probe_add(src_pg: PgServer) -> None:
    with psycopg.connect(src_pg.admin_url("src"), connect_timeout=10) as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)
    assert add(2, 3) == 5
