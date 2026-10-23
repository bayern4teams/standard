"""Test harness: pending steps, markers, strictness, container fixtures. LOCKED after P0-S01.

Pending steps (03-test-strategy.md §2): for every test under tests/contract/p<x>_s<yy>/ whose step
ID is listed in tests/pending.txt, a strict xfail is added. Such a test must fail; if it passes,
strict xfail reports it as failed. A failure in setup or teardown (a fixture error) is reported as
an error, never as an expected failure, so a broken harness cannot hide behind a pending step.

Strictness (AGENTS.md L7): the run must have strict_config, strict_markers and strict_xfail on
(`--strict`, or `strict = true` under [tool.pytest.ini_options]); otherwise the session stops.

No skips (03 §8, RT-OWN-03): a test or module that skips at run time is reported as failed, so
every pytest run (CI's pytest job, verify.sh, mutmut) fails on it. A pending step's xfail is not a
skip and stays an expected failure.

Hypothesis profiles (03 §7, RT-ALL-02): `ci` (max_examples=200, deadline=None) and `deep`
(max_examples=5000), both with print_blob=True; `ci` is loaded unless `--hypothesis-profile`
names another. A test's own @settings overrides the profile.
"""

from __future__ import annotations

import os
import random
import re
from collections.abc import Generator
from pathlib import Path

import pytest
from hypothesis import settings
from support import gen

# testcontainers' Ryuk reaper by its pinned digest (02 §1.2, 03 §3, #142). Set before testcontainers
# is imported: its config reads the variable at import time.
os.environ["RYUK_CONTAINER_IMAGE"] = (
    "testcontainers/ryuk:0.8.1"
    "@sha256:bf3f74a47dee0acda89aba4b2fc9c7fdcf994a084db02a2d06566f07baae022e"
)

# testcontainers' own reaper publishes its port on every interface and has no setting for the host
# address; support.containers starts the same pinned image on 127.0.0.1 instead (03 §3, RT-OWN-21).
os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"

settings.register_profile("ci", max_examples=200, deadline=None, print_blob=True)
settings.register_profile("deep", max_examples=5000, print_blob=True)
settings.load_profile("ci")

# The container fixtures of 03 §3 (refdb, refdb_loaded, src_pg, src_ch, argilla, libpostal,
# work_db, env_file).
pytest_plugins = ["support.containers"]

PENDING_FILE = Path(__file__).parent / "pending.txt"
PENDING_REASON = "pending step"
_STEP_ID = re.compile(r"^P\d+-S\d{2}$")
_STEP_DIR = re.compile(r"(?:^|/)tests/contract/p(\d+)_s(\d{2})/")

MARKERS = {
    "gpu": "needs the owner's GPU endpoint (03 §5); never skipped, deselected only by -m",
    "refdata": "reads real releases from STD_DATA_DIR (03 §9)",
    "review": "needs the Argilla compose stack",
    "review_browser": "drives a browser against Argilla (Playwright, #105)",
    "libpostal": "needs the local normalization-libpostal image (#104)",
    "acceptance": "runs on the owner's real databases in write mode R (03 §10)",
    "full_verify": "runs scripts/verify.sh itself; only verify.sh's last stage runs it (#139)",
}


def pending_steps() -> set[str]:
    steps = set()
    for n, raw in enumerate(PENDING_FILE.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if not _STEP_ID.match(line):
            raise pytest.UsageError(f"{PENDING_FILE}:{n}: {line!r} is not a step ID like P0-S04")
        steps.add(line)
    return steps


def step_of(path: Path) -> str | None:
    m = _STEP_DIR.search(path.as_posix())
    return f"P{m.group(1)}-S{m.group(2)}" if m else None


def pytest_configure(config: pytest.Config) -> None:
    for name, text in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {text}")
    strict = config.getini("strict")
    missing = [
        opt
        for opt in ("strict_config", "strict_markers", "strict_xfail")
        if not (config.getini(opt) if config.getini(opt) is not None else strict)
    ]
    if missing:
        raise pytest.UsageError(
            f"pytest must run strict (AGENTS.md L7); off: {', '.join(missing)}. Run with --strict, "
            "or set `strict = true` under [tool.pytest.ini_options] in pyproject.toml."
        )


def pytest_report_header(config: pytest.Config) -> str:
    return f"std test seed: STD_TEST_SEED={gen.SEED} (set it to reproduce this run)"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    pending = pending_steps()
    for item in items:
        step = step_of(Path(str(item.path)))
        if step in pending:
            # The literal reason is what scripts/guards/check_skips.py accepts as the mechanism.
            item.add_marker(pytest.mark.xfail(strict=True, reason="pending step"))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    rep = yield
    if (
        call.when != "call"
        and call.excinfo is not None
        and getattr(rep, "wasxfail", None) == PENDING_REASON
    ):
        # A setup or teardown error is an error, not an expected failure (03 §2).
        del rep.wasxfail
        rep.outcome = "failed"
    elif rep.skipped and not hasattr(rep, "wasxfail"):
        rep.outcome = "failed"  # skipped must be 0 (03 §8)
    return rep


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_make_collect_report(
    collector: pytest.Collector,
) -> Generator[None, pytest.CollectReport, pytest.CollectReport]:
    rep = yield
    if rep.skipped:
        rep.outcome = "failed"  # a module-level skip or importorskip; skipped must be 0 (03 §8)
    return rep


@pytest.fixture
def rng(request: pytest.FixtureRequest) -> random.Random:
    """A random generator seeded with the run seed and this test's node ID."""
    return gen.rng(request.node.nodeid)
