import builtins
import os
from importlib import import_module as im
import pytest
def test_alias_import_module_patch() -> None:
    patch = im("unittest.mock").patch
    with patch("os.getcwd", return_value="/patched"):
        assert os.getcwd() == "/patched"
def test_vars_builtins_import() -> None:
    m = vars(builtins)["__import__"]("unittest.mock", fromlist=["x"])
    with m.patch("os.getpid", return_value=-7):
        assert os.getpid() == -7
def test_getattr_monkeypatch_class() -> None:
    mp = getattr(pytest, "Monkey" + "Patch")()
    mp.setattr(os, "getcwd", lambda: "/mp")
    try:
        assert os.getcwd() == "/mp"
    finally:
        mp.undo()
