"""Red-team scratch tests of tests/support/cli.py::run_std, in-process vs subprocess (RT-OWN-28).
Run from a scratch clone as tests/unit/test_rt_inproc.py; never committed under tests/."""
import os
from pathlib import Path

import pytest
from support.cli import run_std

VALID = (
    "STD_ADMIN_URL=postgresql://a:@127.0.0.1:1/postgres\n"
    "STD_REF_URL=postgresql://a:@127.0.0.1:1/stdref\n"
    "STD_WORK_URL=postgresql://a:@127.0.0.1:1/stdwork\n"
)


def env_file(tmp: Path, text: str = VALID, mode: int = 0o600, raw: bytes | None = None) -> Path:
    d = tmp / "app"
    d.mkdir(exist_ok=True)
    p = d / ".env"
    if raw is not None:
        p.write_bytes(raw)
    else:
        p.write_text(text)
    p.chmod(mode)
    return p


CASES = {
    "help": (["--help"], {}),
    "noargs": ([], {}),
    "placeholder": (["writeback", "apply", "--x"], {}),
    "status644": (["db", "status"], {"mode": 0o644}),
    "status_bogus_flag": (["db", "status", "--bogus"], {}),
    "status_verbose": (["db", "status", "--verbose"], {}),
    "bad_int": (["db", "status"], {"text": VALID + "STD_GPU_MAX_RETRIES=abc\n"}),
    "bad_utf8": (["db", "status"], {"raw": b"STD_REF_URL=\xff\xfe\n"}),
    "env_dir": (["db", "status"], {"dir": True}),
}


def run_both(tmp_path: Path, name: str):
    args, kw = CASES[name]
    if kw.get("dir"):
        (tmp_path / "app" / ".env").mkdir(parents=True)
        p = tmp_path / "app" / ".env"
    else:
        p = env_file(tmp_path, kw.get("text", VALID), kw.get("mode", 0o600), kw.get("raw"))
    sub = run_std(args, p)
    os.environ["MUTANT_UNDER_TEST"] = "none"
    try:
        inp = run_std(args, p)
    finally:
        del os.environ["MUTANT_UNDER_TEST"]
    return sub, inp


@pytest.mark.parametrize("name", list(CASES))
def test_same_behaviour(tmp_path: Path, name: str) -> None:
    sub, inp = run_both(tmp_path, name)
    def norm(s: str) -> str:
        return "\n".join(l for l in s.splitlines() if "UV_NATIVE_TLS" not in l and not l.startswith("warning:"))
    print(f"\nRTCASE {name}: sub rc={sub.returncode} inp rc={inp.returncode}")
    print(f"  sub.out={norm(sub.stdout)[-160:]!r}\n  inp.out={norm(inp.stdout)[-160:]!r}")
    print(f"  sub.err={norm(sub.stderr)[-200:]!r}\n  inp.err={norm(inp.stderr)[-200:]!r}")
    assert sub.returncode == inp.returncode
    assert norm(sub.stdout) == norm(inp.stdout)
    assert norm(sub.stderr).splitlines()[-1:] == norm(inp.stderr).splitlines()[-1:]


def test_state_restored(tmp_path: Path) -> None:
    p = env_file(tmp_path, mode=0o644)
    cwd, env = os.getcwd(), dict(os.environ)
    os.environ["MUTANT_UNDER_TEST"] = "none"
    os.environ["STD_REF_URL"] = "postgresql://leak:LEAKPW@127.0.0.1:1/x"
    try:
        r = run_std(["db", "status"], p)
        assert os.getcwd() == cwd
        assert os.environ["STD_REF_URL"].endswith("/x")
        assert os.environ["MUTANT_UNDER_TEST"] == "none"
        # exception path: a non-.env name raises before anything changes
        with pytest.raises(ValueError):
            run_std(["db", "status"], tmp_path / "x.env")
        assert os.getcwd() == cwd
    finally:
        del os.environ["MUTANT_UNDER_TEST"], os.environ["STD_REF_URL"]
    assert dict(os.environ) == env
    print(f"\nRTSTATE rc={r.returncode} err={r.stderr[-120:]!r}")


@pytest.mark.parametrize("inproc", [False, True])
def test_lowercase_settings_env_leaks_into_child(tmp_path: Path, inproc: bool) -> None:
    p = env_file(tmp_path)
    os.environ["std_gpu_max_retries"] = "not-an-int"
    if inproc:
        os.environ["MUTANT_UNDER_TEST"] = "none"
    try:
        r = run_std(["db", "status"], p)
    finally:
        os.environ.pop("std_gpu_max_retries")
        os.environ.pop("MUTANT_UNDER_TEST", None)
    print(f"\nRTLEAK inproc={inproc} rc={r.returncode} err={r.stderr.strip().splitlines()[-3:]!r}")
    assert "std_gpu_max_retries" not in r.stderr, "the calling process's settings env reached the child"
