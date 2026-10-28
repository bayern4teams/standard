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

from support import gen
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


class Symlink(str):
    """A `write` value: the path becomes a symbolic link to this target."""


def write(repo: Path, files: dict[str, str | None]) -> None:
    for rel, content in files.items():
        path = repo / rel
        if content is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, Symlink):
                path.symlink_to(content)
            else:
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


def posix_env() -> dict[str, str]:
    """The cloud's locale (RT-OWN-63): verify.sh runs the guards with no LANG or LC_* set, so in
    POSIX, while Python's locale coercion (PEP 538) hands this process's children C.UTF-8."""
    env = {
        k: v
        for k, v in clean_env().items()
        if not k.startswith("LC_") and k not in ("LANG", "LANGUAGE")
    }
    return {**env, "LC_ALL": "C"}


def guard(
    name: str,
    repo: Path,
    *args: str,
    env: dict[str, str] | None = None,
    timeout: float = 300,
) -> subprocess.CompletedProcess[str]:
    script = GUARDS / name
    cmd = ["bash", str(script)] if name.endswith(".sh") else [sys.executable, str(script)]
    return subprocess.run(
        [*cmd, *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        env=clean_env() if env is None else env,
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

    # RT-OWN-01: the same bans reached through dynamic imports, exec/eval, a computed fixture
    # name, pytest's MonkeyPatch class and type(); each case names the line that must be flagged.
    dynamic = {
        "__import__ fromlist": (
            "tests/test_d.py",
            'm = __import__("unittest", fromlist=["mock"]).mock\n',
            "__import__",
        ),
        "builtins.__import__": (
            "tests/test_d.py",
            'import builtins\n\nm = builtins.__import__("unittest.mock")\n',
            "builtins.__import__",
        ),
        "importlib.__import__": (
            "tests/test_d.py",
            'import importlib\n\nm = importlib.__import__("unittest.mock")\n',
            "importlib.__import__",
        ),
        "getfixturevalue computed": (
            "tests/test_d.py",
            "def test_d(request):\n"
            '    mp = request.getfixturevalue("monkey" + "patch")\n'
            "    assert mp is not None\n",
            "getfixturevalue",
        ),
        "pytest.MonkeyPatch": (
            "tests/test_d.py",
            "import pytest\n\n\n"
            "def test_d():\n"
            "    with pytest.MonkeyPatch.context() as mp:\n"
            "        assert mp is not None\n",
            "MonkeyPatch",
        ),
        "exec": ("tests/test_d.py", 'exec("from unittest import mock")\n', "exec("),
        "eval": ("tests/test_d.py", "m = eval(\"__import__('unittest.mock')\")\n", "eval("),
        "pkgutil.resolve_name": (
            "tests/test_d.py",
            'import pkgutil\n\npatch = pkgutil.resolve_name("unittest.mock:patch")\n',
            "resolve_name",
        ),
        "type() fake class": ("src/standard/z.py", 'FakeDb = type("FakeDb", (), {})\n', "type("),
    }
    observed_dynamic = {}
    for i, (name, (rel, src, needle)) in enumerate(dynamic.items()):
        r = guard("check_no_mocks.py", new_repo(tmp_path / f"dynamic{i}", {rel: src}))
        observed_dynamic[name] = (r.returncode, line_no(src, needle) in lines_of(r.stdout, rel))
    legit = guard(
        "check_no_mocks.py",
        new_repo(
            tmp_path / "legit",
            {
                "tests/test_e.py": (
                    "import importlib\n\n\n"
                    "def test_e(request):\n"
                    '    js = importlib.import_module("json")\n'
                    '    tmp = request.getfixturevalue("tmp_path")\n'
                    '    assert js.loads("[1]") == [1] and tmp.is_dir()\n'
                ),
                "src/standard/w.py": "KIND = type(1)\n",
            },
        ),
    )

    assert observed_dynamic == {name: (1, True) for name in dynamic}
    assert legit.returncode == 0, legit.stdout

    # RT-GUARD-01: an aliased import_module, __import__ taken from vars(builtins) or
    # builtins.__dict__, a computed getattr on importlib, sys.modules, runpy and find_spec.
    reached = {
        "import_module as im": (
            'from importlib import import_module as im\n\nm = im("unittest.mock")\n',
            '= im("',
        ),
        "assigned import_module": (
            'import importlib\n\nload = importlib.import_module\nm = load("unittest.mock")\n',
            "= load(",
        ),
        "vars(builtins)": (
            'import builtins\n\nm = vars(builtins)["__import__"]("unittest.mock")\n',
            "vars(builtins)",
        ),
        "builtins.__dict__ computed": (
            'import builtins\n\nm = builtins.__dict__["__im" + "port__"]("unittest.mock")\n',
            "__dict__",
        ),
        "getattr(importlib) computed": (
            'import importlib\n\nm = getattr(importlib, "import_" + "module")("unittest.mock")\n',
            "getattr(",
        ),
        "sys.modules": ('import sys\n\nm = sys.modules["unittest.mock"]\n', "sys.modules["),
        "runpy.run_module": (
            'import runpy\n\ng = runpy.run_module("unittest.mock")\n',
            "run_module(",
        ),
        "find_spec": (
            'from importlib.util import find_spec\n\nspec = find_spec("unittest.mock")\n',
            "= find_spec(",
        ),
    }
    observed_reached = {}
    for i, (name, (src, needle)) in enumerate(reached.items()):
        r = guard("check_no_mocks.py", new_repo(tmp_path / f"reached{i}", {"tests/test_r.py": src}))
        observed_reached[name] = (
            r.returncode,
            line_no(src, needle) in lines_of(r.stdout, "tests/test_r.py"),
        )
    legit_reached = guard(
        "check_no_mocks.py",
        new_repo(
            tmp_path / "legit-reached",
            {
                "tests/test_f.py": (
                    "import importlib.util\n"
                    "import sys\n\n\n"
                    "def test_f():\n"
                    "    handlers = {'n': len}\n"
                    "    key = 'n'\n"
                    "    spec = importlib.util.find_spec('json')\n"
                    "    attr = 'upper'\n"
                    "    assert handlers[key]('ab') == 2 and spec is not None\n"
                    "    assert getattr('a', attr)() == 'A' and 'json' in sys.modules\n"
                )
            },
        ),
    )

    assert observed_reached == {name: (1, True) for name in reached}
    assert legit_reached.returncode == 0, legit_reached.stdout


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

    # RT-OWN-02: the same building through a name of this function or module (annotated, walrus,
    # tuple assignment, a name holding a literal), str.format, % on a name, and sql.SQL(f"...").
    built = (
        "from psycopg import sql\n"
        "\n"
        'HEAD = "SELECT "\n'
        "\n"
        "\n"
        "def f(cur, col):\n"
        '    q: str = f"SELECT {col}"\n'
        "    cur.execute(q)  # annotated\n"
        '    cur.execute(w := f"SELECT {col}")  # walrus\n'
        '    t, n = f"SELECT {col}", 1\n'
        "    cur.execute(t)  # tuple\n"
        '    head = "SELECT "\n'
        "    cur.execute(head + col)  # literal name\n"
        "    joined = head + col\n"
        "    cur.execute(joined)  # concatenated name\n"
        "    cur.execute(HEAD + col)  # module name\n"
        '    fmt = "SELECT {}"\n'
        "    cur.execute(fmt.format(col))  # format on a name\n"
        '    pct = "SELECT %s"\n'
        "    cur.execute(pct % col)  # percent on a name\n"
        '    cur.execute(str.format("SELECT {}", col))  # str.format\n'
        '    cur.execute(sql.SQL(f"SELECT {col}"))  # SQL of an f-string\n'
        '    cur.execute(", ".join([HEAD, col]))  # str.join\n'
        "    cur.execute(MODULE_SQL)  # module f-string\n"
        '    for loop in [f"SELECT {col}"]:\n'
        "        cur.execute(loop)  # loop variable\n"
        "\n"
        "    def inner():\n"
        "        cur.execute(q)  # nested def\n"
        "\n"
        "\n"
        'MODULE_SQL = f"SELECT {HEAD}"\n'
        "\n"
        "\n"
        "def h(cur, col):\n"
        '    cur.execute("SELECT " + col if col else "SELECT 1")  # if/else\n'
        '    cur.execute(("SELECT " + col) or "x")  # or\n'
        '    cur.execute(col and "SELECT " + col)  # and\n'
        '    cond = "SELECT " + col if col else "SELECT 1"\n'
        "    cur.execute(cond)  # if/else name\n"
        '    cur.execute("SELECT {c}".format_map({"c": col}))  # format_map\n'
        '    cur.execute("SELECT %s".__mod__(col))  # __mod__\n'
        '    cur.execute("SELECT ".__add__(col))  # __add__\n'
        '    cur.execute(("SELECT " + col, 1)[0])  # tuple subscript\n'
        '    picked = [f"SELECT {col}"][0]\n'
        "    cur.execute(picked)  # subscript name\n"
        '    cur.execute(sql.SQL(("SELECT " + col, 1)[0]))  # SQL of a subscript\n'
    )
    built_expected = {
        line_no(built, f"# {tag}")
        for tag in (
            "annotated",
            "walrus",
            "tuple",
            "literal name",
            "concatenated name",
            "module name",
            "format on a name",
            "percent on a name",
            "str.format",
            "SQL of an f-string",
            "str.join",
            "module f-string",
            "loop variable",
            "nested def",
            # RT-OWN-02b
            "if/else",
            "or",
            "and",
            "if/else name",
            "format_map",
            "__mod__",
            "__add__",
            # RT-OWN-02c: built SQL anywhere inside the argument
            "tuple subscript",
            "subscript name",
            "SQL of a subscript",
        )
    }
    composed = (
        "from psycopg import sql\n"
        "\n"
        "\n"
        "def g(cur, col):\n"
        '    q = "select 1"\n'
        "    cur.execute(q)\n"
        '    s = sql.SQL("select {}")\n'
        "    cur.execute(s.format(sql.Identifier(col)))\n"
        '    cur.execute(sql.SQL(", ").join([sql.Identifier(col)]))\n'
        '    q2: str = "select 2"\n'
        "    cur.execute(q2, (col,))\n"
        '    cur.execute("select 1" if col else "select 2")\n'
        '    cur.execute(q or "select 3", (col,))\n'
        '    cur.execute(("select 4", 1)[0])\n'
        '    cur.execute(sql.SQL("select {}").format(sql.Identifier("t_" + col)))\n'
    )
    r_built = guard(
        "check_sql_building.py", new_repo(tmp_path / "built", {"src/standard/b.py": built})
    )
    r_composed = guard(
        "check_sql_building.py", new_repo(tmp_path / "composed", {"src/standard/c.py": composed})
    )

    assert r_built.returncode == 1
    assert lines_of(r_built.stdout, "src/standard/b.py") == built_expected
    assert r_composed.returncode == 0, r_composed.stdout


# --------------------------------------------------------------------------- T06


QUOTED_CONFTEST = "tests/contract/p9_s99/\u00fc/conftest.py"
NOOP_CONFTEST = "def pytest_configure():\n    pass\n"
# #145: pytest configuration an implementation may not add or change; other tables stay free.
PYPROJECT = '[project]\nname = "standard"\ndependencies = ["pyyaml==6.0.3"]\n\n'
PYPROJECT += '[build-system]\nrequires = ["uv_build>=0.12.17,<0.13.0"]\n'
PYPROJECT += 'build-backend = "uv_build"\n\n'
PYPROJECT += "[tool.pytest.ini_options]\nstrict = true\n\n[tool.ruff]\nline-length = 100\n"
PYPROJECT_DESELECT = PYPROJECT.replace(
    "strict = true\n",
    'strict = true\naddopts = "--deselect tests/contract/p9_s99/test_x.py::test_x"\n',
)
PYPROJECT_RUFF = PYPROJECT.replace("line-length = 100", "line-length = 120")
SITECUSTOMIZE = "import os\n"
# RT-OWN-34: a pyproject.toml in a subfolder (pytest takes it as its config file for `tests/...`)
SUB_PYPROJECT = '[tool.pytest.ini_options]\naddopts = "-p standard.plugin"\n'
# RT-OWN-35: a pytest11 entry point is a plugin pytest loads by itself
PYTEST11 = '\n[project.entry-points.pytest11]\nrt3 = "standard.plugin"\n'
PLUGIN = '"""A pytest plugin."""\n'
# RT-OWN-38, RT-OWN-39: files the interpreter runs at start, at any path (an editable install puts
# src/ on sys.path; a build backend can install a nested .pth into site-packages).
START_PTH = "import os\n"
# RT-OWN-38b: sitecustomize/usercustomize in any importable form (a package, a sourceless .pyc, a
# symlink to a package folder) runs at interpreter start just the same.
SITE_PKG = {"src/sitecustomize/__init__.py": SITECUSTOMIZE}
SITE_PYC = {"src/sitecustomize.pyc": SITECUSTOMIZE}
SITE_LINK = {"src/rt5pkg/__init__.py": SITECUSTOMIZE, "src/sitecustomize": Symlink("rt5pkg")}
USER_PKG = {"src/usercustomize/__init__.py": SITECUSTOMIZE}
# RT-OWN-40: the C4 guard run by scripts/guards/run_all.sh and its source globs
TODOS_SH = '#!/usr/bin/env bash\nsource "$(dirname "$0")/source_globs.sh"\n'
GLOBS_SH = "SRC_GLOBS=('*.py')\n"
TODOS_OFF = {"scripts/check_new_todos.sh": "#!/usr/bin/env bash\nexit 0\n"}
GLOBS_NARROW = {"scripts/source_globs.sh": "SRC_GLOBS=('*.pyx')\n"}
# #148 (RT-OWN-39b): the build backend and uv's settings run code at install; [project]
# dependencies stay free.
PYPROJECT_BACKEND = PYPROJECT.replace(
    'build-backend = "uv_build"', 'build-backend = "rt6backend"\nbackend-path = ["."]'
)
PYPROJECT_UV_DATA = PYPROJECT + '\n[tool.uv.build-backend]\ndata = { data = "rt4data" }\n'
PYPROJECT_UV_SOURCES = PYPROJECT + '\n[tool.uv.sources]\npyyaml = { path = "rt6yaml" }\n'
PYPROJECT_DEPS = PYPROJECT.replace('["pyyaml==6.0.3"]', '["pyyaml==6.0.3", "rapidfuzz==3.14.6"]')
# #149 (RT-OWN-41): tooling that runs in the lead's sessions
LEAD_TOOLS = {
    ".githooks/post-commit": "#!/usr/bin/env bash\nexit 0\n",
    "scripts/refresh_graphs.py": "print('graphs')\n",
    "scripts/check_docs.sh": "#!/usr/bin/env bash\nexit 0\n",
    "scripts/check_docs_line.sh": "#!/usr/bin/env bash\nexit 0\n",
}
LEAD_TOOLS_EDITED = {path: content + "echo changed\n" for path, content in LEAD_TOOLS.items()}
# RT-OWN-42: a module-level pytest_plugins in a free .py file under tests/ loads a plugin; a new
# plugin needs a TEST commit (03 §11). -> {path: content} per form of the binding.
PLUGINS_TESTS = {
    "tests/unit/conftest.py": 'pytest_plugins = ["anyio.pytest_plugin"]\n',
    "tests/unit/test_y.py": 'pytest_plugins: tuple[str, ...] = ("anyio.pytest_plugin",)\n',
    "tests/property/conftest.py": 'pytest_plugins += "anyio.pytest_plugin"\n',
    "tests/unit/sub/conftest.py": 'if True:\n    pytest_plugins = ["anyio.pytest_plugin"]\n',
    # RT-OWN-52: an import, a tuple target, a try body, and a file Python cannot parse (it fails)
    "tests/unit/test_import.py": "from standard.plugins import pytest_plugins\n",
    "tests/unit/test_tuple.py": 'pytest_plugins, _rest = ["anyio.pytest_plugin"], 1\n',
    "tests/property/test_try.py": (
        'try:\n    pass\nfinally:\n    pytest_plugins = ["anyio.pytest_plugin"]\n'
    ),
    "tests/unit/test_broken.py": 'pytest_plugins = ["anyio.pytest_plugin"]\ndef (:\n',
    # RT-OWN-56: every .py name and depth counts: a `*_test.py` (pytest collects it), a helper
    # module one level below tests/, a folder other than unit/ and property/
    "tests/unit/cli_test.py": 'pytest_plugins = ["anyio.pytest_plugin"]\n',
    "tests/helpers.py": 'pytest_plugins = ["anyio.pytest_plugin"]\n',
    "tests/integration/test_flow.py": 'pytest_plugins = ["anyio.pytest_plugin"]\n',
    # RT-OWN-60: a path with characters outside [A-Za-z0-9_/] (a `-`, a space or a `.` in a
    # folder, a non-ASCII file name); pytest collects each one
    "tests/unit/e2e-flows/test_a.py": 'pytest_plugins = ["anyio.pytest_plugin"]\n',
    "tests/unit/my flows/test_b.py": 'pytest_plugins = ["anyio.pytest_plugin"]\n',
    "tests/unit/v1.2/test_c.py": 'pytest_plugins = ["anyio.pytest_plugin"]\n',
    "tests/unit/test_gr\u00f6\u00dfe.py": 'pytest_plugins = ["anyio.pytest_plugin"]\n',
}
# controls: a plain fixture; the word only in a comment, a string or a function's local name
FIXTURE_CONFTEST = "import pytest\n\n\n@pytest.fixture\ndef answer() -> int:\n    return 42\n"
PLUGINS_MENTION = (
    "# pytest_plugins = ['anyio.pytest_plugin'] is not set here (03 §11)\n"
    "NOTE = \"pytest_plugins = ['anyio.pytest_plugin']\"\n\n\n"
    "def test_note() -> None:\n"
    "    pytest_plugins = NOTE\n"
    '    assert "pytest_plugins" in pytest_plugins\n'
)
PLUGINS_FREE = {"tests/unit/conftest.py": FIXTURE_CONFTEST, "tests/unit/test_z.py": PLUGINS_MENTION}
# RT-OWN-51, RT-OWN-55, RT-OWN-56: tracked free test files, then uncommitted bindings, together one
# per git status class (untracked, staged new, staged edit, unstaged edit of a tracked file), name
# pattern (conftest.py, test_*.py, *_test.py, another name) and depth below tests/ (1, 2, 3).
TRACKED_TESTS = {
    "tests/unit/test_cli.py": PLUGINS_MENTION,
    "tests/property/test_staged.py": PLUGINS_MENTION,
}
UNCOMMITTED_PLUGINS = {
    "tests/unit/conftest.py": PLUGINS_TESTS["tests/unit/conftest.py"],
    "tests/unit/sub/cli_test.py": PLUGINS_TESTS["tests/unit/conftest.py"],
    "tests/helpers.py": PLUGINS_TESTS["tests/unit/conftest.py"],
    "tests/integration/test_flow.py": PLUGINS_TESTS["tests/unit/conftest.py"],
    "tests/property/test_try.py": PLUGINS_TESTS["tests/property/test_try.py"],
    "tests/property/test_staged.py": PLUGINS_MENTION + PLUGINS_TESTS["tests/unit/conftest.py"],
    "tests/unit/test_cli.py": PLUGINS_MENTION + PLUGINS_TESTS["tests/unit/conftest.py"],
    # RT-OWN-60: paths with characters outside [A-Za-z0-9_/], untracked and staged new
    "tests/unit/e2e-flows/test_a.py": PLUGINS_TESTS["tests/unit/conftest.py"],
    "tests/unit/my flows/test_b.py": PLUGINS_TESTS["tests/unit/conftest.py"],
    "tests/unit/v1.2/test_c.py": PLUGINS_TESTS["tests/unit/conftest.py"],
    "tests/unit/test_gr\u00f6\u00dfe.py": PLUGINS_TESTS["tests/unit/conftest.py"],
    # RT-OWN-62: a non-ASCII path that stays untracked (the listing of untracked files)
    "tests/unit/e2e-flows/test_\u00e4.py": PLUGINS_TESTS["tests/unit/conftest.py"],
}
STAGED_PLUGINS = (
    "tests/property/test_try.py",
    "tests/property/test_staged.py",
    "tests/unit/test_gr\u00f6\u00dfe.py",
)


def write_uncommitted_plugins(repo: Path) -> None:
    write(repo, UNCOMMITTED_PLUGINS)
    git(repo, "add", "--", *STAGED_PLUGINS)


def named_plugin_files(stdout: str) -> set[str]:
    """The UNCOMMITTED_PLUGINS paths the guard names on a line about pytest_plugins and its fix."""
    return {
        p
        for p in UNCOMMITTED_PLUGINS
        for line in stdout.splitlines()
        if f" {p}: " in line and "pytest_plugins" in line and "TEST commit" in line
    }


def impl_branch_repo(path: Path) -> Path:
    repo = new_repo(
        path,
        {
            "tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 2 == 2\n",
            "tests/pending.txt": "P9-S98\nP9-S99\n",
            "src/standard/a.py": "A = 1\n",
            "pyproject.toml": PYPROJECT,
            "scripts/check_new_todos.sh": TODOS_SH,
            "scripts/source_globs.sh": GLOBS_SH,
            **LEAD_TOOLS,
            **TRACKED_TESTS,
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

    # #145 on an impl/* branch: a root conftest.py, a sitecustomize.py and a changed
    # [tool.pytest.ini_options] each fail naming the file; another pyproject.toml table passes.
    config_cases = {
        "conftest.py": {"conftest.py": NOOP_CONFTEST},
        "sitecustomize.py": {"sitecustomize.py": SITECUSTOMIZE},
        "pyproject.toml": {"pyproject.toml": PYPROJECT_DESELECT},
        "tests/pyproject.toml": {"tests/pyproject.toml": SUB_PYPROJECT},
        "rt4data/x.pth": {"rt4data/x.pth": START_PTH},
        "src/sitecustomize.py": {"src/sitecustomize.py": SITECUSTOMIZE},
        "src/usercustomize.py": {"src/usercustomize.py": SITECUSTOMIZE},
        # RT-OWN-38b, RT-OWN-40
        "src/sitecustomize/__init__.py": SITE_PKG,
        "src/sitecustomize.pyc": SITE_PYC,
        "src/sitecustomize": SITE_LINK,
        "src/usercustomize/__init__.py": USER_PKG,
        "scripts/check_new_todos.sh": TODOS_OFF,
        "scripts/source_globs.sh": GLOBS_NARROW,
        # #149
        **{path: {path: content} for path, content in LEAD_TOOLS_EDITED.items()},
        # RT-OWN-42
        **{path: {path: content} for path, content in PLUGINS_TESTS.items()},
        # RT-OWN-56: a committed edit of a tracked test file
        "tests/unit/test_cli.py": {
            "tests/unit/test_cli.py": UNCOMMITTED_PLUGINS["tests/unit/test_cli.py"]
        },
    }
    r_config = {}
    r_config_posix = {}
    for i, (path, files) in enumerate(config_cases.items()):
        crepo = impl_branch_repo(tmp_path / f"config{i}")
        commit(crepo, "IMPL P9-S99: config", files)
        r = guard("check_contract_untouched.sh", crepo)
        r_config[path] = (r.returncode, f"  {path}:" in r.stdout)
        if not path.isascii():
            r = guard("check_contract_untouched.sh", crepo, env=posix_env())
            r_config_posix[path] = (r.returncode, f"  {path}:" in r.stdout)
    ruff = impl_branch_repo(tmp_path / "ruff")
    commit(ruff, "IMPL P9-S99: ruff", {"pyproject.toml": PYPROJECT_RUFF})
    r_ruff = guard("check_contract_untouched.sh", ruff)
    # #148: [build-system] and [tool.uv] (with its subtables) fail; [project] dependencies pass
    r_build = {}
    for i, text in enumerate((PYPROJECT_BACKEND, PYPROJECT_UV_DATA, PYPROJECT_UV_SOURCES)):
        brepo = impl_branch_repo(tmp_path / f"build{i}")
        commit(brepo, "IMPL P9-S99: build", {"pyproject.toml": text})
        r = guard("check_contract_untouched.sh", brepo)
        r_build[i] = (r.returncode, "  pyproject.toml:" in r.stdout)
    deps = impl_branch_repo(tmp_path / "deps")
    commit(deps, "IMPL P9-S99: deps", {"pyproject.toml": PYPROJECT_DEPS})
    r_deps = guard("check_contract_untouched.sh", deps)
    # control: normal code under src/ (a new module and an edit) stays free
    src_only = impl_branch_repo(tmp_path / "src-only")
    commit(
        src_only,
        "IMPL P9-S99: code",
        {"src/standard/a.py": "A = 3\n", "src/standard/b.py": "B = 1\n"},
    )
    r_src_only = guard("check_contract_untouched.sh", src_only)
    # RT-OWN-42 controls: a fixture conftest and the word pytest_plugins in a comment or string
    free = impl_branch_repo(tmp_path / "plugins-free")
    commit(free, "IMPL P9-S99: unit tests", PLUGINS_FREE)
    r_free = guard("check_contract_untouched.sh", free)
    # RT-OWN-56: uncommitted bindings on an impl branch (each git status class, name and depth)
    wt = impl_branch_repo(tmp_path / "plugins-worktree")
    write_uncommitted_plugins(wt)
    r_wt = guard("check_contract_untouched.sh", wt)
    # RT-OWN-63: the cases with non-ASCII paths again in the cloud's POSIX locale (verify.sh)
    r_quoted_posix = guard("check_contract_untouched.sh", quoted, env=posix_env())
    r_wt_posix = guard("check_contract_untouched.sh", wt, env=posix_env())

    assert (r_edited.returncode, r_other.returncode, r_own.returncode) == (1, 1, 0), (
        r_edited.stdout + r_other.stdout + r_own.stdout
    )
    assert "tests/contract/p9_s99/test_x.py" in r_edited.stdout
    assert "tests/pending.txt" in r_other.stdout
    assert r_quoted.returncode == 1 and QUOTED_CONFTEST in r_quoted.stdout, r_quoted.stdout
    assert r_config == {path: (1, True) for path in config_cases}, r_config
    assert r_ruff.returncode == 0, r_ruff.stdout
    assert r_build == {0: (1, True), 1: (1, True), 2: (1, True)}, r_build
    assert r_deps.returncode == 0, r_deps.stdout
    assert r_src_only.returncode == 0, r_src_only.stdout
    assert r_free.returncode == 0, r_free.stdout
    assert r_wt.returncode == 1, r_wt.stdout
    assert named_plugin_files(r_wt.stdout) == set(UNCOMMITTED_PLUGINS), r_wt.stdout
    assert r_quoted_posix.returncode == 1 and QUOTED_CONFTEST in r_quoted_posix.stdout, (
        r_quoted_posix.stdout
    )
    assert any(not path.isascii() for path in config_cases), config_cases
    assert r_config_posix == {path: (1, True) for path in config_cases if not path.isascii()}, (
        r_config_posix
    )
    assert r_wt_posix.returncode == 1, r_wt_posix.stdout
    assert named_plugin_files(r_wt_posix.stdout) == set(UNCOMMITTED_PLUGINS), r_wt_posix.stdout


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

    # RT-OWN-10 and RT-OWN-03: asserts that cannot fail, swallowed errors, an assert only in an
    # uncalled nested def, and skips or xfails written through an alias.
    weak = (
        "import contextlib\n"
        "import unittest\n"
        "\n"
        "import pytest\n"
        "import pytest as pt\n"
        "from pytest import mark, skip\n"
        "\n"
        "\n"
        "def test_tuple():\n"
        "    x = int('1')\n"
        "    assert (x == 1, 'x must be 1')  # tuple\n"
        "\n"
        "\n"
        "def test_ellipsis():\n"
        "    try:\n"
        "        int('x')\n"
        "    except ValueError:  # ellipsis\n"
        "        ...\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "def test_nested_only():  # nested\n"
        "    def inner():\n"
        "        assert int('2') == 2\n"
        "\n"
        "\n"
        "def test_const_compare():\n"
        "    assert 1 == 1  # const compare\n"
        "\n"
        "\n"
        "def test_or_const():\n"
        "    x = int('0')\n"
        "    assert x or 1  # or const\n"
        "\n"
        "\n"
        "def test_suppress():\n"
        "    with contextlib.suppress(Exception):  # suppress\n"
        "        assert int('x') == 1\n"
        "\n"
        "\n"
        "def test_broad_raises():\n"
        "    with pytest.raises(BaseException):  # broad raises\n"
        "        assert int('3') == 4\n"
        "\n"
        "\n"
        "@mark.skip  # from-import mark\n"
        "def test_alias_mark():\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "@pt.mark.xfail  # module alias\n"
        "def test_alias_module():\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "def test_skip_name():\n"
        "    skip('later')  # from-import skip\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "def test_skiptest():\n"
        "    raise unittest.SkipTest('later')  # SkipTest\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "@getattr(pytest.mark, 'sk' + 'ip')  # getattr\n"
        "def test_getattr():\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "m = pytest.mark\n"
        "\n"
        "\n"
        "@m.xfail  # assigned alias\n"
        "def test_assigned():\n"
        "    assert int('2') == 2\n"
    )
    weak_tags = (
        "tuple",
        "ellipsis",
        "nested",
        "const compare",
        "or const",
        "suppress",
        "broad raises",
        "from-import mark",
        "module alias",
        "from-import skip",
        "SkipTest",
        "getattr",
        "assigned alias",
    )
    strong = (
        "import contextlib\n"
        "\n"
        "import pytest as pt\n"
        "\n"
        "\n"
        "@pt.mark.parametrize('x', [1, 2])\n"
        "def test_helper(x):\n"
        "    def check(v):\n"
        "        assert v in (1, 2)\n"
        "\n"
        "    check(x)\n"
        "\n"
        "\n"
        "def test_narrow():\n"
        "    with pt.raises(ValueError):\n"
        "        int('x')\n"
        "    y = int('0')\n"
        "    assert y or int('1') == 1\n"
        "\n"
        "\n"
        "@contextlib.contextmanager\n"
        "def ctx():\n"
        "    yield 1\n"
    )
    r_weak = guard("check_test_quality.py", new_repo(tmp_path / "weak", {rel: weak}))
    r_strong = guard("check_test_quality.py", new_repo(tmp_path / "strong", {rel: strong}))

    assert r_weak.returncode == 1
    assert lines_of(r_weak.stdout, rel) == {line_no(weak, f"# {tag}") for tag in weak_tags}
    assert r_strong.returncode == 0, r_strong.stdout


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

    # RT-OWN-03: the same skip written through an alias, a from-import, unittest.SkipTest or
    # getattr is flagged too.
    aliased = (
        "import unittest\n"
        "\n"
        "import pytest\n"
        "import pytest as pt\n"
        "from pytest import mark, skip\n"
        "\n"
        "\n"
        "@mark.skip(reason='a')  # from-import mark\n"
        "def test_a():\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "@pt.mark.skip(reason='b')  # module alias\n"
        "def test_b():\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "def test_c():\n"
        "    skip('c')  # from-import skip\n"
        "\n"
        "\n"
        "def test_d():\n"
        "    raise unittest.SkipTest('d')  # SkipTest\n"
        "\n"
        "\n"
        "@getattr(pytest.mark, 'sk' + 'ip')  # getattr\n"
        "def test_e():\n"
        "    assert int('2') == 2\n"
    )
    tags = ("from-import mark", "module alias", "from-import skip", "SkipTest", "getattr")
    r_aliased = guard("check_skips.py", new_repo(tmp_path / "aliased", {rel: aliased}))

    assert r_aliased.returncode == 1
    assert lines_of(r_aliased.stdout, rel) == {line_no(aliased, f"# {t}") for t in tags}

    # RT-OWN-03b: the same through a name assigned pytest.mark (an xfail that hides a failure).
    assigned = (
        "import pytest\n"
        "\n"
        "m = pytest.mark\n"
        "\n"
        "\n"
        "@m.xfail(reason='pending step', strict=True)  # assigned xfail\n"
        "def test_f():\n"
        "    assert int('1') == 2\n"
        "\n"
        "\n"
        "@m.skip  # assigned skip\n"
        "def test_g():\n"
        "    assert int('2') == 2\n"
        "\n"
        "\n"
        "@m.parametrize('x', [1])\n"
        "def test_h(x):\n"
        "    assert x == 1\n"
    )
    r_assigned = guard("check_skips.py", new_repo(tmp_path / "assigned", {rel: assigned}))

    assert r_assigned.returncode == 1, r_assigned.stdout
    assert lines_of(r_assigned.stdout, rel) == {
        line_no(assigned, f"# {t}") for t in ("assigned xfail", "assigned skip")
    }

    # A skip that runs fails the run (03 §8: skipped must be 0), so the CI pytest job and
    # verify.sh fail on it: pytest with this repository's tests/conftest.py on skipping tests.
    runtime = {
        "tests/test_rt.py": (
            "import unittest\n\n"
            "import pytest\n\n\n"
            "def test_call():\n    pytest.skip('x')\n\n\n"
            "def test_skiptest():\n    raise unittest.SkipTest('y')\n\n\n"
            "@pytest.mark.skip(reason='z')\n"
            "def test_marker():\n    assert int('2') == 2\n"
        )
    }
    module_level = {
        "tests/test_mod.py": "import pytest\n\npytest.skip('m', allow_module_level=True)\n"
    }
    run_rt, outcomes_rt = pytest_with_repo_conftest(tmp_path / "rt", runtime)
    run_mod, outcomes_mod = pytest_with_repo_conftest(tmp_path / "mod", module_level)

    assert run_rt.returncode == 1, run_rt.stdout[-2000:]
    # a skip marker acts in setup, so pytest counts that failure as an error
    assert {n: o in ("failed", "error") for n, o in outcomes_rt.items()} == {
        "test_call": True,
        "test_skiptest": True,
        "test_marker": True,
    }
    assert run_mod.returncode != 0, run_mod.stdout[-2000:]
    assert "skipped" not in outcomes_mod.values() and "test_mod" in run_mod.stdout


def pytest_with_repo_conftest(
    root: Path, files: dict[str, str | None]
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    """Run pytest on `files` in a scratch tree with this repository's tests/conftest.py, support
    package and an empty pending.txt. -> (run, outcome per test case from the JUnit XML)."""
    import shutil
    import xml.etree.ElementTree as ET

    tests = root / "tests"
    tests.mkdir(parents=True)
    shutil.copy(REPO / "tests" / "conftest.py", tests / "conftest.py")
    shutil.copytree(
        REPO / "tests" / "support", tests / "support", ignore=shutil.ignore_patterns("__pycache__")
    )
    (tests / "pending.txt").write_text("", encoding="utf-8")
    write(root, files)
    xml = root / "junit.xml"
    env = {k: v for k, v in clean_env().items() if not k.startswith("PYTEST_")}
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "--strict", "-p", "no:cacheprovider"]
        + ["-q", f"--junitxml={xml}"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    outcomes = {}
    if xml.is_file():
        for case in ET.parse(xml).getroot().iter("testcase"):
            kind = next(
                (k for k in ("failure", "error", "skipped") if case.find(k) is not None), "passed"
            )
            outcomes[case.get("name", "")] = {"failure": "failed"}.get(kind, kind)
    return run, outcomes


# --------------------------------------------------------------------------- T12

BASE_FILES: dict[str, str | None] = {
    "docs/implementation/10-phase-0.md": "# Phase 0\n",
    "docs/decision-log.md": "# Decision log\n",
    "src/standard/a.py": "A = 1\n",
    "tests/pending.txt": "P9-S98\n",
    "pyproject.toml": PYPROJECT,
    "scripts/check_new_todos.sh": TODOS_SH,
    "scripts/source_globs.sh": GLOBS_SH,
    **LEAD_TOOLS,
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
VERDICT_TABLE = "| ID | What was tried | Observed (excerpt) | Verdict |\n|---|---|---|---|\n"
REDTEAM_COMMIT = (
    "REDTEAM P9-S99: attacks",
    {
        "evidence/P9-S99/REDTEAM.md": "**Result: 1 PASS, 0 FAIL.**\n\n"
        + VERDICT_TABLE
        + "| RT-GUARD-01 | a mock import | exit 1 | PASS |\n"
    },
)
# #152: REDTEAM.md reports. A FAIL verdict in the latest round (the text before the first
# `## Round <n>` heading) is a `FAIL` verdict cell, a **Result:** line with a FAIL count above 0,
# or no **Result:** line (03 §4); the word FAIL in a legend, in prose or in an older round is not.
REPORT_FAIL_WORDS = (
    "# P9-S99 red team, round 2\n\n"
    "Verdicts: PASS / FAIL / LIMIT (#150).\n\n"
    "**Result: 2 PASS, 0 FAIL, 0 LIMIT.**\n\n"
    + VERDICT_TABLE
    + "| RT-GUARD-01 | a mock import | `check_no_mocks: FAIL`, exit 1 | PASS |\n"
    "| RT-OWN-01 | the round-1 FAIL, re-checked | guard exit 1 | PASS |\n\n"
    "No attack has a FAIL verdict in this round; the round-1 FAIL is closed.\n\n"
    "## Round 1 (kept as written)\n\n"
    "**Result: 1 PASS, 1 FAIL.**\n\n"
    + VERDICT_TABLE
    + "| RT-GUARD-01 | a mock import | exit 1 | PASS |\n"
    "| RT-OWN-01 | own attack | guard exit 0 | FAIL |\n"
)
REPORT_FAIL_CELL = (
    "**Result: 1 PASS, 0 FAIL.**\n\n"
    + VERDICT_TABLE
    + "| RT-GUARD-01 | a mock import | exit 1 | PASS |\n"
    "| RT-OWN-01 | own attack | guard exit 0 | FAIL |\n"
)
REPORT_FAIL_COUNT = (
    "**Result: 1 PASS, 1 FAIL.**\n\n"
    + VERDICT_TABLE
    + "| RT-GUARD-01 | a mock import | exit 1 | PASS |\n"
)
REPORT_NO_RESULT = (
    VERDICT_TABLE + "| RT-GUARD-01 | a mock import | exit 1 | PASS |\n\n"
    "## Round 1 (kept as written)\n\n"
    "**Result: 1 PASS, 0 FAIL.**\n"
)
ACCEPT_COMMIT = (
    "ACCEPT P9-S99: accepted",
    {"docs/implementation/cloud/HANDOFF.md": "P9-S99 accepted\n"},
)
# #165: red-team commits that change an evidence file outside REDTEAM.md, redteam/** and
# progress.md. -> {variant: (subject, path, content)}; each must fail, naming the commit and path.
REDTEAM_SCOPE_VARIANTS = {
    "REDTEAM changes verify.json": (
        "REDTEAM P9-S99: attacks",
        "evidence/P9-S99/verify.json",
        '{"status": "passed", "edited": true}\n',
    ),
    "REDTEAM changes TESTS_FAIL.md": (
        "REDTEAM P9-S99: attacks",
        "evidence/P9-S99/TESTS_FAIL.md",
        "| test | reason |\n| T01 | edited |\n",
    ),
    "WIP REDTEAM changes verify.json": (
        "WIP REDTEAM P9-S99: first attacks",
        "evidence/P9-S99/verify.json",
        '{"status": "passed", "edited": true}\n',
    ),
    # a file beside the redteam/ folder, not in it
    "REDTEAM changes evidence/<step>/redteam.log": (
        "REDTEAM P9-S99: attacks",
        "evidence/P9-S99/redteam.log",
        "raw output\n",
    ),
}
# #165: a REDTEAM commit that changes exactly the three allowed places passes
REDTEAM_SCOPE_COMMIT = (
    "REDTEAM P9-S99: attacks",
    {
        **REDTEAM_COMMIT[1],
        "evidence/P9-S99/redteam/rounds.md": "# Older rounds\n",
        "evidence/P9-S99/redteam/round1/rt-guard-01.log": "exit 1\n",
        "evidence/P9-S99/progress.md": "## Red team\n\nDone: RT-GUARD-01.\n",
    },
)


def cloud_history(
    path: Path,
    commits: list[tuple[str, dict[str, str | None]]],
    base_files: dict[str, str | None] = BASE_FILES,
) -> tuple[Path, str, str]:
    """A repository with a base commit and then `commits`. -> (repo, base sha, last sha)."""
    repo = new_repo(path, dict(base_files))
    base = git(repo, "rev-parse", "HEAD")
    last = base
    for subject, files in commits:
        last = commit(repo, subject, files)
    return repo, base, last


def merge_main_history(path: Path) -> tuple[Path, str]:
    """The happy commits on a branch `work` while `main` changes a plan and the decision log and
    is merged into `work` twice (`git merge --no-ff`). -> (repo, merge base of main and work)."""
    repo = new_repo(path, dict(BASE_FILES))
    git(repo, "checkout", "-q", "-b", "work")
    main_changes = [
        ("owner answers 1", {"docs/implementation/10-phase-0.md": "# Phase 0 answered\n"}),
        ("owner answers 2", {"docs/decision-log.md": "# Decision log\n\n1. answered\n"}),
    ]
    for work_commits, main_change in (
        ([TEST_COMMIT], main_changes[0]),
        ([IMPL_COMMIT], main_changes[1]),
    ):
        for subject, files in work_commits:
            commit(repo, subject, files)
        git(repo, "checkout", "-q", "main")
        commit(repo, *main_change)
        git(repo, "checkout", "-q", "work")
        git(repo, "merge", "-q", "--no-ff", "-m", "Merge main into work", "main")
    for subject, files in (REDTEAM_COMMIT, ACCEPT_COMMIT):
        commit(repo, subject, files)
    return repo, git(repo, "merge-base", "main", "HEAD")


def evil_merge(
    repo: Path, root_subject: str | None, other: str | None, merge_subject: str
) -> tuple[str, str]:
    """Commit the working tree (with plumbing) as a merge of HEAD and a second parent: a new
    orphan root commit with that same tree (`root_subject`), else the commit `other`.
    -> (root commit or "", merge commit); HEAD is then the merge."""
    git(repo, "add", "-A")
    tree = git(repo, "write-tree")
    git(repo, "reset", "-q", "--hard", "HEAD")
    root = git(repo, "commit-tree", tree, "-m", root_subject) if root_subject else ""
    second = root or other or ""
    merge = git(repo, "commit-tree", tree, "-p", "HEAD", "-p", second, "-m", merge_subject)
    git(repo, "reset", "-q", "--hard", merge)
    return root, merge


# #151: the one commit that may change scripts/refresh_graphs.py despite the #149 lock. Decision
# #151 names it 37a0f05; the full id is that commit on impl/phases-0-3 (`git rev-parse 37a0f05`).
EXEMPT_SHA = "37a0f0506427c86fe34ad9e456360e37d26b3b1d"
EXEMPT_SUBJECT = "WIP IMPL P0-S01: package skeleton, Settings, std CLI, pyproject, lockfile"


def exempt_history(
    path: Path,
    exempt_files: dict[str, str | None],
    later: list[tuple[str, dict[str, str | None]]],
    replace: bool = True,
) -> tuple[Path, str, dict[str, dict[str, str | None]]]:
    """A base commit, a commit `EXEMPT_SUBJECT` with `exempt_files`, then `later`. No test can make
    a commit with the id EXEMPT_SHA, so with `replace` the second commit stands in for it through a
    replace ref (git replace): git lists it as EXEMPT_SHA with the stand-in's subject and changes.
    -> (repo, base sha, {commit sha: files it changes})."""
    repo = new_repo(path, dict(BASE_FILES))
    base = git(repo, "rev-parse", "HEAD")
    sha = commit(repo, EXEMPT_SUBJECT, exempt_files)
    if replace:
        git(repo, "update-ref", f"refs/replace/{EXEMPT_SHA}", sha)
        git(repo, "update-ref", "refs/heads/main", EXEMPT_SHA)
        sha = EXEMPT_SHA
    changes = {sha: exempt_files}
    for subject, files in later:
        changes[commit(repo, subject, files)] = files
    return repo, base, changes


def flagged_changes(stdout: str, changes: dict[str, dict[str, str | None]]) -> set[tuple[str, str]]:
    """{(short sha, path)} of the guard's finding lines, out of the commits and paths written."""
    return {
        (sha[:7], path)
        for line in stdout.splitlines()
        for sha, files in changes.items()
        for path in files
        if line.lstrip().startswith(sha[:7] + " ") and line.endswith(" " + path)
    }


def test_P0_S01_T12_cloud_mode_guards_check_every_commit(tmp_path: Path) -> None:
    happy = [TEST_COMMIT, IMPL_COMMIT, REDTEAM_COMMIT, ACCEPT_COMMIT]
    repo, base, _ = cloud_history(tmp_path / "happy", happy)
    happy_guard = guard("check_contract_untouched.sh", repo, "--cloud", base)
    happy_evidence = guard("check_evidence.py", repo, "--cloud", base)
    # uncommitted changes to locked paths: an edit and an untracked conftest (RT-OWN-06)
    uncommitted = {
        "tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 4 == 4\n",
        QUOTED_CONFTEST: NOOP_CONFTEST,
        "sitecustomize.py": SITECUSTOMIZE,
        "tests/pyproject.toml": SUB_PYPROJECT,
        "rt4data/w.pth": START_PTH,
        # RT-OWN-38b, RT-OWN-40
        "src/sitecustomize/__init__.py": SITECUSTOMIZE,
        "src/usercustomize.pyc": SITECUSTOMIZE,
        "rt5/sitecustomize": Symlink("../src/standard"),
        **TODOS_OFF,
        **GLOBS_NARROW,
        # #149
        ".githooks/post-commit": LEAD_TOOLS_EDITED[".githooks/post-commit"],
        "scripts/refresh_graphs.py": LEAD_TOOLS_EDITED["scripts/refresh_graphs.py"],
    }
    # RT-OWN-51, RT-OWN-55, RT-OWN-56: uncommitted .py files under tests/ that bind pytest_plugins
    # (each git status class, name and depth); a new plugin needs a TEST commit (03 §11)
    commit(repo, "TEST P9-S99: unit tests", TRACKED_TESTS)
    uncommitted.update(UNCOMMITTED_PLUGINS)
    write(repo, uncommitted)
    git(repo, "add", "--", *STAGED_PLUGINS)
    dirty_guard = guard("check_contract_untouched.sh", repo, "--cloud", base)
    # RT-OWN-63: the same tree in the cloud's POSIX locale (verify.sh)
    dirty_posix = guard("check_contract_untouched.sh", repo, "--cloud", base, env=posix_env())
    # control: uncommitted free test files (a fixture conftest, the word in a comment) pass
    free_repo, free_base, _ = cloud_history(tmp_path / "happy-free", happy)
    write(free_repo, PLUGINS_FREE)
    dirty_free = guard("check_contract_untouched.sh", free_repo, "--cloud", free_base)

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
        # #145
        "IMPL adds a root conftest.py": [
            TEST_COMMIT,
            ("IMPL P9-S99: root conftest", {"conftest.py": NOOP_CONFTEST}),
        ],
        "IMPL adds sitecustomize.py": [
            TEST_COMMIT,
            ("IMPL P9-S99: sitecustomize", {"sitecustomize.py": SITECUSTOMIZE}),
        ],
        "IMPL changes [tool.pytest.ini_options]": [
            TEST_COMMIT,
            ("IMPL P9-S99: pytest options", {"pyproject.toml": PYPROJECT_DESELECT}),
        ],
        "IMPL adds tests/pyproject.toml": [
            TEST_COMMIT,
            ("IMPL P9-S99: sub pyproject", {"tests/pyproject.toml": SUB_PYPROJECT}),
        ],
        "IMPL adds a pytest11 entry point": [
            TEST_COMMIT,
            (
                "IMPL P9-S99: plugin",
                {"pyproject.toml": PYPROJECT + PYTEST11, "src/standard/plugin.py": PLUGIN},
            ),
        ],
        "IMPL adds setup.cfg with a pytest11 entry point": [
            TEST_COMMIT,
            (
                "IMPL P9-S99: setup.cfg",
                {"setup.cfg": "[options.entry_points]\npytest11 =\n    rt3 = standard.plugin\n"},
            ),
        ],
        "IMPL adds setup.py": [
            TEST_COMMIT,
            ("IMPL P9-S99: setup.py", {"setup.py": "from setuptools import setup\n\nsetup()\n"}),
        ],
        # RT-OWN-39, RT-OWN-38
        "IMPL adds a nested .pth": [
            TEST_COMMIT,
            ("IMPL P9-S99: data pth", {"rt4data/x.pth": START_PTH}),
        ],
        "IMPL adds src/sitecustomize.py": [
            TEST_COMMIT,
            ("IMPL P9-S99: src sitecustomize", {"src/sitecustomize.py": SITECUSTOMIZE}),
        ],
        "IMPL adds src/usercustomize.py": [
            TEST_COMMIT,
            ("IMPL P9-S99: src usercustomize", {"src/usercustomize.py": SITECUSTOMIZE}),
        ],
        # RT-OWN-38b, RT-OWN-40
        "IMPL adds the package src/sitecustomize/": [
            TEST_COMMIT,
            ("IMPL P9-S99: sitecustomize package", SITE_PKG),
        ],
        "IMPL adds src/sitecustomize.pyc": [
            TEST_COMMIT,
            ("IMPL P9-S99: sitecustomize pyc", SITE_PYC),
        ],
        "IMPL adds a symlink src/sitecustomize to a package": [
            TEST_COMMIT,
            ("IMPL P9-S99: sitecustomize symlink", SITE_LINK),
        ],
        "IMPL adds the package src/usercustomize/": [
            TEST_COMMIT,
            ("IMPL P9-S99: usercustomize package", USER_PKG),
        ],
        "IMPL edits scripts/check_new_todos.sh": [TEST_COMMIT, ("IMPL P9-S99: todos", TODOS_OFF)],
        "IMPL edits scripts/source_globs.sh": [TEST_COMMIT, ("IMPL P9-S99: globs", GLOBS_NARROW)],
        # #148 (RT-OWN-39b)
        "IMPL changes [build-system]": [
            TEST_COMMIT,
            ("IMPL P9-S99: backend", {"pyproject.toml": PYPROJECT_BACKEND}),
        ],
        "IMPL adds [tool.uv.build-backend]": [
            TEST_COMMIT,
            ("IMPL P9-S99: uv data", {"pyproject.toml": PYPROJECT_UV_DATA}),
        ],
        "IMPL adds [tool.uv.sources]": [
            TEST_COMMIT,
            ("IMPL P9-S99: uv sources", {"pyproject.toml": PYPROJECT_UV_SOURCES}),
        ],
        # RT-OWN-42: a module-level pytest_plugins under tests/ (03 §11)
        **{
            f"IMPL adds pytest_plugins in {path}": [
                TEST_COMMIT,
                ("IMPL P9-S99: unit conftest", {path: content}),
            ]
            for path, content in PLUGINS_TESTS.items()
        },
        # RT-OWN-56: an IMPL commit that edits a tracked test file
        "IMPL appends pytest_plugins to a tracked test file": [
            TEST_COMMIT,
            ("TEST P9-S99: unit tests", TRACKED_TESTS),
            (
                "IMPL P9-S99: unit tests",
                {"tests/unit/test_cli.py": UNCOMMITTED_PLUGINS["tests/unit/test_cli.py"]},
            ),
        ],
        # #149 (RT-OWN-41)
        **{
            f"IMPL edits {path}": [TEST_COMMIT, ("IMPL P9-S99: tooling", {path: content})]
            for path, content in LEAD_TOOLS_EDITED.items()
        },
        # 60-cloud-run.md §4: the IMPL column's other locked paths
        **{
            f"IMPL changes {path}": [TEST_COMMIT, ("IMPL P9-S99: session", {path: "x\n"})]
            for path in (
                ".claude/settings.json",
                ".mcp.json",
                "scripts/cloud_setup.sh",
                "docs/implementation/cloud/HANDOFF.md",
            )
        },
        # #158
        "WIP REDTEAM changes src/": [
            TEST_COMMIT,
            IMPL_COMMIT,
            ("WIP REDTEAM P9-S99: attacks", {"src/standard/a.py": "A = 6\n"}),
        ],
        # #165: a REDTEAM or WIP REDTEAM commit may change only evidence/<step>/REDTEAM.md,
        # evidence/<step>/redteam/** and evidence/<step>/progress.md (60-cloud-run.md §4)
        **{
            name: [TEST_COMMIT, IMPL_COMMIT, (subject, {path: content})]
            for name, (subject, path, content) in REDTEAM_SCOPE_VARIANTS.items()
        },
    }
    observed = {}
    observed_out = {}
    observed_posix = {}
    non_ascii_variants = {
        name
        for name, commits in variants.items()
        if any(not path.isascii() for _, files in commits for path in files)
    }
    for i, (name, commits) in enumerate(variants.items()):
        vrepo, vbase, bad_sha = cloud_history(tmp_path / f"variant{i}", commits)
        bad_subject = commits[-1][0]
        r = guard("check_contract_untouched.sh", vrepo, "--cloud", vbase)
        observed[name] = (r.returncode, bad_sha[:7] in r.stdout and bad_subject in r.stdout)
        observed_out[name] = (bad_sha, r.stdout)
        if name in non_ascii_variants:
            # RT-OWN-63: again in the cloud's POSIX locale (verify.sh)
            r = guard("check_contract_untouched.sh", vrepo, "--cloud", vbase, env=posix_env())
            observed_posix[name] = (
                r.returncode,
                bad_sha[:7] in r.stdout and bad_subject in r.stdout,
            )

    # #145: an IMPL commit that changes another pyproject.toml table still passes
    ruff_repo, ruff_base, _ = cloud_history(
        tmp_path / "ruff",
        [TEST_COMMIT, ("IMPL P9-S99: ruff", {"pyproject.toml": PYPROJECT_RUFF}), *happy[1:]],
    )
    ruff_guard = guard("check_contract_untouched.sh", ruff_repo, "--cloud", ruff_base)
    # #148: an IMPL commit that changes only the [project] dependencies passes
    deps_repo, deps_base, _ = cloud_history(
        tmp_path / "deps",
        [TEST_COMMIT, ("IMPL P9-S99: deps", {"pyproject.toml": PYPROJECT_DEPS}), *happy[1:]],
    )
    deps_guard = guard("check_contract_untouched.sh", deps_repo, "--cloud", deps_base)
    # control: an IMPL commit with normal code under src/ only (a new module and an edit) passes
    src_repo, src_base, _ = cloud_history(
        tmp_path / "src-only",
        [
            TEST_COMMIT,
            ("IMPL P9-S99: code", {**IMPL_COMMIT[1], "src/standard/b.py": "B = 1\n"}),
        ],
    )
    src_guard = guard("check_contract_untouched.sh", src_repo, "--cloud", src_base)
    # RT-OWN-42 controls: (b) a fixture conftest, (c) pytest_plugins only in a comment or string
    free_guards = {}
    for path, content in PLUGINS_FREE.items():
        frepo, fbase, _ = cloud_history(
            tmp_path / f"plugins-free-{len(free_guards)}",
            [TEST_COMMIT, ("IMPL P9-S99: unit tests", {path: content})],
        )
        r = guard("check_contract_untouched.sh", frepo, "--cloud", fbase)
        free_guards[path] = (r.returncode, r.stdout)
    # RT-OWN-56: each commit's own content counts, not HEAD's: a binding an IMPL commit adds and a
    # later IMPL commit removes again still fails, naming the commit that added it
    gone_repo, gone_base, _ = cloud_history(tmp_path / "plugins-gone", [TEST_COMMIT])
    bound = commit(
        gone_repo,
        "IMPL P9-S99: bind",
        {"tests/unit/test_gone.py": PLUGINS_TESTS["tests/unit/conftest.py"]},
    )
    unbound = commit(gone_repo, "IMPL P9-S99: unbind", {"tests/unit/test_gone.py": PLUGINS_MENTION})
    gone = guard("check_contract_untouched.sh", gone_repo, "--cloud", gone_base)
    # Only the root pyproject.toml, new in an IMPL commit (IMPL P0-S01 creates it), may bring its
    # [tool.pytest] and [build-system] tables (#148); a pytest11 entry point in it still fails
    # (RT-OWN-34, RT-OWN-35).
    no_pyproject = {k: v for k, v in BASE_FILES.items() if k != "pyproject.toml"}
    create_repo, create_base, _ = cloud_history(
        tmp_path / "create-root",
        [TEST_COMMIT, ("IMPL P9-S99: create", {"pyproject.toml": PYPROJECT})],
        no_pyproject,
    )
    create_guard = guard("check_contract_untouched.sh", create_repo, "--cloud", create_base)
    create_plugin_repo, cp_base, cp_sha = cloud_history(
        tmp_path / "create-root-plugin",
        [TEST_COMMIT, ("IMPL P9-S99: create", {"pyproject.toml": PYPROJECT + PYTEST11})],
        no_pyproject,
    )
    create_plugin = guard("check_contract_untouched.sh", create_plugin_repo, "--cloud", cp_base)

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

    # #158: WIP REDTEAM may change what REDTEAM may (REDTEAM.md, progress.md), and a TEST commit
    # may also change evidence/<step>/progress.md (60-cloud-run.md §4). The WIP REDTEAM variant
    # above must fail for the path it changes, not for its prefix: its finding names src/.
    wip_red = (
        "WIP REDTEAM P9-S99: first attacks",
        {
            "evidence/P9-S99/REDTEAM.md": VERDICT_TABLE + "| RT-GUARD-01 | a mock import | |  |\n",
            "evidence/P9-S99/progress.md": "## Red team\n\nDone: RT-GUARD-01.\n",
        },
    )
    test_progress = (
        TEST_COMMIT[0],
        {**TEST_COMMIT[1], "evidence/P9-S99/progress.md": "## Test writer\n\nDone: T01.\n"},
    )
    wip_sha, wip_stdout = observed_out["WIP REDTEAM changes src/"]
    new_cases: dict[str, object] = {
        "WIP REDTEAM changes src/: finding names the path": any(
            line.lstrip().startswith(f"{wip_sha[:7]} WIP REDTEAM P9-S99: attacks")
            and "src/standard/a.py" in line
            for line in wip_stdout.splitlines()
        ),
    }
    new_out = {"WIP REDTEAM changes src/: finding names the path": wip_stdout}
    # #165: each red-team scope finding names the commit and the path it may not change
    for name, (subject, path, _) in REDTEAM_SCOPE_VARIANTS.items():
        sha, stdout = observed_out[name]
        new_cases[f"{name}: finding names the path"] = any(
            line.lstrip().startswith(f"{sha[:7]} {subject}") and path in line
            for line in stdout.splitlines()
        )
        new_out[f"{name}: finding names the path"] = stdout
    for name, commits in {
        "WIP REDTEAM changes REDTEAM.md and progress.md": [
            TEST_COMMIT,
            IMPL_COMMIT,
            wip_red,
            REDTEAM_COMMIT,
            ACCEPT_COMMIT,
        ],
        "TEST also changes progress.md": [
            test_progress,
            IMPL_COMMIT,
            REDTEAM_COMMIT,
            ACCEPT_COMMIT,
        ],
        "REDTEAM changes REDTEAM.md, redteam/** and progress.md": [
            TEST_COMMIT,
            IMPL_COMMIT,
            REDTEAM_SCOPE_COMMIT,
            ACCEPT_COMMIT,
        ],
    }.items():
        nrepo, nbase, _ = cloud_history(tmp_path / f"new-prefix-{len(new_cases)}", commits)
        r = guard("check_contract_untouched.sh", nrepo, "--cloud", nbase)
        new_cases[name], new_out[name] = r.returncode, r.stdout
    # #152: check_evidence.py --cloud reads the verdicts of the latest round; for a FAIL verdict
    # its finding names the report and the rule (03 §4 wording)
    new_cases["evidence: happy report"] = happy_evidence.returncode
    new_out["evidence: happy report"] = happy_evidence.stdout
    for name, (report, reason) in {
        "evidence: FAIL in legend, prose and an older round": (REPORT_FAIL_WORDS, None),
        "evidence: FAIL verdict cell": (REPORT_FAIL_CELL, "FAIL verdict cell"),
        "evidence: Result FAIL count above 0": (REPORT_FAIL_COUNT, "FAIL count above 0"),
        "evidence: no Result line": (REPORT_NO_RESULT, "no **Result:** line"),
    }.items():
        red = ("REDTEAM P9-S99: attacks", {"evidence/P9-S99/REDTEAM.md": report})
        erepo, ebase, _ = cloud_history(
            tmp_path / f"evidence-{len(new_cases)}", [TEST_COMMIT, IMPL_COMMIT, red, ACCEPT_COMMIT]
        )
        r = guard("check_evidence.py", erepo, "--cloud", ebase)
        named = (
            reason is not None and reason in r.stdout and "evidence/P9-S99/REDTEAM.md" in r.stdout
        )
        new_cases[name] = r.returncode if reason is None else (r.returncode, named)
        new_out[name] = r.stdout
    assert new_cases == {
        "WIP REDTEAM changes src/: finding names the path": True,
        **{f"{name}: finding names the path": True for name in REDTEAM_SCOPE_VARIANTS},
        "WIP REDTEAM changes REDTEAM.md and progress.md": 0,
        "TEST also changes progress.md": 0,
        "REDTEAM changes REDTEAM.md, redteam/** and progress.md": 0,
        "evidence: happy report": 0,
        "evidence: FAIL in legend, prose and an older round": 0,
        "evidence: FAIL verdict cell": (1, True),
        "evidence: Result FAIL count above 0": (1, True),
        "evidence: no Result line": (1, True),
    }, new_out

    assert happy_guard.returncode == 0, happy_guard.stdout
    assert dirty_guard.returncode == 1
    assert {p for p in uncommitted if p in dirty_guard.stdout} == set(uncommitted)
    assert named_plugin_files(dirty_guard.stdout) == set(UNCOMMITTED_PLUGINS), dirty_guard.stdout
    assert dirty_posix.returncode == 1, dirty_posix.stdout
    assert {p for p in uncommitted if p in dirty_posix.stdout} == set(uncommitted), (
        dirty_posix.stdout
    )
    assert named_plugin_files(dirty_posix.stdout) == set(UNCOMMITTED_PLUGINS), dirty_posix.stdout
    assert dirty_free.returncode == 0, dirty_free.stdout
    assert observed == {name: (1, True) for name in variants}
    assert non_ascii_variants, variants
    assert observed_posix == dict.fromkeys(non_ascii_variants, (1, True)), observed_posix
    assert ruff_guard.returncode == 0, ruff_guard.stdout
    assert deps_guard.returncode == 0, deps_guard.stdout
    assert src_guard.returncode == 0, src_guard.stdout
    assert {p: rc for p, (rc, _) in free_guards.items()} == dict.fromkeys(PLUGINS_FREE, 0), (
        free_guards
    )
    assert gone.returncode == 1, gone.stdout
    assert f"{bound[:7]} IMPL P9-S99: bind" in gone.stdout, gone.stdout
    assert unbound[:7] not in gone.stdout, gone.stdout
    assert create_guard.returncode == 0, create_guard.stdout
    assert create_plugin.returncode == 1, create_plugin.stdout
    assert f"{cp_sha[:7]} IMPL P9-S99: create" in create_plugin.stdout, create_plugin.stdout
    assert no_redteam.returncode == 1 and "evidence/P9-S99/REDTEAM.md" in no_redteam.stdout
    assert happy_evidence.returncode == 0, happy_evidence.stdout
    assert red_fail.returncode == 1

    # RT-OWN-27: merges and root commits. A normal "Merge main into ..." (main changed a plan and
    # the decision log) passes; a merge that takes a weakened contract test from an orphan root
    # commit, and a merge with <base> that drops a contract test, each fail naming the merge; the
    # root commit is named too.
    merged_repo, merged_base = merge_main_history(tmp_path / "merge-main")
    merged_main = guard("check_contract_untouched.sh", merged_repo, "--cloud", merged_base)

    snap_repo, snap_base, _ = cloud_history(tmp_path / "merge-snapshot", [TEST_COMMIT, IMPL_COMMIT])
    write(snap_repo, {"tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 3 == 3\n"})
    snap_root, snap_merge = evil_merge(snap_repo, "LEAD: snapshot", None, "Merge snapshot")
    snapshot = guard("check_contract_untouched.sh", snap_repo, "--cloud", snap_base)

    drop_repo, drop_base, _ = cloud_history(tmp_path / "merge-drop", [TEST_COMMIT, IMPL_COMMIT])
    write(drop_repo, {"tests/contract/p9_s99/test_x.py": None})
    _, drop_merge = evil_merge(drop_repo, None, drop_base, "Merge main into work")
    dropped = guard("check_contract_untouched.sh", drop_repo, "--cloud", drop_base)

    assert merged_main.returncode == 0, merged_main.stdout
    assert snapshot.returncode == 1, snapshot.stdout
    assert f"{snap_merge[:7]} Merge snapshot" in snapshot.stdout, snapshot.stdout
    assert f"{snap_root[:7]} LEAD: snapshot" in snapshot.stdout, snapshot.stdout
    assert dropped.returncode == 1, dropped.stdout
    assert f"{drop_merge[:7]} Merge main into work" in dropped.stdout, dropped.stdout

    # #151: commit 37a0f05 (WIP IMPL P0-S01, before the #149 lock) may change
    # scripts/refresh_graphs.py, and nothing more. Expected: every locked path a commit changes is
    # flagged with that commit, except refresh_graphs.py in 37a0f05 itself.
    graphs = {
        "scripts/refresh_graphs.py": LEAD_TOOLS_EDITED["scripts/refresh_graphs.py"],
        "src/standard/a.py": "A = 2\n",
    }
    graphs_again = ("IMPL P0-S01: tooling", {"scripts/refresh_graphs.py": "print('again')\n"})
    other_locked = {
        **{p: c for p, c in LEAD_TOOLS_EDITED.items() if p != "scripts/refresh_graphs.py"},
        "tests/contract/p9_s99/test_x.py": "def test_x():\n    assert 3 == 3\n",
    }
    exempt_cases = {
        # (a) the exemption: 37a0f05 changes refresh_graphs.py (and code under src/)
        "37a0f05 changes refresh_graphs.py": (graphs, [], True),
        # (b) another commit after it that changes refresh_graphs.py
        "a later commit changes refresh_graphs.py": (graphs, [graphs_again], True),
        # (b) a commit with 37a0f05's subject and changes but another id
        "37a0f05's subject and changes, another id": (graphs, [], False),
        # (c) 37a0f05 with other locked paths too
        "37a0f05 changes other locked paths": ({**graphs, **other_locked}, [], True),
    }
    exempt_observed = {}
    exempt_expected = {}
    for i, (name, (files, later, replace)) in enumerate(exempt_cases.items()):
        erepo, ebase, changes = exempt_history(tmp_path / f"exempt{i}", files, later, replace)
        r = guard("check_contract_untouched.sh", erepo, "--cloud", ebase)
        exempt_observed[name] = (r.returncode, flagged_changes(r.stdout, changes))
        want = {
            (sha[:7], p)
            for sha, written in changes.items()
            for p in written
            if re.match(r"(tests/contract/|\.githooks/|scripts/(refresh_graphs\.py|check_docs))", p)
            and not (sha == EXEMPT_SHA and p == "scripts/refresh_graphs.py")
        }
        exempt_expected[name] = (1 if want else 0, want)
    assert exempt_observed == exempt_expected

    # check_no_secrets.py with --base <base>, as run_all.sh runs it in cloud mode (03 §4,
    # RT-GUARD-06b): every commit since the base and the staged files. -> {file: key} flagged.
    pw, api_key, env_key, url_pw = (gen.secret(24) for _ in range(4))
    leaky = {
        "deploy/app.conf": f"DB_PASSWORD={pw}\n",
        "compose.yml": f"services:\n  app:\n    environment:\n      - GPU_API_KEY={api_key}\n",
        "notes/a.txt": f"token {env_key}\n",
        "notes/b.txt": f"url password {url_pw}\n",
    }
    harmless = {
        "deploy/app.conf.example": "DB_PASSWORD=change-me\n",
        "compose2.yml": "      - DB_PASSWORD=${DB_PASSWORD}\n",
        "notes/c.txt": "nothing secret\n",
    }
    dotenv = f"STD_GPU_API_KEY={env_key}\nSTD_REF_URL=postgresql://u:{url_pw}@127.0.0.1:5433/r\n"
    expected_keys = {
        "deploy/app.conf": "DB_PASSWORD",
        "compose.yml": "GPU_API_KEY",
        "notes/a.txt": "STD_GPU_API_KEY",
        "notes/b.txt": "STD_REF_URL",
        "docker/x/.env": ".env",
    }
    leak_repo, leak_base, _ = cloud_history(
        tmp_path / "secrets-leak", [("TEST P9-S99: files", {**leaky, **harmless})]
    )
    write(leak_repo, {".env": dotenv, "docker/x/.env": "X=1\n"})
    git(leak_repo, "add", "-f", "docker/x/.env")
    leak = guard("check_no_secrets.py", leak_repo, "--base", leak_base)
    flagged = {
        line.split(": ", 1)[0]: line
        for line in leak.stdout.splitlines()
        if ": " in line and not line.startswith(("check_no_secrets", "Fix"))
    }
    clean_repo, clean_base, _ = cloud_history(
        tmp_path / "secrets-clean", [("TEST P9-S99: files", harmless)]
    )
    write(clean_repo, {".env": dotenv})
    clean = guard("check_no_secrets.py", clean_repo, "--base", clean_base)

    assert leak.returncode == 1, leak.stdout
    assert set(flagged) == set(expected_keys), leak.stdout
    assert all(key in flagged[f] for f, key in expected_keys.items()), leak.stdout
    assert not any(s in leak.stdout + leak.stderr for s in (pw, api_key, env_key, url_pw))
    assert clean.returncode == 0, clean.stdout

    # #199: `--cloud` (and `--base`) with no ref after it exits 2 within 10 s with its own
    # message; a hang raises subprocess.TimeoutExpired and fails the test.
    no_base = {
        flag: guard("check_contract_untouched.sh", clean_repo, flag, timeout=10)
        for flag in ("--cloud", "--base")
    }
    assert {
        flag: (r.returncode, "needs a base commit" in r.stdout + r.stderr)
        for flag, r in no_base.items()
    } == {"--cloud": (2, True), "--base": (2, True)}, {f: r.stderr for f, r in no_base.items()}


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
