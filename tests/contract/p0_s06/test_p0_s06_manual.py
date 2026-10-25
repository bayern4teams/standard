"""P0-S06 contract test T04: `std refdata register-manual` (10-phase-0.md P0-S06, #53).

The test generates a folder of files named like the ESCO download (reference-data-setup §4.1:
`skills_<lang>.csv`, `occupations_<lang>.csv`, `ISCOGroups_<lang>.csv`) with random content from the
run seed (03 §1.3, §9: generated, never copied from real data), registers it with `--copy`, and
checks the release folder with its own code: the real `sha256sum -c`, its own SHA-256 and sizes
(L2). STD_DATA_DIR points at a temporary folder. `refdb` is requested in the test body (as in
P0-S04), only so the `.env` points at real services like a user's does.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from random import Random

import pytest
from p0_s06_refdata import (
    ESCO_PAGE_URL,
    check_manifest,
    check_sums,
    data_env,
    out,
    snapshot,
)
from support.cli import run_std
from support.containers import PgServer
from support.gen import rand_name

SOURCE, VERSION = "esco", "1.2.1"  # the plan's example command and 90-owner-actions §2
LANGS = ("en", "de", "fr", "es", "it", "pl", "bg", "el")  # ESCO language codes (§4.1: all)
STEMS = ("skills", "occupations", "ISCOGroups")


def _generate(folder: Path, r: Random) -> dict[str, bytes]:
    folder.mkdir()
    files: dict[str, bytes] = {}
    for lang in r.sample(LANGS, r.randint(1, 3)):
        for stem in STEMS:
            rows = ["conceptUri,preferredLabel"]
            rows += [
                f"urn:test:{r.getrandbits(64):x},{rand_name(r)}" for _ in range(r.randint(1, 40))
            ]
            data = ("\n".join(rows) + "\n").encode("utf-8")
            name = f"{stem}_{lang}.csv"
            (folder / name).write_bytes(data)
            files[name] = data
    return files


def _content(folder: Path) -> dict[str, tuple[str, int, int]]:
    """name -> (sha256, size, mtime_ns) for every file of the folder."""
    return {
        p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(folder.iterdir())
    }


def test_P0_S06_T04_register_manual_copies_with_sums_and_manual_manifest(
    request: pytest.FixtureRequest, tmp_path: Path, rng: Random
) -> None:
    started = datetime.now(UTC)
    refdb: PgServer = request.getfixturevalue("refdb")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = data_env(refdb, tmp_path / "env", data_dir)
    src = tmp_path / "esco-download"
    generated = _generate(src, rng)
    src_before, src_snap = _content(src), snapshot(src)

    args = ["refdata", "register-manual", "--source", SOURCE, "--version", VERSION]
    r = run_std([*args, "--path", str(src), "--copy"], env)
    assert r.returncode == 0, (
        f"`std {' '.join(args)} --copy` exited {r.returncode}:\n{out(r)[-2000:]}"
    )

    folder = data_dir / "releases" / SOURCE / VERSION
    assert folder.is_dir(), f"register-manual did not create {folder}"
    for name, data in generated.items():
        assert (folder / name).is_file(), f"{name} not in {folder}"
        assert (folder / name).read_bytes() == data, f"{name} differs from the owner's file"

    files = check_manifest(folder, source=SOURCE, version=VERSION, started=started)
    names = {f["name"] for f in files}
    assert names == set(generated), (
        f"MANIFEST files {sorted(names)} != the registered files {sorted(generated)}"
    )
    for f in files:
        assert f["url"].startswith("manual:"), f"MANIFEST url {f['url']!r} has no manual: prefix"
        # P0-S06: `url = "manual:<page URL>"`; the ESCO page URL of reference-data-setup §4.1.
        assert f["url"] == f"manual:{ESCO_PAGE_URL}", f"MANIFEST url {f['url']!r}"
    check_sums(folder, set(generated))

    assert _content(src) == src_before, "--copy changed the content of the source folder"
    assert snapshot(src) == src_snap, "--copy changed the file list of the source folder"
