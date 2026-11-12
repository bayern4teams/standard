"""P1-S08: the files around the plan command (20-phase-1.md P1-S08).

- The plan folder `./writeback-plans/` is git-ignored.
- `.env.example` lists the key `SRC_<NAME>_DICT_PASSWORD` (the password of ClickHouse's `std_dict`
  in mode W).
"""

from __future__ import annotations

import subprocess

from support.cli import REPO


def test_P1_S08_plan_folder_is_git_ignored() -> None:
    r = subprocess.run(
        ["git", "check-ignore", "-q", "writeback-plans/testpg/1.sql"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, (
        "`writeback-plans/` is not in .gitignore: a plan file could be committed (exit "
        f"{r.returncode}: {r.stderr.strip()})"
    )


def test_P1_S08_env_example_lists_the_dict_password_key() -> None:
    text = (REPO / ".env.example").read_text(encoding="utf-8")
    assert "SRC_<NAME>_DICT_PASSWORD" in text, ".env.example has no SRC_<NAME>_DICT_PASSWORD"
