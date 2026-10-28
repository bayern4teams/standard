"""P0-S11 contract tests T04 and T05: `norm.registered_domain(url)` with offline tldextract
(10-phase-0.md P0-S11; 02 §1.1).

The function reads the newest `releases/psl/` folder with a `MANIFEST.json` under STD_DATA_DIR
from `.env` (#211). The app reads `.env` from its working directory (02 §3.1), so each test writes
a `.env` (mode 600) and calls the function from that folder: the repository's `.env.example`
(02 §3.2, the app's own template) with STD_DATA_DIR set to the test's data folder. T04's data
folder is the one that holds the real release `releases/psl/<version>/public_suffix_list.dat`
(03 §9), whose newest folder with a `MANIFEST.json` the test picks by the same rule.

T04 is an M test (03 §6): the first call runs in the test process, where mutmut sees it. The second
call runs the same code in a container started with `--network none` (`network_mode="none"`): no
pinned image of 02 §1.2 has Python, so the pinned `src_pg` image (Debian trixie) runs the test's
own interpreter, its virtual environment and the repository, mounted read-only at their own paths.
Inside, the test first proves the network is absent (a TCP connection to publicsuffix.org fails),
then calls `registered_domain`; the same result there proves the lookup is offline.

T05 (not M) writes generated PSL releases (03 §9) and calls the function in a child process of the
test's interpreter, with the settings keys removed from its environment (`child_env`), so only the
`.env` names STD_DATA_DIR. A release without `co.uk` gives `co.uk`, which tldextract's bundled
snapshot never gives, so the release file is used. A second data folder holds an older release
without `co.uk`, the newest release with a `MANIFEST.json` with `co.uk`, and a newer folder without
a `MANIFEST.json` and without `co.uk` (version names and modification times in the same order):
only the #211 rule gives `example.co.uk` there.
"""

from __future__ import annotations

import os
import subprocess
import sys
import sysconfig
from datetime import date
from pathlib import Path

import pytest
from p0_s11_refdata import (
    ICANN_BEGIN,
    ICANN_END,
    PSL_FILE,
    psl_rules,
    psl_text,
    release,
    write_psl_release,
)
from support.cli import REPO, child_env
from support.containers import IMAGES, LABELS, MEM_LIMIT, _ryuk
from support.evidence import record_fact, save_json
from support.gen import SEED, rng

# 10-phase-0.md P0-S11 T04.
URL = "https://www.example.co.uk/x"
EXPECTED = "example.co.uk"
# 10-phase-0.md P0-S11 T05: the same URL with a PSL release without `co.uk`.
EXPECTED_WITHOUT_CO_UK = "co.uk"
# Rules that would change the answer for URL besides `co.uk` and `uk`.
OTHER_UK_RULES = {"*.co.uk", "*.uk", "!example.co.uk", "example.co.uk"}

CHILD_TIMEOUT_S = 300
# T05's child process: argv[1] the URL; it runs in the folder of the .env.
CHILD_PROGRAM = (
    "import sys\n"
    "from standard.norm import registered_domain\n"
    "print('RESULT=' + repr(registered_domain(sys.argv[1])))\n"
)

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
    """folder/.env (mode 600): the repository's `.env.example` with STD_DATA_DIR = data_dir."""
    template = (REPO / ".env.example").read_text(encoding="utf-8").splitlines()
    keys = [ln for ln in template if ln.startswith("STD_DATA_DIR=")]
    assert len(keys) == 1, f".env.example has {len(keys)} STD_DATA_DIR lines (02 §3.2)"
    lines = [
        f"STD_DATA_DIR={data_dir}" if ln.startswith("STD_DATA_DIR=") else ln for ln in template
    ]
    folder.mkdir(parents=True)
    env = folder / ".env"
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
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


def _child_lookup(env_dir: Path) -> tuple[int, str]:
    """(exit code, output) of CHILD_PROGRAM for URL, run in env_dir without settings keys in its
    environment."""
    r = subprocess.run(
        [sys.executable, "-c", CHILD_PROGRAM, URL],
        cwd=env_dir,
        env=child_env(),
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT_S,
        check=False,
    )
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def test_P0_S11_T05_generated_psl_release_is_the_one_used(tmp_path: Path) -> None:
    r = rng("P0-S11-T05")
    # Three version dates in order (the fetch names PSL versions by date, §4.10).
    start = date(2026, 1, 1).toordinal()
    older, newest, newer = (
        date.fromordinal(start + d).isoformat() for d in sorted(r.sample(range(300), 3))
    )

    # Case 1: the only release has `uk` but not `co.uk`.
    text, _ = psl_text(r, co_uk=False)
    icann, _private = psl_rules(text)
    assert "uk" in icann and "co.uk" not in icann and not OTHER_UK_RULES & icann, (
        "generated PSL: wrong uk rules"
    )
    data_1 = tmp_path / "data1"
    write_psl_release(data_1, newest, text)
    env_1 = _write_env(tmp_path / "app1", data_1).parent

    # Case 2: an older release without co.uk, the newest one with a MANIFEST.json with co.uk, a
    # newer folder without a MANIFEST.json and without co.uk (#211: the newest folder with a
    # MANIFEST.json). Written oldest first, so modification times follow the version order.
    data_2 = tmp_path / "data2"
    written = []
    for version, co_uk, manifest in (
        (older, False, True),
        (newest, True, True),
        (newer, False, False),
    ):
        text_v, _ = psl_text(r, co_uk=co_uk)
        icann_v, _ = psl_rules(text_v)
        assert ("co.uk" in icann_v) == co_uk and "uk" in icann_v, "generated PSL: wrong uk rules"
        written.append(write_psl_release(data_2, version, text_v, manifest=manifest))
    assert [p.name for p in written] == sorted(p.name for p in written)
    env_2 = _write_env(tmp_path / "app2", data_2).parent

    from standard import norm

    assert callable(getattr(norm, "registered_domain", None)), (
        "standard.norm has no registered_domain(url) (10-phase-0.md P0-S11 T04/T05, #211)"
    )
    code_1, out_1 = _child_lookup(env_1)
    code_2, out_2 = _child_lookup(env_2)
    save_json(
        "t05_generated_psl",
        {
            "seed": SEED,
            "versions": {"older": older, "newest": newest, "newer_without_manifest": newer},
            "exit_codes": [code_1, code_2],
        },
    )
    assert code_1 == 0, (
        f"registered_domain with the generated release exited {code_1}:\n{out_1[-3000:]}"
    )
    assert f"RESULT={EXPECTED_WITHOUT_CO_UK!r}" in out_1, (
        f"registered_domain({URL!r}) with a PSL release without co.uk did not return "
        f"{EXPECTED_WITHOUT_CO_UK!r}, so the release file is not the list used (#211):\n"
        f"{out_1[-2000:]}"
    )
    assert code_2 == 0, (
        f"registered_domain with three psl folders exited {code_2}:\n{out_2[-3000:]}"
    )
    assert f"RESULT={EXPECTED!r}" in out_2, (
        f"registered_domain({URL!r}) did not return {EXPECTED!r}: the PSL file of {newest} (the "
        f"newest folder with a MANIFEST.json, which has co.uk) is not the one used; {older} and "
        f"{newer} (no MANIFEST.json) have no co.uk (#211):\n{out_2[-2000:]}"
    )
