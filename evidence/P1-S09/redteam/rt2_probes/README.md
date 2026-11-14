Round-2 probes of the red team (see `../REDTEAM.md`, section Round 2). They are not collected by pytest here
(the files are named `probe_*.py`). To re-run: copy `conftest_probe.py` as `conftest.py` and each `probe_X.py` as
`test_probe_X.py` into `tests/probe_rt2/` of the server clone, then run `uv run pytest -q -p no:randomly --runxfail -s tests/probe_rt2`
under `flock /tmp/std-heavy-2.lock`. `raw/` holds the `PROBE` lines of the server logs (`b-rt2-N.log`).
