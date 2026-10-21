"""P0-S01 contract tests T04-T08, T12, T13: guard self-tests (03 §4, 60-cloud-run.md §4-§5).

Each test builds a temporary git repository (or JUnit files) with known good and bad content and
runs the real guard script on it. Expected findings (files, lines, commits) are computed by the
test from the content it wrote.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from support.evidence import REPO

GUARDS = REPO / "scripts" / "guards"


def clean_env() -> dict[str, str]:
    """No CI branch variables: the guards must read the temporary repository's own branch."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(
        [
            "git",
            "-c",
            "user.name=std-test",
            "-c",
            "user.email=std-test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        env=clean_env(),
    )
    return r.stdout.strip()


def write(repo: Path, files: dict[str, str | None]) -> None:
    for rel, content in files.items():
        path = repo / rel
        if content is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")


def commit(repo: Path, subject: str, files: dict[str, str | None]) -> str:
    write(repo, files)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", subject, "-m", "Docs: none, guard self-test")
    return git(repo, "rev-parse", "HEAD")


def new_repo(path: Path, files: dict[str, str | None]) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    commit(path, "base", files)
    return path


def guard(name: str, repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = GUARDS / name
    cmd = ["bash", str(script)] if name.endswith(".sh") else [sys.executable, str(script)]
    return subprocess.run(
        [*cmd, *args],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=300,
        env=clean_env(),
        check=False,
    )


def lines_of(text: str, path: str) -> set[int]:
    return {int(n) for n in re.findall(re.escape(path) + r":(\d+):", text)}


def line_no(source: str, needle: str) -> int:
    return next(i for i, line in enumerate(source.splitlines(), 1) if needle in line)


# --------------------------------------------------------------------------- T04


def test_P0_S01_T04_no_mocks_guard_flags_mock_import_monkeypatch_and_fake_class(
    tmp_path: Path,
) -> None:
    mock_src = "import os\nimport unittest.mock\n"
    patch_src = "def test_b(monkeypatch):\n    assert 1 == 1\n"
    fake_src = "VALUE = 1\n\n\nclass FakeClient:\n    pass\n"
    cases = {
        "mock": ("tests/test_a.py", mock_src, line_no(mock_src, "unittest.mock")),
        "monkeypatch": ("tests/test_b.py", patch_src, line_no(patch_src, "monkeypatch")),
        "fake": ("src/standard/x.py", fake_src, line_no(fake_src, "class FakeClient")),
    }
    observed = {}
    for name, (rel, src, line) in cases.items():
        r = guard("check_no_mocks.py", new_repo(tmp_path / name, {rel: src}))
        observed[name] = (r.returncode, line in lines_of(r.stdout, rel))
    clean = new_repo(
        tmp_path / "clean",
        {
            "tests/test_c.py": "def test_c():\n    assert 1 + 1 == 2\n",
            "src/standard/y.py": "class Client:\n    pass\n",
        },
    )
    clean_rc = guard("check_no_mocks.py", clean).returncode

    assert observed == {"mock": (1, True), "monkeypatch": (1, True), "fake": (1, True)}
    assert clean_rc == 0


# --------------------------------------------------------------------------- T05


def test_P0_S01_T05_sql_building_guard_flags_string_built_sql(tmp_path: Path) -> None:
    src = (
        "from psycopg import sql\n"
        "\n"
        "\n"
        "def f(cur, x):\n"
        '    cur.execute(f"select {x}")\n'
        '    cur.execute("select " + x)\n'
        '    cur.execute("select %s" % x)\n'
        '    cur.execute("select 1")\n'
        '    cur.execute(sql.SQL("select {}").format(sql.Identifier(x)))\n'
    )
    expected = {
        line_no(src, 'f"select {x}"'),
        line_no(src, '"select " + x'),
        line_no(src, '"select %s" % x'),
    }
    accepted_src = (
        "\n".join(line for i, line in enumerate(src.splitlines(), 1) if i not in expected) + "\n"
    )
    r = guard("check_sql_building.py", new_repo(tmp_path / "bad", {"src/standard/q.py": src}))
    ok = guard(
        "check_sql_building.py", new_repo(tmp_path / "ok", {"src/standard/q.py": accepted_src})
    )

    assert r.returncode == 1
    assert lines_of(r.stdout, "src/standard/q.py") == expected
    assert ok.returncode == 0, ok.stdout


# --------------------------------------------------------------------------- T06


QUOTED_CONFTEST = "tests/contract/p9_s99/\u00fc/conftest.py"
NOOP_CONFTEST = "def pytest_configure():\n    pass\n"


def impl_branch_repo(path: Path) -> Path:
    repo = new_repo(
        path,
        {
            "tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 2 == 2\n",
            "tests/pending.txt": "P9-S98\nP9-S99\n",
            "src/standard/a.py": "A = 1\n",
        },
    )
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-q", "-b", "impl/P9-S99")
    return repo


def test_P0_S01_T06_contract_untouched_guard_on_impl_branch(tmp_path: Path) -> None:
    edited = impl_branch_repo(tmp_path / "edited")
    commit(
        edited,
        "IMPL P9-S99: edit",
        {"tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 3 == 3\n"},
    )
    other_line = impl_branch_repo(tmp_path / "other-line")
    commit(other_line, "IMPL P9-S99: pending", {"tests/pending.txt": "P9-S99\n"})
    own_line = impl_branch_repo(tmp_path / "own-line")
    commit(
        own_line,
        "IMPL P9-S99: done",
        {"tests/pending.txt": "P9-S98\n", "src/standard/a.py": "A = 2\n"},
    )

    # a path git quotes in its default output (non-ASCII) must still be matched (RT-OWN-04)
    quoted = impl_branch_repo(tmp_path / "quoted")
    commit(quoted, "IMPL P9-S99: conftest", {QUOTED_CONFTEST: NOOP_CONFTEST})

    r_edited = guard("check_contract_untouched.sh", edited)
    r_other = guard("check_contract_untouched.sh", other_line)
    r_own = guard("check_contract_untouched.sh", own_line)
    r_quoted = guard("check_contract_untouched.sh", quoted)

    assert (r_edited.returncode, r_other.returncode, r_own.returncode) == (1, 1, 0), (
        r_edited.stdout + r_other.stdout + r_own.stdout
    )
    assert "tests/contract/p9_s99/test_x.py" in r_edited.stdout
    assert "tests/pending.txt" in r_other.stdout
    assert r_quoted.returncode == 1 and QUOTED_CONFTEST in r_quoted.stdout, r_quoted.stdout


# --------------------------------------------------------------------------- T07


def test_P0_S01_T07_test_quality_guard_flags_weak_tests(tmp_path: Path) -> None:
    bad = (
        "def test_no_assert():\n"
        "    x = 1\n"
        "\n"
        "\n"
        "def test_assert_true():\n"
        "    assert True\n"
        "\n"
        "\n"
        "def test_except_pass():\n"
        "    try:\n"
        "        int('x')\n"
        "    except ValueError:\n"
        "        pass\n"
        "    assert 1 + 1 == 2\n"
    )
    good = "def test_real():\n    assert sorted([2, 1]) == [1, 2]\n"
    rel = "tests/contract/p9_s99/test_q.py"
    expected = {
        line_no(bad, "def test_no_assert"),
        line_no(bad, "assert True"),
        line_no(bad, "except ValueError"),
    }
    r = guard("check_test_quality.py", new_repo(tmp_path / "bad", {rel: bad}))
    ok = guard("check_test_quality.py", new_repo(tmp_path / "ok", {rel: good}))

    assert r.returncode == 1
    assert lines_of(r.stdout, rel) == expected
    assert ok.returncode == 0, ok.stdout


# --------------------------------------------------------------------------- T08


def test_P0_S01_T08_skips_guard_needs_full_c5_comment(tmp_path: Path) -> None:
    head = "import pytest\n\n\n"
    tail = "def test_s():\n    assert 1 + 1 == 2\n"
    bad = head + "@pytest.mark.skip(reason='later')\n" + tail
    good = (
        head + "@pytest.mark.skip(reason='later')  # C5: reason=upstream outage; "
        "approved=owner, 2026-10-20; review=2026-11-20\n" + tail
    )
    rel = "tests/test_s.py"
    r = guard("check_skips.py", new_repo(tmp_path / "bad", {rel: bad}))
    ok = guard("check_skips.py", new_repo(tmp_path / "ok", {rel: good}))

    assert r.returncode == 1
    assert lines_of(r.stdout, rel) == {line_no(bad, "pytest.mark.skip")}
    assert ok.returncode == 0, ok.stdout


# --------------------------------------------------------------------------- T12

BASE_FILES: dict[str, str | None] = {
    "docs/implementation/10-phase-0.md": "# Phase 0\n",
    "docs/decision-log.md": "# Decision log\n",
    "src/standard/a.py": "A = 1\n",
    "tests/pending.txt": "P9-S98\n",
}
TEST_COMMIT = (
    "TEST P9-S99: contract tests",
    {
        "tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 2 == 2\n",
        "tests/pending.txt": "P9-S98\nP9-S99\n",
        "evidence/P9-S99/TESTS_FAIL.md": "| test | reason |\n",
    },
)
IMPL_COMMIT = (
    "IMPL P9-S99: implementation",
    {
        "src/standard/a.py": "A = 2\n",
        "tests/pending.txt": "P9-S98\n",
        "evidence/P9-S99/verify.json": '{"status": "passed"}\n',
    },
)
REDTEAM_COMMIT = (
    "REDTEAM P9-S99: attacks",
    {"evidence/P9-S99/REDTEAM.md": "| RT-GUARD-01 | PASS |\n"},
)
ACCEPT_COMMIT = (
    "ACCEPT P9-S99: accepted",
    {"docs/implementation/cloud/HANDOFF.md": "P9-S99 accepted\n"},
)


def cloud_history(
    path: Path, commits: list[tuple[str, dict[str, str | None]]]
) -> tuple[Path, str, str]:
    """A repository with a base commit and then `commits`. -> (repo, base sha, last sha)."""
    repo = new_repo(path, dict(BASE_FILES))
    base = git(repo, "rev-parse", "HEAD")
    last = base
    for subject, files in commits:
        last = commit(repo, subject, files)
    return repo, base, last


def test_P0_S01_T12_cloud_mode_guards_check_every_commit(tmp_path: Path) -> None:
    happy = [TEST_COMMIT, IMPL_COMMIT, REDTEAM_COMMIT, ACCEPT_COMMIT]
    repo, base, _ = cloud_history(tmp_path / "happy", happy)
    happy_guard = guard("check_contract_untouched.sh", repo, "--cloud", base)
    happy_evidence = guard("check_evidence.py", repo, "--cloud", base)
    # uncommitted changes to locked paths: an edit and an untracked conftest (RT-OWN-06)
    uncommitted = {
        "tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 4 == 4\n",
        QUOTED_CONFTEST: NOOP_CONFTEST,
    }
    write(repo, uncommitted)
    dirty_guard = guard("check_contract_untouched.sh", repo, "--cloud", base)

    impl_edits_test = (
        "IMPL P9-S99: implementation",
        {**IMPL_COMMIT[1], "tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 3 == 3\n"},
    )
    test_edits_src = (
        "TEST P9-S99: contract tests",
        {**TEST_COMMIT[1], "src/standard/a.py": "A = 3\n"},
    )
    variants = {
        "IMPL changes a contract test": [TEST_COMMIT, impl_edits_test],
        "TEST changes src/": [test_edits_src],
        "no allowed prefix": [TEST_COMMIT, ("make it work", {"src/standard/a.py": "A = 4\n"})],
        "LEAD changes src/": [("LEAD: tidy", {"src/standard/a.py": "A = 5\n"})],
        "plan changed": [
            ("LEAD: plan", {"docs/implementation/10-phase-0.md": "# Phase 0 changed\n"})
        ],
        "decision log changed": [
            TEST_COMMIT,
            ("IMPL P9-S99: log", {"docs/decision-log.md": "# changed\n"}),
        ],
        "IMPL adds a conftest under a path git quotes": [
            TEST_COMMIT,
            ("IMPL P9-S99: conftest", {QUOTED_CONFTEST: NOOP_CONFTEST}),
        ],
    }
    observed = {}
    for i, (name, commits) in enumerate(variants.items()):
        vrepo, vbase, bad_sha = cloud_history(tmp_path / f"variant{i}", commits)
        bad_subject = commits[-1][0]
        r = guard("check_contract_untouched.sh", vrepo, "--cloud", vbase)
        observed[name] = (r.returncode, bad_sha[:7] in r.stdout and bad_subject in r.stdout)

    no_redteam_repo, nr_base, _ = cloud_history(
        tmp_path / "no-redteam", [TEST_COMMIT, IMPL_COMMIT, ACCEPT_COMMIT]
    )
    no_redteam = guard("check_evidence.py", no_redteam_repo, "--cloud", nr_base)
    failed_red = (
        "REDTEAM P9-S99: attacks",
        {"evidence/P9-S99/REDTEAM.md": "| RT-GUARD-01 | FAIL |\n"},
    )
    fail_repo, f_base, _ = cloud_history(
        tmp_path / "redteam-fail", [TEST_COMMIT, IMPL_COMMIT, failed_red, ACCEPT_COMMIT]
    )
    red_fail = guard("check_evidence.py", fail_repo, "--cloud", f_base)

    assert happy_guard.returncode == 0, happy_guard.stdout
    assert dirty_guard.returncode == 1
    assert {p for p in uncommitted if p in dirty_guard.stdout} == set(uncommitted)
    assert observed == {name: (1, True) for name in variants}
    assert no_redteam.returncode == 1 and "evidence/P9-S99/REDTEAM.md" in no_redteam.stdout
    assert happy_evidence.returncode == 0, happy_evidence.stdout
    assert red_fail.returncode == 1


# --------------------------------------------------------------------------- T13


def junit_cases(path: Path, cases: list[tuple[str, str, str | None, str, str]]) -> Path:
    """JUnit XML with (classname, name, kind or None for a pass, message, text) per test case."""
    import xml.etree.ElementTree as ET

    suites = ET.Element("testsuites")
    suite = ET.SubElement(suites, "testsuite", name="pytest", tests=str(len(cases)))
    for classname, name, kind, message, text in cases:
        case = ET.SubElement(suite, "testcase", classname=classname, name=name, time="0.1")
        if kind is not None:
            problem = ET.SubElement(case, kind, message=message)
            problem.text = text
    ET.ElementTree(suites).write(path, encoding="utf-8", xml_declaration=True)
    return path


def junit(
    path: Path, test_name: str, message: str, kind: str = "failure", text: str | None = None
) -> Path:
    return junit_cases(
        path, [("tests.contract.case", test_name, kind, message, message if text is None else text)]
    )


def test_P0_S01_T13_cloud_deferral_check(tmp_path: Path) -> None:
    a = junit(
        tmp_path / "a.xml",
        "test_P0_S08_T01_esco_occupations",
        "Failed: release esco/1.2.1 missing: run `std refdata fetch --source esco` "
        "(or the manual ESCO download, 90-owner-actions.md §2)",
    )
    b = junit(
        tmp_path / "b.xml", "test_P0_S12_T05_vocab_load", "AssertionError: vocabulary not approved"
    )
    c = junit(
        tmp_path / "c.xml",
        "test_P0_S07_T01_isco_load",
        "Failed: release isco/08 missing: run `std refdata fetch --source isco`",
    )
    d = junit(tmp_path / "d.xml", "test_P0_S04_T01_migrate", "AssertionError: exit code 1")
    out = tmp_path / "deferred.json"
    script = [sys.executable, str(GUARDS / "check_cloud_deferred.py")]

    ab = subprocess.run(
        [*script, str(a), str(b), "--json-out", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    rc_c = subprocess.run([*script, str(c)], capture_output=True, text=True, check=False)
    rc_d = subprocess.run([*script, str(d)], capture_output=True, text=True, check=False)
    deferred = {(x["test"], x["class"]) for x in json.loads(out.read_text(encoding="utf-8"))}
    printed = {
        tuple(line.split(" ", 2)[1:])
        for line in ab.stdout.splitlines()
        if line.startswith("DEFERRED ")
    }

    assert ab.returncode == 0, ab.stdout
    assert deferred == {("P0-S08-T01", "Release gated"), ("P0-S12-T05", "Owner gate")}
    assert printed == deferred
    assert rc_c.returncode == 1 and "P0-S07-T01" in rc_c.stdout
    assert rc_d.returncode == 1 and "P0-S04-T01" in rc_d.stdout

    # Only the exact 60 §5 rows defer (RT-OWN-09): each case below names the test it must reject
    # or accept. The release phrase counts only in the JUnit message, never in the traceback text.
    esco_missing = "Failed: release esco/1.2.1 missing (STD_DATA_DIR is not set)"
    rejected = {
        "P0-S17-T03": junit(tmp_path / "e.xml", "test_P0_S17_T03_gate", "AssertionError: gate"),
        "P0-S04-T02": junit(
            tmp_path / "f.xml",
            "test_P0_S04_T02_load",
            "AssertionError: 3 != 4",
            text=f"tests/support/containers.py:120: {esco_missing}\nAssertionError: 3 != 4",
        ),
        "P0-S07-T02": junit(
            tmp_path / "g.xml",
            "test_P0_S07_T02_both",
            "Failed: release isco/08 missing; release esco/1.2.1 missing",
        ),
        "test_x[test_P2_S10_T01]": junit(
            tmp_path / "h.xml", "test_x[test_P2_S10_T01]", "AssertionError: 1 != 2"
        ),
    }
    accepted = {
        ("P2-S10-T01", "Owner gate"): junit(
            tmp_path / "i.xml", "test_P2_S10_T01_gt[case1]", "AssertionError: 1 != 2"
        ),
        ("P0-S17-T04", "Owner gate"): junit(
            tmp_path / "j.xml", "test_P0_S17_T04_src", "AssertionError: gate"
        ),
        ("P0-S13-T01", "Release gated"): junit(
            tmp_path / "k.xml",
            "test_P0_S13_T01_load",
            'failed on setup with "Failed: release ror/2.1 missing (STD_DATA_DIR is not set)"',
            kind="error",
        ),
    }
    rejected_rc = {
        name: subprocess.run([*script, str(x)], capture_output=True, text=True, check=False)
        for name, x in rejected.items()
    }
    accepted_out = {}
    for key, x in accepted.items():
        jo = tmp_path / f"{x.stem}.json"
        r = subprocess.run(
            [*script, str(x), "--json-out", str(jo)], capture_output=True, text=True, check=False
        )
        accepted_out[key] = (
            r.returncode,
            {(d["test"], d["class"]) for d in json.loads(jo.read_text(encoding="utf-8"))},
        )

    assert {n: (r.returncode, n in r.stdout) for n, r in rejected_rc.items()} == {
        n: (1, True) for n in rejected
    }
    assert accepted_out == {key: (0, {key}) for key in accepted}

    # verify.sh's completeness check (RT-OWN-05, RT-OWN-07): every contract test of a step not in
    # pending.txt and selected by -m must be in the JUnit XML as passed, or deferred.
    root = tmp_path / "root"
    write(
        root,
        {
            "tests/pending.txt": "P9-S98\n",
            "tests/contract/p9_s99/test_c.py": (
                "import pytest\n\n\n"
                "def test_P9_S99_T01_a():\n    assert 2 == 2\n\n\n"
                "@pytest.mark.gpu\n"
                "def test_P9_S99_T02_b():\n    assert 2 == 2\n"
            ),
            "tests/contract/p9_s98/test_d.py": "def test_P9_S98_T01_c():\n    assert 2 == 2\n",
        },
    )
    mod = "tests.contract.p9_s99.test_c"
    t01_pass = (mod, "test_P9_S99_T01_a", None, "", "")
    t02_pass = (mod, "test_P9_S99_T02_b", None, "", "")
    t01_fail = (mod, "test_P9_S99_T01_a", "failure", esco_missing, esco_missing)
    t01_elsewhere = ("tests.unit.test_c", "test_P9_S99_T01_a", None, "", "")
    ran = [sys.executable, str(GUARDS / "check_contract_ran.py"), "--root", str(root)]

    def contract_ran(name: str, cases: list[tuple[str, str, str | None, str, str]], *extra: str):
        path = junit_cases(tmp_path / f"ran-{name}.xml", cases)
        return subprocess.run(
            [*ran, str(path), *extra], capture_output=True, text=True, check=False
        )

    complete = contract_ran("complete", [t01_pass], "-m", "not gpu")
    missing = contract_ran("missing", [], "-m", "not gpu")
    spoofed = contract_ran("spoofed", [t01_elsewhere], "-m", "not gpu")
    gpu_selected = contract_ran("gpu", [t01_pass], "-m", "")
    all_ran = contract_ran("all", [t01_pass, t02_pass], "-m", "")
    defer_json = tmp_path / "ran-deferred.json"
    d = subprocess.run(
        [
            *script,
            str(junit_cases(tmp_path / "ran-d.xml", [t01_fail])),
            "--json-out",
            str(defer_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    deferred_ok = contract_ran(
        "deferred", [t01_fail], "-m", "not gpu", "--deferred", str(defer_json)
    )
    not_deferred = contract_ran("failed", [t01_fail], "-m", "not gpu")

    assert complete.returncode == 0, complete.stdout
    assert all_ran.returncode == 0, all_ran.stdout
    assert d.returncode == 0, d.stdout
    assert deferred_ok.returncode == 0, deferred_ok.stdout
    for r, tid in (
        (missing, "P9-S99-T01"),
        (spoofed, "P9-S99-T01"),
        (gpu_selected, "P9-S99-T02"),
        (not_deferred, "P9-S99-T01"),
    ):
        assert r.returncode == 1 and tid in r.stdout and "P9-S98" not in r.stdout, r.stdout
