"""P1-S13 contract tests T03 and T04.

T03 repeats P0-S02 T07 against the running stack after the adapter has pushed to it (#105): the
Argilla port answers on the loopback address and is refused on the host's non-loopback address.
T04 is the import guard: `argilla` is imported only in `review/argilla_adapter.py` (02 §2, #105).
Both are plain Python and run as part of the step's tests; neither imports `standard.*`.
"""

from __future__ import annotations

import ast
import socket
import subprocess
from urllib.parse import urlsplit

import pytest
from p1_s13_world import Rest, adapter, new_type
from support.cli import REPO

ADAPTER = "src/standard/review/argilla_adapter.py"


def imports_argilla(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import) and any(
            a.name == "argilla" or a.name.startswith("argilla.") for a in node.names
        ):
            return True
        if (
            isinstance(node, ast.ImportFrom)
            and node.level == 0
            and node.module is not None
            and (node.module == "argilla" or node.module.startswith("argilla."))
        ):
            return True
    return False


def test_P1_S13_T04_argilla_is_imported_only_in_the_adapter() -> None:
    importers = sorted(
        p.relative_to(REPO).as_posix()
        for p in (REPO / "src").rglob("*.py")
        if imports_argilla(p.read_text(encoding="utf-8"))
    )
    assert importers == [ADAPTER], (
        f"modules that import argilla: {importers}; the adapter {ADAPTER} must import it and "
        "no other module may (#105): move the import into the adapter"
    )


@pytest.mark.review
def test_P1_S13_T03_argilla_port_is_loopback_only_on_the_running_stack(
    request: pytest.FixtureRequest,
) -> None:
    svc = request.getfixturevalue("argilla")
    Rest(svc).wait_ready()
    # The stack is "running" in the sense of this step: the adapter has created its dataset in it.
    ad = adapter(svc)
    name = ad.push_audit(
        new_type(),
        [{"value_id": 1, "batch": 1, "value": "v", "context": "c", "approved_entity": "e"}],
    )
    assert Rest(svc).must_dataset(name)["name"] == name

    port = urlsplit(svc.url).port or 6900
    r = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=10, check=False)
    addresses = [a for a in r.stdout.split() if not a.startswith("127.") and ":" not in a]
    assert addresses, f"`hostname -I` lists no non-loopback IPv4 address (rc {r.returncode})"
    with socket.create_connection(("127.0.0.1", port), timeout=5):
        pass  # reachable on loopback
    for ip in addresses:
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection((ip, port), timeout=5).close()
