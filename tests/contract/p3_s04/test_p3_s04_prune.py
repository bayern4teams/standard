"""P3-S04 contract test T04 (40-phase-3.md P3-S04, step 4): `std refdata prune --source S` is
owner-only, lists the release folders with their sizes, deletes only after the typed confirmation,
and never deletes the active or the previous version (B3).

The world is three CIP releases that went through load, diff, impact and apply: v0 `superseded`,
v1 `superseded` (the previous one), v2 `active`. The folders are the test's own; the checks read the
file system and `ref.authority_release` directly (D1). The confirmation text is whatever the command
prints after `type exactly:` (02 §4); the plan fixes no text, no size format.
"""

from __future__ import annotations

import re
from pathlib import Path

from contract.p0_s07.p0_s07_refdata import out
from contract.p3_s02.p3_s02_world import CIP
from p3_s04_world import (
    PRUNE_V,
    prune_args,
    prune_under_terminal,
    release_status,
    three_releases,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

OWNER_ONLY = "owner-only command: run it yourself in a terminal"
SIZE = re.compile(r"\d+(?:[.,]\d+)?\s?(?:[KMGT]i?B|B|bytes?)\b", re.IGNORECASE)


def test_P3_S04_T04_prune_lists_sizes_deletes_after_confirmation_keeps_active_and_previous(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    v0, v1, v2 = PRUNE_V
    with three_releases(refdb, work_db, tmp_path) as f:
        assert [release_status(f.ref_url, CIP, v) for v in PRUNE_V] == [
            "superseded",
            "superseded",
            "active",
        ], "the three applied releases do not have the statuses superseded, superseded, active"
        assert all(f.exists(v) for v in PRUNE_V), "a release folder is missing before the prune"

        # No terminal: owner-only, exit 3, nothing deleted (02 §4).
        plain = run_std(prune_args(CIP), f.env)
        assert plain.returncode == 3, (
            f"prune without a terminal exited {plain.returncode}:\n{out(plain)}"
        )
        assert OWNER_ONLY in out(plain), out(plain)
        assert all(f.exists(v) for v in PRUNE_V), "prune without a terminal deleted a folder"

        # A terminal, the confirmation declined: the folders and their sizes are listed first, and
        # nothing is deleted.
        code, printed = prune_under_terminal(f.env, CIP, confirm=False)
        listed = [line for line in printed.splitlines() if v0 in line]
        assert listed, f"prune did not list the old folder {v0}:\n{printed[-2000:]}"
        assert any(SIZE.search(line) for line in listed), (
            f"the line of {v0} shows no size (a number and a unit like KB or MB): {listed}"
        )
        assert all(f.exists(v) for v in PRUNE_V), (
            f"a folder was deleted although the confirmation was declined (exit {code}):\n"
            f"{printed[-2000:]}"
        )

        # A terminal and the printed confirmation: only the older folder goes.
        code, printed = prune_under_terminal(f.env, CIP, confirm=True)
        assert code == 0, f"prune with the confirmation exited {code}:\n{printed[-2000:]}"
        assert not f.exists(v0), f"the old folder {v0} was not deleted:\n{printed[-2000:]}"
        assert f.exists(v1), f"the previous version {v1} was deleted"
        assert f.exists(v2), f"the active version {v2} was deleted"

        # Nothing older is left: a second prune keeps the previous and the active version.
        prune_under_terminal(f.env, CIP, confirm=True)
        assert f.exists(v1) and f.exists(v2), (
            "a second prune deleted the previous or active version"
        )
        assert [release_status(f.ref_url, CIP, v) for v in PRUNE_V] == [
            "superseded",
            "superseded",
            "active",
        ], "prune changed a release status"
