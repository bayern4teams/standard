"""P0-S06 contract tests T02, T03, T05, T06: `std refdata fetch` and `std refdata check`
(10-phase-0.md P0-S06).

The tests drive the CLI in a subprocess (03 §1.1) against the real servers of reference-data-setup
§4 (PSL and linguist; both answered from the cloud on 2026-10-25), with STD_DATA_DIR pointing at a
temporary folder, never at the owner's data. They read the release folder with their own code: the
real `sha256sum -c`, their own SHA-256 and file sizes (L2). The `refdb` fixture is requested in the
test body (as in P0-S04), only so the `.env` points at real services like a user's does.
"""

from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from random import Random

import pytest
from p0_s06_refdata import (
    LINGUIST_URL,
    PSL_FILE,
    PSL_URL,
    check_manifest,
    check_sums,
    data_env,
    json_log_lines,
    out,
    snapshot,
    today_versions,
    version_folders,
)
from support.cli import run_std
from support.containers import IMAGES, PgServer, _start

FETCH_PSL = ["refdata", "fetch", "--source", "psl"]
TMPFS_BYTES = 5 * 1024 * 1024  # T06: `docker run --tmpfs /data:size=5m`


def _ok(args: list[str], env: Path, what: str) -> str:
    r = run_std(args, env)
    assert r.returncode == 0, (
        f"{what}: `std {' '.join(args)}` exited {r.returncode}:\n{out(r)[-2000:]}"
    )
    return out(r)


def _one_version(data_dir: Path, source: str) -> Path:
    folders = version_folders(data_dir, source)
    assert len(folders) == 1, f"expected one release folder under releases/{source}/, got {folders}"
    return folders[0]


# --------------------------------------------------------------------------- T02


def test_P0_S06_T02_fetch_psl_writes_sums_and_manifest(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    started = datetime.now(UTC)
    refdb: PgServer = request.getfixturevalue("refdb")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = data_env(refdb, tmp_path / "env", data_dir)

    _ok(FETCH_PSL, env, "fetch psl")

    folder = _one_version(data_dir, "psl")
    # GeoNames, CPE, linguist, PSL: the version is today's date (P0-S06 Fetch step 1, §4).
    assert folder.name in today_versions(started), (
        f"psl version {folder.name!r} is not today's date {sorted(today_versions(started))}"
    )
    assert (folder / PSL_FILE).is_file(), f"{PSL_FILE} not downloaded into {folder}"
    files = check_manifest(folder, source="psl", version=folder.name, started=started)
    names = {f["name"] for f in files}
    assert PSL_FILE in names, f"MANIFEST files {sorted(names)} do not list {PSL_FILE}"
    psl = next(f for f in files if f["name"] == PSL_FILE)
    assert psl["url"] == PSL_URL, f"MANIFEST url {psl['url']!r} != {PSL_URL!r} (§4.10)"
    check_sums(folder, names)


# --------------------------------------------------------------------------- T03


def test_P0_S06_T03_refetch_is_noop_and_corruption_is_refused(
    request: pytest.FixtureRequest, tmp_path: Path, rng: Random
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = data_env(refdb, tmp_path / "env", data_dir)
    _ok(FETCH_PSL, env, "first fetch psl")
    folder = _one_version(data_dir, "psl")
    before = snapshot(data_dir)

    text = _ok(FETCH_PSL, env, "second fetch psl, same version")
    assert "already present" in text, f"second fetch did not say 'already present':\n{text[-2000:]}"
    assert snapshot(data_dir) == before, "the second fetch of the same version changed the folder"

    target = folder / PSL_FILE
    data = bytearray(target.read_bytes())
    pos = rng.randrange(len(data))
    data[pos] ^= 0x01  # one byte differs; the length is unchanged
    target.write_bytes(bytes(data))
    sums_before = (folder / "SHA256SUMS").read_bytes()
    manifest_before = (folder / "MANIFEST.json").read_bytes()

    r = run_std(FETCH_PSL, env)
    assert r.returncode != 0, (
        f"fetch over a corrupted file (byte {pos}) exited 0:\n{out(r)[-2000:]}"
    )
    assert "different content" in out(r), f"no 'different content' message:\n{out(r)[-2000:]}"
    # Fetch step 4: refuse to overwrite an existing version folder whose checksums differ.
    assert target.read_bytes() == bytes(data), "the refused fetch overwrote the existing file"
    assert (folder / "SHA256SUMS").read_bytes() == sums_before, "SHA256SUMS was rewritten"
    assert (folder / "MANIFEST.json").read_bytes() == manifest_before, "MANIFEST.json was rewritten"


# --------------------------------------------------------------------------- T05


def test_P0_S06_T05_check_sends_only_head_or_conditional_requests(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = data_env(refdb, tmp_path / "env", data_dir)
    _ok(["refdata", "fetch", "--source", "linguist"], env, "fetch linguist")
    releases = data_dir / "releases"
    before = snapshot(releases)
    assert before, "fetch linguist wrote no release folder"

    r = run_std(["refdata", "check", "--source", "linguist"], env)
    assert r.returncode == 0, (
        f"`std refdata check --source linguist` exited {r.returncode}:\n{out(r)[-2000:]}"
    )

    # 02 §6.6: JSON lines to stderr; P0-S06 T05: they record the method and URL of every request.
    requests = [row for row in json_log_lines(r.stderr or "") if "method" in row and "url" in row]
    to_file = [row for row in requests if row["url"] == LINGUIST_URL]
    assert to_file, (
        f"no logged request to the file URL {LINGUIST_URL} (§4.9); logged requests: "
        f"{[(row['method'], row['url']) for row in requests][:20]}"
    )
    with_body = [
        row
        for row in to_file
        if str(row["method"]).upper() != "HEAD"
        and not (str(row["method"]).upper() == "GET" and row.get("status") == 304)
    ]
    assert not with_body, (
        "the check sent requests to the file URL that are neither HEAD nor a conditional GET "
        f"answered 304 (a body was returned): {with_body}"
    )
    assert snapshot(releases) == before, "`std refdata check` changed the release folder"


# --------------------------------------------------------------------------- T06


def _content_length(url: str) -> int:
    """The file's Content-Length, from the test's own HEAD request (the expected size of step 5)."""
    import httpx

    # identity: the size of the file as stored, as `curl -fL` (§4) gets it without --compressed
    resp = httpx.head(
        url, headers={"Accept-Encoding": "identity"}, timeout=60, follow_redirects=True
    )
    assert resp.status_code == 200, f"HEAD {url}: HTTP {resp.status_code}"
    value = resp.headers.get("Content-Length")
    assert value and value.isdigit() and int(value) > 0, f"HEAD {url}: Content-Length {value!r}"
    return int(value)


def test_P0_S06_T06_disk_check_refuses_below_twice_the_size(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    expected = _content_length(PSL_URL)

    # `docker run --tmpfs /data:size=5m`, through the locked start helper (pinned digest, label
    # std.test=1, loopback port, Ryuk cleanup). The container runs as this test's uid, so the test
    # (root or not) reaches the tmpfs through /proc/<pid>/root.
    image, digest = IMAGES["src_pg"]
    c = _start(
        "tmpfs",
        f"{image}@{digest}",
        port=5432,
        env={},
        digest=digest,
        extra={
            "entrypoint": ["sleep", "infinity"],
            "user": f"{os.getuid()}:{os.getgid()}",
            "cap_drop": ["ALL"],
            "mounts": [  # the Docker API form of `--tmpfs /data:size=5m`
                {
                    "Target": "/data",
                    "Type": "tmpfs",
                    "TmpfsOptions": {"SizeBytes": TMPFS_BYTES, "Mode": 0o1777},
                }
            ],
        },
    )
    try:
        wrapped = c.get_wrapped_container()
        wrapped.reload()
        data_dir = Path(f"/proc/{wrapped.attrs['State']['Pid']}/root/data")
        assert shutil.disk_usage(data_dir).total == TMPFS_BYTES, "the tmpfs is not 5 MiB"
        env = data_env(refdb, tmp_path / "env", data_dir)

        # Leave 1.5x the expected size free: the file itself would fit, 2x does not (step 5).
        filler = data_dir / "filler"
        free = shutil.disk_usage(data_dir).free
        filler.write_bytes(b"\0" * (free - int(1.5 * expected)))
        free = shutil.disk_usage(data_dir).free
        assert expected <= free < 2 * expected, (
            f"setup: free {free} B is not in [{expected}, {2 * expected}) B"
        )

        r = run_std(FETCH_PSL, env)
        assert r.returncode != 0, (
            f"fetch psl with {free} B free (< 2 x {expected} B) exited 0:\n{out(r)[-2000:]}"
        )
        written = [p for p in (data_dir / "releases").rglob("*") if p.is_file()]
        assert not written, f"the refused fetch wrote {written} (the check runs before downloading)"

        # Control: with the filler gone (free >= 2x), the same fetch succeeds.
        filler.unlink()
        free = shutil.disk_usage(data_dir).free
        assert free >= 2 * expected, f"setup: free {free} B is below 2 x {expected} B"
        _ok(FETCH_PSL, env, f"fetch psl with {free} B free (>= 2 x {expected} B)")
        assert (_one_version(data_dir, "psl") / PSL_FILE).is_file(), "control fetch wrote no file"
    finally:
        c.stop()
