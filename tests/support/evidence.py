"""Evidence helpers (03-test-strategy.md §8).

`save_sql` and `save_json` write into `evidence/<step>/`, where the step is taken from the folder
of the running test (`tests/contract/p0_s04/...` -> `P0-S04`). Evidence holds counts, hashes, IDs,
timings and statuses only: never values from source rows or reference data (B6), never credentials.

`record_fact` and `register_secret` write into the run folder that `scripts/verify.sh` creates
(`STD_TEST_RUN_DIR`). verify.sh copies the facts (image digests, GPU model IDs) into verify.json and
scans every log for the registered secrets (02 §3.2). Without verify.sh they are not recorded.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

REPO = Path(os.environ.get("STD_REPO_ROOT") or Path(__file__).resolve().parents[2])
_STEP_DIR = re.compile(r"tests/contract/p(\d+)_s(\d{2})/")
_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


def current_step() -> str:
    """The step ID of the running contract test, from PYTEST_CURRENT_TEST."""
    current = os.environ.get("PYTEST_CURRENT_TEST", "")
    m = _STEP_DIR.search(current.replace(os.sep, "/"))
    if not m:
        raise RuntimeError(
            f"evidence helpers work only inside a contract test under tests/contract/p<x>_s<yy>/; "
            f"PYTEST_CURRENT_TEST={current!r}"
        )
    return f"P{m.group(1)}-S{m.group(2)}"


def _target(*parts: str) -> Path:
    path = REPO / "evidence" / current_step()
    for part in parts:
        path = path / part
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _check_name(name: str) -> None:
    if not _NAME.match(name):
        raise ValueError(f"evidence name {name!r} must match [A-Za-z0-9_.-]+")


def save_sql(name: str, sql: str, rows: list[Any] | list[tuple[Any, ...]]) -> Path:
    """Write the SQL a test used and its resulting counts to evidence/<step>/sql/<name>.txt."""
    _check_name(name)
    path = _target("sql", f"{name}.txt")
    lines = [sql.strip(), "", "-- rows (counts, IDs and statuses only; B6)"]
    lines += [json.dumps(list(r) if isinstance(r, tuple) else r, default=str) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def save_json(name: str, obj: Any) -> Path:
    """Write obj as evidence/<step>/<name>.json."""
    _check_name(name)
    path = _target(f"{name}.json")
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    return path


def _run_dir() -> Path | None:
    value = os.environ.get("STD_TEST_RUN_DIR")
    return Path(value) if value else None


def record_fact(kind: str, key: str, value: Any) -> None:
    """Append one run fact (for example kind="image") for verify.sh to put into verify.json."""
    run_dir = _run_dir()
    if run_dir is None:
        return
    with (run_dir / "facts.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": kind, "key": key, "value": value}, default=str) + "\n")


def register_secret(value: str) -> None:
    """Register a test secret; verify.sh fails the run if a log contains it."""
    run_dir = _run_dir()
    if run_dir is None or not value:
        return
    path = run_dir / "secrets.txt"
    with path.open("a", encoding="utf-8") as f:
        f.write(value + "\n")
    path.chmod(0o600)
