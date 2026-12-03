"""Unit tests of the shared lock-wait knob (owner decision #285 item 9, 2026-11-18, logged 12-03).

Every unbounded advisory-lock wait gets ONE shared helper with a 60 s default: the config key is
the single injectable wait (the contract tests of P3-S07 inject 2 s through it and never wait
60). This file pins the two config facts without any wait: the shared default is 60, and the
backup wait (excluded by the decision) keeps its documented default of 3600 unchanged.

Expected values come from the decision's text, not from running code (L2). The same `.env`
loader as `test_config.py` (the three required URLs only; every other key at its default).
"""

from __future__ import annotations

import contextlib
from pathlib import Path

from standard.config import Settings

URLS = {
    "STD_ADMIN_URL": "postgresql://std_admin:***@127.0.0.1:5433/postgres",
    "STD_REF_URL": "postgresql://std_app:***@127.0.0.1:5433/stdref",
    "STD_WORK_URL": "postgresql://std_app:***@127.0.0.1:5433/stdwork",
}


def load(folder: Path, values: dict[str, str]) -> Settings:
    path = folder / ".env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(0o600)
    with contextlib.chdir(folder):
        return Settings()


def test_P3_S07_LW05_the_shared_lock_wait_defaults_to_60_seconds(tmp_path: Path) -> None:
    """The one shared helper's wait: `STD_LOCK_WAIT_S`, default 60 (decision #285-9: "ONE
    shared 60 s helper"). Read from the config default — no lock, no wait."""
    s = load(tmp_path, URLS)
    # missing today: `AttributeError` is the red proof — the shared helper and its key do not
    assert s.std_lock_wait_s == 60  # type: ignore[attr-defined]


def test_P3_S07_LW06_the_shared_knob_is_an_int_and_reads_the_environment(tmp_path: Path) -> None:
    """The knob is injectable per command (the contract tests run commands with 2 s): an
    integer read from the environment, bounded at 1 like every other wait."""
    s = load(tmp_path, {**URLS, "STD_LOCK_WAIT_S": "2"})
    assert s.std_lock_wait_s == 2


def test_P3_S07_LW07_backup_keeps_its_documented_lock_wait_default(tmp_path: Path) -> None:
    """Backup is excluded from the helper: `STD_BACKUP_LOCK_WAIT_S` keeps its documented
    default of 3600 (P3-S09: "a starting value"; config.py) — the helper must not merge it."""
    s = load(tmp_path, URLS)
    assert s.std_backup_lock_wait_s == 3600
