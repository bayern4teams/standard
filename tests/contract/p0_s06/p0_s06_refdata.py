"""Shared helpers of the P0-S06 contract tests (10-phase-0.md P0-S06).

Expected values come from the plan text and from reference-data-setup.md §4 (URLs) and §3 (folder
layout), or are computed by the test from the files themselves (L2). Nothing here imports
`standard.*`: the tests drive `std refdata ...` in a subprocess (03 §1.1) and read the release
folder with their own code.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

from support.containers import PgServer, write_env

# reference-data-setup.md §4.10 and §4.9: the file URLs, exactly as written there.
PSL_URL = "https://publicsuffix.org/list/public_suffix_list.dat"
PSL_FILE = "public_suffix_list.dat"  # §4 `dl`: the file keeps the URL's basename
LINGUIST_URL = (
    "https://raw.githubusercontent.com/github-linguist/linguist/main/lib/linguist/languages.yml"
)
# reference-data-setup.md §4.1: the ESCO download page. Manual registration writes
# `url = "manual:<page URL>"` (10-phase-0.md P0-S06).
ESCO_PAGE_URL = "https://esco.ec.europa.eu/en/use-esco/download"

# 10-phase-0.md P0-S06 Fetch step 3: the MANIFEST.json format.
MANIFEST_KEYS = {"source", "version", "files", "retrieved_at", "license", "attribution"}
MANIFEST_FILE_KEYS = {"name", "url", "bytes", "sha256", "last_modified", "etag"}
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
SUMS_LINE = re.compile(r"^([0-9a-f]{64}) [ *](.+)$")  # `sha256sum` output format


def out(r: CompletedProcess[str]) -> str:
    return (r.stdout or "") + (r.stderr or "")


def data_env(refdb: PgServer, folder: Path, data_dir: Path) -> Path:
    """folder/.env (mode 600) pointing at refdb, with STD_DATA_DIR = data_dir (a temporary folder,
    never the owner's data)."""
    env = write_env(folder, refdb=refdb)
    lines = env.read_text(encoding="utf-8").splitlines()
    lines = [f"STD_DATA_DIR={data_dir}" if ln.startswith("STD_DATA_DIR=") else ln for ln in lines]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env.chmod(0o600)
    return env


def today_versions(started: datetime) -> set[str]:
    """Today's date in `date +%F` form (reference-data-setup.md §4), local or UTC, at the start or
    the end of the run (a run may cross midnight)."""
    now = datetime.now(UTC)
    return {
        d.isoformat()
        for d in (started.date(), now.date(), started.astimezone().date(), date.today())
    }


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(root: Path) -> dict[str, tuple[str, int, int]]:
    """Every entry under root: relative path -> (kind, size, mtime_ns)."""
    if not root.exists():
        return {}
    snap = {}
    for p in sorted(root.rglob("*")):
        st = p.stat()
        snap[p.relative_to(root).as_posix()] = (
            "dir" if p.is_dir() else "file",
            st.st_size if p.is_file() else 0,
            st.st_mtime_ns,
        )
    return snap


def version_folders(data_dir: Path, source: str) -> list[Path]:
    folder = data_dir / "releases" / source
    return sorted(p for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []


def check_sums(folder: Path, names: set[str]) -> None:
    """SHA256SUMS verifies with the real `sha256sum -c` and lists every file in `names`."""
    sums = folder / "SHA256SUMS"
    assert sums.is_file(), f"{sums} missing (P0-S06 Fetch step 3)"
    r = subprocess.run(
        ["sha256sum", "-c", "--strict", "SHA256SUMS"],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert r.returncode == 0, f"`sha256sum -c SHA256SUMS` exited {r.returncode}:\n{out(r)[-2000:]}"
    listed = set()
    for ln in sums.read_text(encoding="utf-8").splitlines():
        m = SUMS_LINE.match(ln)
        assert m, f"SHA256SUMS line is not in `sha256sum` format: {ln[:200]!r}"
        listed.add(m.group(2))
    assert names <= listed, f"SHA256SUMS does not list {sorted(names - listed)}"


def load_manifest(folder: Path) -> dict[str, Any]:
    path = folder / "MANIFEST.json"
    assert path.is_file(), f"{path} missing (P0-S06 Fetch step 3)"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(manifest, dict), "MANIFEST.json is not a JSON object"
    return manifest


def check_manifest(
    folder: Path, *, source: str, version: str, started: datetime
) -> list[dict[str, Any]]:
    """MANIFEST.json validates against the format of P0-S06 Fetch step 3:
    `{source, version, files:[{name,url,bytes,sha256,last_modified,etag}], retrieved_at, license,
    attribution}`. Every listed file exists in the folder, and its `bytes` and `sha256` are the
    test's own measurement of that file. Returns the `files` list."""
    m = load_manifest(folder)
    missing = MANIFEST_KEYS - m.keys()
    assert not missing, f"MANIFEST.json lacks {sorted(missing)}"
    assert m["source"] == source, f"MANIFEST source {m['source']!r} != {source!r}"
    assert m["version"] == version, f"MANIFEST version {m['version']!r} != {version!r}"
    for key in ("license", "attribution"):
        assert isinstance(m[key], str), f"MANIFEST {key} is not a string: {m[key]!r}"
    assert isinstance(m["retrieved_at"], str), "MANIFEST retrieved_at is not a string"
    retrieved = datetime.fromisoformat(m["retrieved_at"])
    assert retrieved.tzinfo is not None, (
        f"MANIFEST retrieved_at {m['retrieved_at']!r} has no time zone (02 §6.5: UTC)"
    )
    assert started.replace(microsecond=0) <= retrieved <= datetime.now(UTC), (
        f"MANIFEST retrieved_at {m['retrieved_at']!r} is outside this test run"
    )
    files = m["files"]
    assert isinstance(files, list) and files, "MANIFEST files is not a non-empty list"
    for f in files:
        assert isinstance(f, dict), f"MANIFEST files entry is not an object: {f!r}"
        lacks = MANIFEST_FILE_KEYS - f.keys()
        assert not lacks, f"MANIFEST files entry {f.get('name')!r} lacks {sorted(lacks)}"
        assert isinstance(f["name"], str) and f["name"], f"bad name {f['name']!r}"
        assert isinstance(f["url"], str) and f["url"], f"bad url {f['url']!r}"
        for key in ("last_modified", "etag"):
            assert f[key] is None or isinstance(f[key], str), f"{key} {f[key]!r}"
        path = folder / f["name"]
        assert path.is_file(), f"MANIFEST lists {f['name']!r}, which is not in {folder}"
        assert type(f["bytes"]) is int, f"bytes {f['bytes']!r} is not an integer"
        size = path.stat().st_size
        assert f["bytes"] == size, f"MANIFEST bytes {f['bytes']} != file size {size} ({f['name']})"
        assert isinstance(f["sha256"], str) and SHA256_HEX.match(f["sha256"]), f["sha256"]
        assert f["sha256"] == sha256_file(path), f"MANIFEST sha256 of {f['name']} is wrong"
    return files


def json_log_lines(text: str) -> list[dict[str, Any]]:
    """The JSON objects among `std`'s stderr lines (02 §6.6: JSON lines to stderr)."""
    rows = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows
