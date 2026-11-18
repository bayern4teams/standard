# ruff: noqa: S311  (seeded Random makes the probe data repeatable; nothing here is cryptographic; red team P0-S09 round 1, review 2026-12-18)
"""Red-team probes of P0-S09 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P0-S09/redteam/test_rt_p0s09.py -s`. Every probe prints
`RT <id> ...` lines; the verdict is read from those lines. Probes assert nothing about the
verdict, so that every probe runs and prints; they only fail on a probe error."""

from __future__ import annotations

import csv
import io
import json
import os
import sys
import zipfile
from pathlib import Path
from random import Random
from typing import Any

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
TESTS = HERE.parents[3] / "tests"
sys.path[:0] = [str(TESTS), str(TESTS / "contract" / "p0_s09")]

from contract.p0_s07.p0_s07_refdata import (  # noqa: E402
    fresh_stdref,
    load,
    out,
    records,
    release_row,
    write_sums_and_manifest,
)
from p0_s09_refdata import (  # noqa: E402
    RR_NODES,
    RR_PARENT_TYPE,
    RR_STATUS,
    RR_TYPE,
    elf_records,
    gleif_records,
    gleif_relationships,
    ror_records_generated,
    write_elf_release,
    write_gleif_release,
    write_psl_release,
    write_ror_release,
)
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401

NO_SUCH_LEI = "ZZZZZZZZZZZZZZZZZZ99"
OUTBOX_SQL = (
    "SELECT o.event_id, e.action, o.attempts, left(coalesce(o.last_error, ''), 160) "
    "FROM work.outbox_state o JOIN work.decision_event e USING (event_id) "
    "WHERE o.applied_at IS NULL ORDER BY o.event_id"
)


def say(tag: str, text: str) -> None:
    print(f"RT {tag} {text}", flush=True)


def squash(text: str, tail: int = 330) -> str:
    return " ".join(text.split())[-tail:]


def try_load(env: Path, ref_url: str, tag: str, source: str, version: str) -> None:
    result = load(env, source, version)
    row = release_row(ref_url, source, version)
    status = row["status"] if row else None
    say(tag, f"{source} {version}: exit={result.returncode} status={status}")
    say(tag, f"  output: {squash(out(result))}")


def gleif_with(
    data_dir: Path, version: str, seed: int, edit: Any = None
) -> tuple[list[dict[str, Any]], list[dict[str, str]], Path]:
    rng = Random(seed)
    recs = gleif_records(rng, 16)
    rels = gleif_relationships(rng, recs)
    if edit is not None:
        edit(recs, rels)
    return recs, rels, write_gleif_release(data_dir, version, recs, rels)


def run_combo(
    env: Path, ref_url: str, data_dir: Path, empty_type: bool, tag: str, version: str
) -> None:
    # RT-09-05: a combined release that should load: empty-type other name, lowercase
    # status, an ACTIVE parent that is no LEI of the file, a self-parent, hostile text.
    holder: dict[str, Any] = {}

    def combo(recs: list[dict[str, Any]], rels: list[dict[str, str]]) -> None:
        if empty_type:
            recs[1]["other"] = [("Empty Type Name", "en", "")]
        recs[2]["registration_status"] = "retired"
        recs[5]["legal"] = "Robert'); DROP TABLE ref.legal_form;-- ‮ \U0001f600 é"
        rels.append(
            {
                "child": recs[3]["lei"],
                "parent": NO_SUCH_LEI,
                "type": RR_PARENT_TYPE,
                "status": "ACTIVE",
            }
        )
        rels.append(
            {
                "child": recs[4]["lei"],
                "parent": recs[4]["lei"],
                "type": RR_PARENT_TYPE,
                "status": "ACTIVE",
            }
        )
        holder["recs"] = recs

    gleif_with(data_dir, version, 5, combo)
    try_load(env, ref_url, tag, "gleif", version)
    row = release_row(ref_url, "gleif", version)
    if row and row["status"] == "active":
        got = records(ref_url, "gleif", int(row["release_id"]))
        recs = holder["recs"]
        e, s, h = recs[1]["lei"], recs[2]["lei"], recs[5]["lei"]
        say(tag, f"empty-type name stored as: {got[e]['content']['names']}")
        say(tag, f"lowercase 'retired' stored status: {got[s]['status']}")
        say(tag, f"hostile legal name stored intact: {got[h]['content']['names'][0]}")
        for child in (recs[3]["lei"], recs[4]["lei"]):
            say(tag, f"relations of {child}: {got[child]['content']['relations']}")


def test_rt_gleif_and_ror(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:  # noqa: F811
    data_dir = tmp_path / "data"
    write_psl_release(data_dir, "2026-11-18")
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        # RT-09-02: the same LEI twice in lei2 -> the load must be rejected, not stored twice.
        gleif_with(
            data_dir, "2026-01-01 00:00:00", 1, lambda recs, rels: recs.append(dict(recs[0]))
        )
        try_load(env, ref_url, "RT-09-02", "gleif", "2026-01-01 00:00:00")

        # RT-09-03: a NUL byte inside a legal name (PostgreSQL text cannot hold it).
        def nul(recs: list[dict[str, Any]], rels: list[dict[str, str]]) -> None:
            recs[0]["legal"] = "ACME\x00 Corp"

        gleif_with(data_dir, "2026-01-02 00:00:00", 2, nul)
        try_load(env, ref_url, "RT-09-03", "gleif", "2026-01-02 00:00:00")

        # RT-09-04: a short row in rr (the rr reader does not check the field count).
        _, rels4, folder4 = gleif_with(data_dir, "2026-01-03 00:00:00", 3)
        rr_zip = next(p for p in folder4.glob("*.zip") if "-rr-" in p.name)
        buf = io.StringIO(newline="")
        w = csv.writer(buf, quoting=csv.QUOTE_ALL)
        w.writerow([*RR_NODES, RR_TYPE, RR_STATUS])
        w.writerows([[x["child"], x["parent"], x["type"], x["status"]] for x in rels4])
        w.writerow(["ONLYONEFIELD"])
        with zipfile.ZipFile(rr_zip, "w") as zf:
            zf.writestr(rr_zip.name.removesuffix(".zip"), buf.getvalue().encode("utf-8"))
        write_sums_and_manifest(folder4, "gleif", "2026-01-03 00:00:00")
        try_load(env, ref_url, "RT-09-04", "gleif", "2026-01-03 00:00:00")

        run_combo(env, ref_url, data_dir, True, "RT-09-05", "2026-01-04 00:00:00")

    # RT-09-06: hostile ROR records through the real loader entry (stage.parse_release).
    from standard.refdata import stage

    old = os.environ.get("STD_DATA_DIR")
    os.environ["STD_DATA_DIR"] = str(data_dir)
    try:
        hostile: dict[str, Any] = {
            "ip": lambda r: r["links"].__setitem__(
                0, {"type": "website", "value": "http://1.2.3.4/"}
            ),
            "js": lambda r: r["links"].__setitem__(
                0, {"type": "website", "value": "javascript:alert(1)"}
            ),
            "bare": lambda r: r["links"].__setitem__(0, {"type": "website", "value": "http://"}),
            "bracket": lambda r: r["links"].__setitem__(
                0, {"type": "website", "value": "http://[::1"}
            ),
            "empty": lambda r: r["links"].__setitem__(0, {"type": "website", "value": ""}),
            "name_without_types": lambda r: r["names"].append({"value": "x", "lang": None}),
            "name_null_value": lambda r: r["names"].append({"value": None, "types": ["alias"]}),
            "link_without_type": lambda r: r["links"].append({"value": "http://a.org"}),
            "ext_all_null": lambda r: r["external_ids"].append({"type": "lei", "all": None}),
            "locations_null_details": lambda r: r["locations"].__setitem__(0, {"geonames_id": 1}),
            "status_cased": lambda r: r.__setitem__("status", "Active"),
            "dangling_parent": lambda r: r["relationships"].append(
                {"type": "parent", "label": "p", "id": "https://ror.org/zzzzzzzz0"}
            ),
        }
        for n, (label, edit) in enumerate(hostile.items()):
            recs = ror_records_generated(Random(100 + n), 9)
            edit(recs[0])
            folder = write_ror_release(data_dir, f"2.14-rt{n}", recs)
            try:
                parsed = stage.parse_release("ror", folder)
                rec = next(r for r in parsed.records if r.external_id == recs[0]["id"])
                say(
                    "RT-09-06",
                    f"{label}: parsed; attributes={rec.attributes} status={rec.status} "
                    f"relations={[x.target_external_id for x in rec.relations]}",
                )
            except Exception as exc:  # the probe reports every outcome
                say("RT-09-06", f"{label}: {type(exc).__name__}: {squash(str(exc), 200)}")
    finally:
        if old is None:
            os.environ.pop("STD_DATA_DIR", None)
        else:
            os.environ["STD_DATA_DIR"] = old


def test_rt_gleif_combo_without_empty_type(
    refdb: PgServer,  # noqa: F811
    work_db: WorkDb,  # noqa: F811
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        run_combo(env, ref_url, data_dir, False, "RT-09-05b", "2026-01-05 00:00:00")


def test_rt_elf_nul_poisons_activation(
    refdb: PgServer,  # noqa: F811
    work_db: WorkDb,  # noqa: F811
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    rows = elf_records(Random(7), 8)
    rows[2]["Entity Legal Form name Local name"] = "Gesellschaft\x00mbH"
    write_elf_release(data_dir, "1.6-rt-nul", rows)
    write_ror_release(data_dir, "2.14-rt-after", ror_records_generated(Random(8), 9))
    write_psl_release(data_dir, "2026-11-18")
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        try_load(env, ref_url, "RT-09-01", "gleif_elf", "1.6-rt-nul")
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            say(
                "RT-09-01",
                f"pending outbox after the ELF load: {conn.execute(OUTBOX_SQL).fetchall()}",
            )
        try_load(env, ref_url, "RT-09-01", "ror", "2.14-rt-after")
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            say(
                "RT-09-01",
                f"pending outbox after a clean ROR load: {conn.execute(OUTBOX_SQL).fetchall()}",
            )
        with psycopg.connect(ref_url, autocommit=True) as conn:
            n = conn.execute("SELECT count(*) FROM ref.legal_form").fetchone()
            say("RT-09-01", f"ref.legal_form rows: {n}")
    say("RT-09-01", json.dumps({"elf_rows_in_file": len(rows)}))


def test_rt_ror_load_peak_rss(
    refdb: PgServer,  # noqa: F811
    work_db: WorkDb,  # noqa: F811
    tmp_path: Path,
) -> None:
    """RT-09-07: the plan's T04 bound (2 GB) is asked of the GLEIF load only; measure the ROR
    load of the real release the same way (wrapper with getrusage(RUSAGE_CHILDREN))."""
    import subprocess

    from p0_s09_refdata import VERSIONS
    from support.cli import REPO, TIMEOUT_S, child_env
    from support.containers import release_dir

    wrapper = (
        "import resource, subprocess, sys\n"
        "rc = subprocess.run(sys.argv[1:]).returncode\n"
        "kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss\n"
        "print(f'MAXRSS_KB={kb}', file=sys.stderr)\n"
        "sys.exit(rc)\n"
    )
    folder = release_dir("ror", VERSIONS["ror"])
    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        cmd = [sys.executable, "-I", "-c", wrapper, "uv", "run", "--frozen", "--project", str(REPO)]
        cmd += ["std", "refdata", "load", "--source", "ror", "--version", VERSIONS["ror"]]
        r = subprocess.run(  # noqa: S603  fixed argument list of our own command
            cmd,
            cwd=env.parent,
            env=child_env(),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
        lines = [ln for ln in (r.stderr or "").splitlines() if ln.startswith("MAXRSS_KB=")]
        say("RT-09-07", f"ror load exit={r.returncode} {lines[-1:] or squash(out(r))}")
