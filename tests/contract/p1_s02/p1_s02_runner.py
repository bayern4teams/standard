"""Child process of the P1-S02 T05 test: one stream run, so the test can measure its peak RSS.

Usage: python p1_s02_runner.py <binding_id>; the connection URLs come from P1S02_WORK_URL (std_app
on the work database) and P1S02_SRC_URL (the fixture source database).
"""

from __future__ import annotations

import os
import sys

import psycopg

from standard.values.stream import stream_binding

with (
    psycopg.connect(os.environ["P1S02_WORK_URL"], autocommit=True) as work,
    psycopg.connect(os.environ["P1S02_SRC_URL"]) as src,
):
    stream_binding(work, src, int(sys.argv[1]))
