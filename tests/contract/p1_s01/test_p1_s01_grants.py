"""P1-S01 T05 (added by the lead's decision P0-S15-Q (3), HANDOFF): `std_app` reads `public_api`.

P0-S15 gave `public_api` to `stdref_reader` only. Phase 1 calls `public_api.resolve` and reads its
views as `std_app`, so a Phase 1 migration grants USAGE on the schema, SELECT on its views and
EXECUTE on its functions. Before it, both calls fail with "permission denied".
"""

from __future__ import annotations

import psycopg
import pytest
from support.containers import PgServer


def test_P1_S01_T05_std_app_reads_public_api(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with psycopg.connect(refdb.app_url("stdref"), autocommit=True) as app:
        # A view (contract version 1.0, 10-phase-0.md P0-S15) and a table-backed view.
        assert app.execute("SELECT major, minor FROM public_api.contract_version").fetchone() == (
            1,
            0,
        )
        assert app.execute("SELECT count(*) FROM public_api.entity").fetchone() is not None
        # An id without redirect resolves to itself (the plan's recursive CTE ends at depth 0).
        assert app.execute("SELECT public_api.resolve(123456789)").fetchone() == (123456789,)
