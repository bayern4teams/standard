"""A real, slow HTTP endpoint for P2-S02 T08 (30-phase-2.md): stdlib `http.server`, run by the test
as a subprocess (`python slow_server.py SLEEP_S LOG_FILE`). Every request sleeps SLEEP_S seconds
(longer than the client's read timeout), then `/health` answers 200 and any other path 404. The
chosen port is printed on the first line of stdout; each request path is appended to LOG_FILE.
"""

from __future__ import annotations

import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def _answer(self) -> None:
        with open(sys.argv[2], "a", encoding="utf-8") as log:
            log.write(f"{self.command} {self.path}\n")
        time.sleep(float(sys.argv[1]))
        status = 200 if self.path.endswith("/health") else 404
        try:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except OSError:  # the client gave up first
            pass

    do_GET = do_POST = _answer

    def log_message(self, *args: object) -> None:
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
server.daemon_threads = True
print(server.server_address[1], flush=True)
server.serve_forever()
