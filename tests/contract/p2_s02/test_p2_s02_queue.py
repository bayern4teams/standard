"""P2-S02 contract tests T07 and T08 (30-phase-2.md P2-S02): retries, then the queue (D28).

No mock: T07 uses a port nothing listens on (connection refused); T08 starts the real stdlib
server `tests/support/slow_server.py` that answers later than the read timeout. Both run
`std model send --role llm --binding ID` (the plan names no command; see p2_s02_world.py) with
`STD_GPU_MAX_RETRIES=2`, and expect: 2 `gpu.retry` events, one `gpu.queue` event, the values in
`work_queue` as `gpu_unavailable`, exit 0 and "N values queued". The run continues, so the exit
code is 0 although the endpoint never answered.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from p2_s02_world import CLOSED_PORT_URL, check_retried_then_queued, plant_values, set_env
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env

SLOW_SERVER = Path(__file__).parents[2] / "support" / "slow_server.py"
READ_TIMEOUT_S = 1
SLEEP_S = 6  # longer than the read timeout


def _send(env: Path, binding_id: int, url: str) -> tuple[int, str]:
    set_env(
        env,
        STD_LLM_URL=url,
        STD_LLM_MODEL="p2s02-test-model",
        STD_GPU_MAX_RETRIES="2",
        STD_GPU_CONNECT_TIMEOUT_S="1",
        STD_GPU_READ_TIMEOUT_S=str(READ_TIMEOUT_S),
    )
    done = run_std(["model", "send", "--role", "llm", "--binding", str(binding_id)], env)
    return done.returncode, done.stdout + done.stderr


def test_P2_S02_T07_closed_port_is_retried_then_queued(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    binding_id, *value_ids = plant_values(work_db)
    code, printed = _send(env, binding_id, CLOSED_PORT_URL)
    assert code == 0, f"`std model send` exited {code}:\n{printed[-2000:]}"
    check_retried_then_queued(work_db, value_ids, printed)


def test_P2_S02_T08_slow_endpoint_times_out_then_queues(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    binding_id, *value_ids = plant_values(work_db)
    log = tmp_path / "requests.log"
    server = subprocess.Popen(
        [sys.executable, str(SLOW_SERVER), str(SLEEP_S), str(log)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert server.stdout is not None
        port = int(server.stdout.readline())
        started = time.monotonic()
        code, printed = _send(env, binding_id, f"http://127.0.0.1:{port}")
        elapsed = time.monotonic() - started
    finally:
        server.kill()
        server.wait()
    assert code == 0, f"`std model send` exited {code}:\n{printed[-2000:]}"
    check_retried_then_queued(work_db, value_ids, printed)
    # The server was reached (this is a read timeout, not a refused connection) ...
    assert log.exists() and log.read_text(encoding="utf-8").strip(), (
        "the slow server got no request"
    )
    # ... and the client gave up at the read timeout each time, not after the server's sleep:
    # 3 attempts of at most READ_TIMEOUT_S plus the connect, never 3 full sleeps.
    assert elapsed < 3 * SLEEP_S, (
        f"the command waited {elapsed:.0f} s: the read timeout did not apply"
    )
