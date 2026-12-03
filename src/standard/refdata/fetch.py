"""Fetch, check and register reference-data releases (10-phase-0.md P0-S06).

Layout and formats follow reference-data-setup.md §3: `releases/<source>/<version>/` holds the
files, `SHA256SUMS` (`sha256sum` format) and `MANIFEST.json`. Every HTTP request logs one JSON line
to stderr with its method, URL and status (02 §6.6), so a test can tell a `HEAD` from a download.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sys
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx
from tenacity import (
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from standard.refdata.sources import SOURCES, Source

RETRIES = 5  # P0-S06 Fetch step 2
FREE_FACTOR = 2  # P0-S06 Fetch step 5: free space must be at least 2x the expected size
CHUNK = 1 << 20
DIFFERENT = "release exists with different content; fetch as a new version or ask owner"
_SUMS_LINE = re.compile(r"^([0-9a-f]{64}) [ *](.+)$")  # `sha256sum` output format
# One folder name: not empty, not `.` or `..`, no path separator, no control character. Spaces and
# colons stay.
_SAFE_VERSION = re.compile(r"(?!\.{1,2}$)[^/\\\x00-\x1f\x7f]+")
RELEASE_FILES = ("SHA256SUMS", "MANIFEST.json")  # written by write_release, never data files
# The Wikidata gate (10-phase-0.md P0-S12, #214): handoff 02 records the QLever terms as the line
# `QLever terms: verified <date>, <URL>` in §4.11. The prose that quotes the template has `<date>`.
SETUP_DOC = Path(__file__).resolve().parents[3] / "docs" / "reference-data-setup.md"
QLEVER_SECTION = re.compile(r"^### 4\.11 .*?(?=^##)", re.MULTILINE | re.DOTALL)
QLEVER_RECORD = re.compile(r"QLever terms: verified (?!<date>)\S")
MANIFEST_KEYS = ("source", "version", "files", "retrieved_at", "license", "attribution")

log = logging.getLogger("standard.refdata.fetch")


class _JsonLines(logging.Handler):
    """Print each record's message (already JSON) to the stderr of the moment, so the in-process
    CLI of the tests, which swaps sys.stderr, sees the lines too."""

    def emit(self, record: logging.LogRecord) -> None:
        print(record.getMessage(), file=sys.stderr, flush=True)


log.addHandler(_JsonLines())
log.setLevel(logging.INFO)
log.propagate = False


class RefdataError(Exception):
    """A fetch, check or registration that cannot continue; the message names the fix (J11)."""


class _Retry(Exception):
    """A server answer worth another attempt (5xx, 429, an unusable Range)."""


@dataclass(frozen=True)
class Probe:
    """One row of `std refdata check`: `changed` is None when the remote gives no version."""

    source: str
    current_local: str
    latest_remote: str
    changed: bool | None


def get_source(code: str) -> Source:
    try:
        return SOURCES[code]
    except KeyError:
        raise RefdataError(
            f"unknown source {code!r}. Fix: use one of {', '.join(sorted(SOURCES))}"
        ) from None


def _log_response(response: httpx.Response) -> None:
    log.info(
        json.dumps(
            {
                "event": "http",
                "method": response.request.method,
                "url": str(response.request.url),
                "status": response.status_code,
            }
        )
    )


def new_client() -> httpx.Client:
    # identity: the size of the file as stored, as `curl -fL` (§4) gets it without --compressed
    return httpx.Client(
        follow_redirects=True,
        headers={"Accept-Encoding": "identity", "User-Agent": "standard-refdata/0.1"},
        timeout=httpx.Timeout(60.0),
        event_hooks={"response": [_log_response]},
    )


def open_client(client: httpx.Client | None) -> AbstractContextManager[httpx.Client]:
    """A client the caller gave stays the caller's: httpx refuses to open it a second time."""
    return nullcontext(client) if client else new_client()


def today() -> str:
    """Today's date, the version scheme of GeoNames, CPE, linguist and PSL (§4). UTC (02 §6.5)."""
    return datetime.now(UTC).date().isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def read_sums(path: Path) -> dict[str, str]:
    """name -> sha256 from a SHA256SUMS file."""
    sums = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _SUMS_LINE.match(line)
        if not match:
            raise RefdataError(
                f"{path} is not in sha256sum format. Fix: ask the owner; do not edit a release"
            )
        sums[match[2]] = match[1]
    return sums


def mismatches(folder: Path) -> list[str]:
    """The files of the release's SHA256SUMS that are missing or have another checksum."""
    sums = read_sums(folder / "SHA256SUMS")
    return sorted(
        name
        for name, digest in sums.items()
        if not (folder / name).is_file() or sha256_file(folder / name) != digest
    )


def file_name(source: Source, url: str) -> str:
    """The local name of a file: the URL's last part, decoded as `basename` would show it (§4 `dl`),
    or the registry's `local_names` entry."""
    name = source.local_names.get(url) or unquote(urlparse(url).path.rsplit("/", 1)[-1])
    if not name or name in (".", "..") or "/" in name:
        raise RefdataError(
            f"cannot name a file from {url}. Fix: add it to local_names in refdata/sources.py"
        )
    return name


def release_dir(data_dir: Path, source: Source, version: str) -> Path:
    if not _SAFE_VERSION.fullmatch(version):
        raise RefdataError(
            f"version {version!r} cannot be a folder name. Fix: use one name without '/', '\\' "
            "or control characters, and not '.' or '..' (for example 2026-10-25)"
        )
    return data_dir / "releases" / source.code / version


def gleif_latest(client: httpx.Client, api: str) -> tuple[str, list[str]]:
    """GLEIF: the version is the date part of the API's `publish_date` (`2026-11-08 00:00:00`
    gives `2026-11-08`, GLEIF-VERSION); the files are the `lei2` and `rr` full CSV files (§4.6)."""
    response = client.get(api)
    response.raise_for_status()
    try:
        data = response.json()["data"]
        urls = [data[key]["full_file"]["csv"]["url"] for key in ("lei2", "rr")]
        return str(data["publish_date"]).split()[0], urls
    except (KeyError, TypeError, ValueError) as exc:
        raise RefdataError(
            f"the GLEIF API answer has changed shape ({type(exc).__name__}: {exc}). "
            "Fix: compare it with reference-data-setup.md §4.6 and update refdata/fetch.py"
        ) from exc


def resolve(
    source: Source, client: httpx.Client, override: str | None = None
) -> tuple[str, list[str]]:
    """The version of the release and the URLs of its files (P0-S06 Fetch step 1); the first URL is
    the test seam's, when set (`url_override`), for the download and the probe alike."""
    source = with_seam(source)
    if source.manual:
        raise RefdataError(
            f"{source.code} is a manual download. Fix: get the files from {source.manual}, then "
            "run "
            f"`std refdata register-manual --source {source.code} --version V --path P`"
        )
    if not source.files:
        raise RefdataError(
            f"{source.code} has no files to download here (reference-data-setup.md §4.11: the "
            "Wikidata extract comes from its queries, P0-S12)"
        )
    if source.version_probe == "gleif_api":
        if override:
            raise RefdataError("gleif takes its version from the API. Fix: omit --version")
        return gleif_latest(client, source.files[0])
    if source.version is None:
        return override or today(), list(source.files)
    if override not in (None, source.version):
        raise RefdataError(
            f"{source.code} has the fixed version {source.version}, not {override}. Fix: omit "
            "--version, or change the version and URLs in refdata/sources.py (owner decision)"
        )
    return source.version, list(source.files)


def head_size(client: httpx.Client, url: str) -> int | None:
    """Content-Length from a HEAD request, None when the server does not say."""
    response = client.head(url)
    value = response.headers.get("Content-Length", "")
    size = int(value) if response.is_success and value.isascii() and value.isdigit() else 0
    # 0 counts as unknown: the Eurostat SDMX API answers HEAD with Content-Length: 0 for a file
    # that has a body (checked 2026-10-25).
    return size or None


def require_free(data_dir: Path, expected: int) -> None:
    """P0-S06 Fetch step 5 (G2): refuse unless free space is at least 2x the expected size."""
    data_dir.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(data_dir).free
    if free < FREE_FACTOR * expected:
        raise RefdataError(
            f"not enough free disk in {data_dir}: {free} bytes free, {FREE_FACTOR} x {expected} "
            "bytes needed. Fix: free space or point STD_DATA_DIR at a bigger disk"
        )


def _attempt(client: httpx.Client, url: str, part: Path, validator: list[str]) -> dict[str, Any]:
    """One download attempt. A partial file is resumed with Range, guarded by `If-Range` with the
    ETag or Last-Modified of the first answer, so a file that changed meanwhile comes back whole,
    never as a mismatched tail. `validator` is empty until an answer has given one."""
    start = part.stat().st_size if part.exists() and validator else 0
    headers = {"Range": f"bytes={start}-", "If-Range": validator[0]} if start else {}
    with client.stream("GET", url, headers=headers) as response:
        if response.status_code == 416:  # the partial file is longer than the file now
            part.unlink(missing_ok=True)
            raise _Retry("HTTP 416")
        if response.status_code == 429 or response.status_code >= 500:
            raise _Retry(f"HTTP {response.status_code}")
        response.raise_for_status()
        etag = response.headers.get("ETag")
        modified = response.headers.get("Last-Modified")
        if strong := (etag if etag and not etag.startswith("W/") else modified):
            validator[:] = [strong]
        with part.open("ab" if response.status_code == 206 else "wb") as fh:
            for chunk in response.iter_bytes(CHUNK):
                fh.write(chunk)
        return {"last_modified": modified, "etag": etag}


def retry_policy() -> Retrying:
    """5 retries after the first attempt, with exponential back-off and jitter (Fetch step 2)."""
    return Retrying(
        stop=stop_after_attempt(RETRIES + 1),
        wait=wait_exponential_jitter(initial=1, max=30),
        retry=retry_if_exception_type((_Retry, httpx.TransportError)),
        reraise=True,
    )


def download(client: httpx.Client, url: str, dest: Path) -> dict[str, Any]:
    """Download `url` to `dest` through `dest.part`, with 5 retries (P0-S06 Fetch step 2)."""
    part = dest.with_name(dest.name + ".part")
    # ponytail: a partial file from an earlier run is discarded, because no validator is stored for
    # it; only the retries inside one run resume. Upgrade path: keep the validator in a sidecar.
    part.unlink(missing_ok=True)
    validator: list[str] = []
    try:
        meta = retry_policy()(_attempt, client, url, part, validator)
    except httpx.HTTPStatusError as exc:
        raise RefdataError(
            f"{url} answered HTTP {exc.response.status_code}. Fix: check the URL in "
            "refdata/sources.py (reference-data-setup.md §9 lists unverified ones) or retry later"
        ) from exc
    except (_Retry, httpx.TransportError) as exc:
        raise RefdataError(
            f"{url} failed after {RETRIES} retries ({exc}). Fix: check the network and run the "
            "same command again; it downloads the file again from the start"
        ) from exc
    part.replace(dest)
    return {
        "name": dest.name,
        "url": url,
        "bytes": dest.stat().st_size,
        "sha256": sha256_file(dest),
        **meta,
    }


def write_release(
    folder: Path, source: Source, version: str, entries: list[dict[str, Any]]
) -> None:
    """MANIFEST.json, then SHA256SUMS: a folder with SHA256SUMS is a complete release."""
    entries = sorted(entries, key=lambda e: e["name"])
    manifest = {
        "source": source.code,
        "version": version,
        "files": entries,
        "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "license": source.license,
        "attribution": source.attribution,
    }
    (folder / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    sums = "".join(f"{e['sha256']}  {e['name']}\n" for e in entries)
    (folder / "SHA256SUMS").write_text(sums, encoding="utf-8")


def manifest_readable(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing, unreadable, not UTF-8, not JSON
        return False
    return isinstance(data, dict) and all(key in data for key in MANIFEST_KEYS)


def check_existing(folder: Path, label: str) -> str | None:
    """None when the folder holds no finished release (no SHA256SUMS); the 'already present'
    message when it verifies completely; an error otherwise: a non-empty SHA256SUMS, every listed
    file matching and a readable MANIFEST.json are all needed (P0-S06 Fetch step 4)."""
    sums = folder / "SHA256SUMS"
    if not sums.is_file():
        return None
    if not read_sums(sums):
        raise RefdataError(f"{DIFFERENT}. {sums} is empty (an interrupted write leaves it so)")
    if bad := mismatches(folder):
        raise RefdataError(f"{DIFFERENT}. Files that differ from SHA256SUMS: {', '.join(bad)}")
    if not manifest_readable(folder / "MANIFEST.json"):
        raise RefdataError(f"{DIFFERENT}. {folder / 'MANIFEST.json'} is missing or unreadable")
    return f"{label}: already present in {folder}"


def check_qlever_gate(setup_doc: Path = SETUP_DOC) -> None:
    """The Wikidata extract runs only after the QLever terms are recorded as verified."""
    try:
        section = QLEVER_SECTION.search(setup_doc.read_text(encoding="utf-8"))
    except OSError:  # no docs next to the code: the record cannot be found
        section = None
    if section is None or not QLEVER_RECORD.search(section.group(0)):
        raise RefdataError(
            "wikidata: QLever terms unverified. Fix: the owner runs handoff 02, which adds the "
            f"line `QLever terms: verified <date>, <URL>` to section 4.11 of {setup_doc.name}"
        )


def fetch(
    source_code: str, data_dir: Path, version: str | None = None, client: httpx.Client | None = None
) -> str:
    """`std refdata fetch --source S [--version V]`; returns the summary line."""
    return fetch_release(source_code, data_dir, version, client)[1]


def fetch_release(
    source_code: str, data_dir: Path, version: str | None = None, client: httpx.Client | None = None
) -> tuple[str, str]:
    """`fetch`, and the version `resolve` chose with it, so a caller that loads the release next
    (the daily job) never passes a version back in: GLEIF refuses one."""
    source = get_source(source_code)
    if source.code == "wikidata":
        check_qlever_gate()
    with open_client(client) as http:
        try:
            version, urls = resolve(source, http, version)
            folder = release_dir(data_dir, source, version)
            label = f"{source.code} {version}"
            if present := check_existing(folder, label):
                return version, present
            sizes = [head_size(http, url) for url in urls]
            if None in sizes:  # ponytail: a file of unknown size adds nothing to the disk check
                log.warning(json.dumps({"event": "size_unknown", "source": source.code}))
            require_free(data_dir, sum(s or 0 for s in sizes))
            folder.mkdir(parents=True, exist_ok=True)
            entries = [download(http, url, folder / file_name(source, url)) for url in urls]
        except httpx.HTTPError as exc:
            raise RefdataError(
                f"{source.code}: {type(exc).__name__}: {exc}. Fix: check the network and the URL "
                "in refdata/sources.py, then run the same command again"
            ) from exc
    write_release(folder, source, version, entries)
    return (
        version,
        f"{label}: fetched {len(entries)} file(s), {sum(e['bytes'] for e in entries)} bytes",
    )


def register_manual(
    source_code: str, version: str, path: Path, data_dir: Path, *, move: bool = False
) -> str:
    """`std refdata register-manual`: put the files the owner downloaded by hand into the release
    folder (copy by default, move on request) and write SHA256SUMS and MANIFEST.json with
    `url = "manual:<manual_url or page URL>"`."""
    source = get_source(source_code)
    if not source.manual:
        raise RefdataError(
            f"{source.code} is not a manual source. Fix: use `std refdata fetch --source "
            f"{source.code}`"
        )
    if not path.is_dir():
        raise RefdataError(f"{path} is not a folder. Fix: pass the folder with the unzipped files")
    files = sorted(p for p in path.iterdir())
    if not files or not all(p.is_file() for p in files):
        raise RefdataError(
            f"{path} must hold only files, at least one. Fix: unzip the download there and move "
            "any sub-folder's files up"
        )
    if reserved := [p.name for p in files if p.name in RELEASE_FILES]:
        raise RefdataError(
            f"{path} holds {' and '.join(reserved)}, which the release writes itself. Fix: rename "
            "or remove them, and register the data files only"
        )
    folder = release_dir(data_dir, source, version)
    label = f"{source.code} {version}"
    entries: list[dict[str, Any]] = [
        {
            "name": p.name,
            "url": f"manual:{source.manual_url or source.manual}",
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
            "last_modified": None,
            "etag": None,
        }
        for p in files
    ]
    if (folder / "SHA256SUMS").is_file():
        if read_sums(folder / "SHA256SUMS") != {e["name"]: e["sha256"] for e in entries}:
            raise RefdataError(DIFFERENT)
        if present := check_existing(folder, label):
            return present
    require_free(data_dir, sum(e["bytes"] for e in entries))
    folder.mkdir(parents=True, exist_ok=True)
    for p in files:
        (shutil.move if move else shutil.copy2)(p, folder / p.name)
    write_release(folder, source, version, entries)
    return f"{label}: registered {len(entries)} file(s) ({'moved' if move else 'copied'})"


def latest_local(data_dir: Path, source: Source) -> tuple[str, dict[str, Any]] | None:
    """The version of the most recently retrieved local release, and its manifest."""
    found = []
    for manifest_path in (data_dir / "releases" / source.code).glob("*/MANIFEST.json"):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        found.append((manifest["retrieved_at"], manifest_path.parent.name, manifest))
    if not found:
        return None
    _, version, manifest = max(found, key=lambda f: f[:2])
    return version, manifest


def listing_date(html: str, name: str) -> str | None:
    """The date of file `name` in an Apache directory listing (GeoNames, §6)."""
    match = re.search(rf'href="{re.escape(name)}">[^<]*</a>\s+(\d{{4}}-\d{{2}}-\d{{2}})', html)
    return match[1] if match else None


def tag_has_version(tag: str, version: str) -> bool:
    """Whether a release tag such as `v2.14-2026-10-06` names `version` (`2.14`), not `2.140`."""
    return re.search(rf"(?<![\d.]){re.escape(version)}(?![\d])", tag) is not None


def _header_probe(
    client: httpx.Client, source: Source, local: tuple[str, dict[str, Any]] | None
) -> tuple[str, bool | None]:
    """`last_modified` or `etag`: compare the header of a HEAD request with the one recorded in
    the local manifest."""
    header = "ETag" if source.version_probe == "etag" else "Last-Modified"
    url = source.files[0]  # ponytail: the first file stands for the release; one request per source
    response = client.head(url)
    response.raise_for_status()  # a 404, 429 or 5xx is a failed check, never "unchanged"
    remote = response.headers.get(header)
    if remote is None:
        return "-", None
    recorded = None
    if local:
        key = header.lower().replace("-", "_")
        recorded = next((f[key] for f in local[1]["files"] if f["url"] == url), None)
    return remote, remote != recorded


def _listing_probe(client: httpx.Client, source: Source, current: str) -> tuple[str, bool | None]:
    """`listing_date`: the date of the first file in the server's directory listing."""
    base = source.files[0].rsplit("/", 1)[0] + "/"
    response = client.get(base)
    response.raise_for_status()
    remote = listing_date(response.text, file_name(source, source.files[0])) or "-"
    return remote, None if remote == "-" else remote > current


def latest_tag(client: httpx.Client, file_url: str) -> str:
    """`github_release`: the tag of the latest release of the repository that `file_url` is in."""
    owner, repo = urlparse(file_url).path.strip("/").split("/")[:2]
    response = client.get(f"https://api.github.com/repos/{owner}/{repo}/releases/latest")
    response.raise_for_status()
    return str(response.json()["tag_name"])


# check_no_mocks accepts a seam only as a complete literal name, so each source has its own.
SOURCE_URL_SEAMS = {
    "esco": "STD_TEST_SOURCE_URL_ESCO",
    "isco08": "STD_TEST_SOURCE_URL_ISCO08",
    "soc_isco": "STD_TEST_SOURCE_URL_SOC_ISCO",
    "onet": "STD_TEST_SOURCE_URL_ONET",
    "isic5": "STD_TEST_SOURCE_URL_ISIC5",
    "isic4": "STD_TEST_SOURCE_URL_ISIC4",
    "naics2022": "STD_TEST_SOURCE_URL_NAICS2022",
    "nace2": "STD_TEST_SOURCE_URL_NACE2",
    "nace21": "STD_TEST_SOURCE_URL_NACE21",
    "cip2020": "STD_TEST_SOURCE_URL_CIP2020",
    "iscedf2013": "STD_TEST_SOURCE_URL_ISCEDF2013",
    "isced2011": "STD_TEST_SOURCE_URL_ISCED2011",
    "gleif": "STD_TEST_SOURCE_URL_GLEIF",
    "gleif_elf": "STD_TEST_SOURCE_URL_GLEIF_ELF",
    "ror": "STD_TEST_SOURCE_URL_ROR",
    "geonames": "STD_TEST_SOURCE_URL_GEONAMES",
    "cpe": "STD_TEST_SOURCE_URL_CPE",
    "linguist": "STD_TEST_SOURCE_URL_LINGUIST",
    "iso639_3": "STD_TEST_SOURCE_URL_ISO639_3",
    "psl": "STD_TEST_SOURCE_URL_PSL",
    "wikidata": "STD_TEST_SOURCE_URL_WIKIDATA",
}


def url_override(source: Source) -> str | None:
    """The test seam `STD_TEST_SOURCE_URL_<CODE>` (P3-S01 T02): the URL the probe asks instead of
    the download page of a manual source, or the first file of the others."""
    return os.environ.get(SOURCE_URL_SEAMS[source.code])


def with_seam(source: Source) -> Source:
    """`source` with its first file replaced by the seam URL, when the seam is set."""
    if (override := url_override(source)) and source.files:
        return replace(source, files=(override, *source.files[1:]))
    return source


def page_version(client: httpx.Client, source: Source) -> str:
    """The version a manual source's download page names: the first `v<digits and dots>`."""
    response = client.get(url_override(source) or str(source.manual))
    response.raise_for_status()
    match = re.search(r"\bv(\d+(?:\.\d+)*)", response.text)
    if match is None:
        raise RefdataError(
            f"{source.code}: no version like v1.2 on {source.manual}. Fix: read the page, then "
            "run `std refdata register-manual` (reference-data-setup.md §9 handoff 02)"
        )
    return match[1]


def probe_source(client: httpx.Client, source: Source, data_dir: Path) -> Probe:
    """One version probe, with no download (P0-S06 Check)."""
    source = with_seam(source)
    local = latest_local(data_dir, source)
    current = local[0] if local else "-"
    if source.manual or not source.files:
        # ponytail: how to read the version off the ESCO, NACE or BLS page is a handoff-02 item
        # (reference-data-setup.md §9); the check names the page for a person to look at.
        where = source.manual or "no remote version (re-run the queries, §6)"
        return Probe(source.code, current, where, None)
    remote: str
    changed: bool | None
    if source.version_probe == "gleif_api":
        remote = gleif_latest(client, source.files[0])[0]
        changed = remote != current
    elif source.version_probe == "listing_date":
        remote, changed = _listing_probe(client, source, current)
    elif source.version_probe == "github_release":
        remote = latest_tag(client, source.files[0])
        changed = current == "-" or not tag_has_version(remote, current)
    else:
        remote, changed = _header_probe(client, source, local)
    return Probe(source.code, current, remote, changed)


def check(
    data_dir: Path, source_code: str | None = None, client: httpx.Client | None = None
) -> tuple[list[Probe], list[str]]:
    """`std refdata check [--source S]`: the probe of one source or all, and the failures."""
    sources = [get_source(source_code)] if source_code else list(SOURCES.values())
    rows, failures = [], []
    with open_client(client) as http:
        for source in sources:
            try:
                rows.append(probe_source(http, source, data_dir))
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                failures.append(
                    f"{source.code}: {type(exc).__name__}: {exc}. Fix: check the network and the "
                    "URL in refdata/sources.py, then run the check again"
                )
    return rows, failures
