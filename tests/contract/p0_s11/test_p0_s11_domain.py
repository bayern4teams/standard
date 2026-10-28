"""P0-S11 contract test T04: `norm.registered_domain(url)` with offline tldextract (10-phase-0.md
P0-S11; 02 §1.1).

The PSL file is the real release `releases/psl/<version>/public_suffix_list.dat` (03 §9). The app
reads its settings from `.env` in its working directory (02 §3.1), so the test writes a `.env`
(mode 600) whose STD_DATA_DIR is the data folder that holds that release, and calls the function
from that folder.

T04 is an M test (03 §6): the first call runs in the test process, where mutmut sees it. The second
call runs the same code in a container started with `--network none` (`network_mode="none"`): no
pinned image of 02 §1.2 has Python, so the pinned `src_pg` image (Debian trixie) runs the test's
own interpreter, its virtual environment and the repository, mounted read-only at their own paths.
Inside, the test first proves the network is absent (a TCP connection to publicsuffix.org fails),
then calls `registered_domain`; the same result there proves the lookup is offline.
"""

from __future__ import annotations

import os
import sys
import sysconfig
from pathlib import Path

import pytest
from p0_s11_refdata import PSL_FILE, release
from support.cli import REPO
from support.containers import IMAGES, LABELS, MEM_LIMIT, _ryuk
from support.evidence import record_fact, save_json

# 10-phase-0.md P0-S11 T04.
URL = "https://www.example.co.uk/x"
EXPECTED = "example.co.uk"
# 10-phase-0.md P0-S11, PSL: the marker the PSL load validates.
ICANN_BEGIN = "// ===BEGIN ICANN DOMAINS==="
ICANN_END = "// ===END ICANN DOMAINS==="

CONTAINER_TIMEOUT_S = 600
CONTAINER_HOME = "/home/std"

# Runs inside the network-less container: argv[1] is the venv's site-packages (its .pth files put
# the repository's `src` on the path), argv[2] the URL.
OFFLINE_PROGRAM = (
    "import site, socket, sys\n"
    "site.addsitedir(sys.argv[1])\n"
    "try:\n"
    "    socket.create_connection(('publicsuffix.org', 443), timeout=5).close()\n"
    "    print('NETWORK=up')\n"
    "except OSError as exc:\n"
    "    print(f'NETWORK=none ({type(exc).__name__})')\n"
    "from standard.norm import registered_domain\n"
    "print('RESULT=' + repr(registered_domain(sys.argv[2])))\n"
)


def _icann_rules(path: Path) -> set[str]:
    """The rules of the ICANN section of the PSL file (one rule per line; `//` comments)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    assert ICANN_BEGIN in lines and ICANN_END in lines, (
        f"{path.name} lacks {ICANN_BEGIN!r} or {ICANN_END!r}"
    )
    section = lines[lines.index(ICANN_BEGIN) + 1 : lines.index(ICANN_END)]
    return {ln.strip() for ln in section if ln.strip() and not ln.startswith("//")}


def _write_env(folder: Path, data_dir: Path) -> Path:
    folder.mkdir(parents=True)
    env = folder / ".env"
    env.write_text(f"STD_DATA_DIR={data_dir}\n", encoding="utf-8")
    env.chmod(0o600)
    return env


def _mounts(paths: list[Path]) -> list[str]:
    """The resolved paths, without those inside another one (one read-only bind mount each)."""
    resolved = sorted({p.resolve() for p in paths})
    return [str(p) for p in resolved if not any(q != p and p.is_relative_to(q) for q in resolved)]


def _run_offline(env_dir: Path, data_dir: Path) -> tuple[int, str, str]:
    """(exit code, logs, network mode) of OFFLINE_PROGRAM in a pinned container with
    `--network none`, label std.test=1 and a memory limit (03 §3), removed afterwards."""
    from testcontainers.core.container import DockerContainer

    interpreter = Path(os.path.realpath(sys.executable))
    base = Path(sys.base_prefix).resolve()
    assert interpreter.is_relative_to(base), f"interpreter {interpreter} is outside {base}"
    purelib = Path(sysconfig.get_paths()["purelib"])
    image, digest = IMAGES["src_pg"]
    ref = f"{image}@{digest}"

    _ryuk()  # removes the container after a crash, as for every fixture container (03 §3)
    c = DockerContainer(ref)
    for path in _mounts([base, Path(sys.prefix), REPO, data_dir, env_dir]):
        c.with_volume_mapping(path, path, "ro")
    c.with_tmpfs_mount(CONTAINER_HOME, "size=16m")  # the only writable folder (a library's cache)
    c.with_env("HOME", CONTAINER_HOME)
    c.with_command(["-c", OFFLINE_PROGRAM, str(purelib), URL])
    c.with_kwargs(
        labels=dict(LABELS),
        mem_limit=MEM_LIMIT["src_pg"],
        network_mode="none",
        entrypoint=[str(interpreter)],
        user=f"{os.getuid()}:{os.getgid()}",
        working_dir=str(env_dir),
        cap_drop=["ALL"],
    )
    try:
        c.start()  # inside the try: a container created but not started is removed too
        wrapped = c.get_wrapped_container()
        status = wrapped.wait(timeout=CONTAINER_TIMEOUT_S)
        logs = wrapped.logs(stdout=True, stderr=True).decode("utf-8", "replace")
        wrapped.reload()
        mode = wrapped.attrs["HostConfig"]["NetworkMode"]
        running = c.get_docker_client().client.images.get(wrapped.attrs["Image"])
        repo_digests = running.attrs.get("RepoDigests") or []
        assert any(d.endswith("@" + digest) for d in repo_digests), (
            f"offline container: image digests {repo_digests} do not include the pinned {digest} "
            "(02 §1.2)"
        )
        record_fact("image", "p0_s11_offline", ref)
    finally:
        c.stop()
    return int(status.get("StatusCode", -1)), logs, mode


@pytest.mark.refdata
def test_P0_S11_T04_registered_domain_offline(tmp_path: Path) -> None:
    folder, version = release("psl")
    psl = folder / PSL_FILE
    assert psl.is_file(), f"{PSL_FILE} is not in {folder} (reference-data-setup §4.10)"
    # The expected value follows from the file: co.uk is an ICANN public suffix, so the
    # registered domain of www.example.co.uk is example.co.uk.
    rules = _icann_rules(psl)
    assert "co.uk" in rules and "uk" in rules, f"{PSL_FILE}: co.uk or uk is not an ICANN rule"
    assert not {"*.co.uk", "*.uk", "!example.co.uk"} & rules, (
        f"{PSL_FILE}: a wildcard or exception rule changes the answer for {URL}"
    )
    data_dir = folder.parents[2]
    env_dir = _write_env(tmp_path / "app", data_dir).parent

    # In the test process (03 §6: the M test mutmut sees), from the folder of the .env.
    from standard import norm

    registered_domain = getattr(norm, "registered_domain", None)
    assert callable(registered_domain), (
        "standard.norm has no registered_domain(url) (10-phase-0.md P0-S11 T04; tldextract built "
        "with suffix_list_urls=() and the PSL file of releases/psl/<version>/, 02 §1.1)"
    )
    cwd = Path.cwd()
    os.chdir(env_dir)
    try:
        got = registered_domain(URL)
    finally:
        os.chdir(cwd)
    assert got == EXPECTED, f"registered_domain({URL!r}) = {got!r}, not {EXPECTED!r}"

    # The same call in a container without a network.
    code, logs, mode = _run_offline(env_dir, data_dir)
    save_json(
        "t04_offline_run",
        {"psl_version": version, "exit_code": code, "network_mode": mode},
    )
    assert mode == "none", f"the container's network mode is {mode!r}, not 'none'"
    assert "NETWORK=none" in logs, f"the container reached the network:\n{logs[-2000:]}"
    assert code == 0, (
        f"registered_domain in the network-less container exited {code}:\n{logs[-3000:]}"
    )
    assert f"RESULT={EXPECTED!r}" in logs, (
        f"registered_domain({URL!r}) without a network did not return {EXPECTED!r}:\n{logs[-2000:]}"
    )
