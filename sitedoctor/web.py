"""Local web interface: python -m sitedoctor serve  →  http://127.0.0.1:8765

Threat model: the page is only for the person at this computer. Other web pages open in the same browser must
not be able to use SiteDoctor to probe anything.
- Binds to 127.0.0.1 only.
- Host must be 127.0.0.1:<port> or localhost:<port>: defeats DNS rebinding (evil.example resolving to 127.0.0.1).
- The API needs the header X-SiteDoctor: 1 (cross-site pages cannot send it without a CORS preflight, which is
  never approved) and refuses any Origin that is not this page.
- The page never starts a check by itself: an address in ?url= only fills the input field.
- Private, loopback and link-local targets are refused unless started with --allow-private (see safety.py).
- At most 2 diagnoses at once; idle connections are closed after 15 s; nothing is logged.
This is a design review by the author and an AI reviewer, not a certification.
"""
from __future__ import annotations

import json
import threading
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import parse_qs, urlsplit

from .cli import iter_diagnose

PAGE = files("sitedoctor").joinpath("static/index.html").read_bytes()
MAX_PARALLEL = 2


def make_handler(port: int, diagnose=iter_diagnose, allow_private: bool = False):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{h}" for h in allowed_hosts}
    slots = threading.BoundedSemaphore(MAX_PARALLEL)

    class Handler(BaseHTTPRequestHandler):
        server_version = "SiteDoctor"
        sys_version = ""
        timeout = 15  # seconds a client may stay silent before the connection is dropped

        def _plain(self, status: int, text: str):
            body = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _line(self, obj: dict):
            self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
            self.wfile.flush()

        def do_GET(self):  # noqa: N802
            if self.headers.get("Host") not in allowed_hosts:
                return self._plain(403, "wrong host")
            path = urlsplit(self.path)
            if path.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; "
                                 "frame-ancestors 'none'")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(PAGE)))
                self.end_headers()
                self.wfile.write(PAGE)
                return
            if path.path == "/api/diagnose":
                origin = self.headers.get("Origin")
                if self.headers.get("X-SiteDoctor") != "1" or (origin is not None and origin not in allowed_origins):
                    return self._plain(403, "refused: requests must come from the SiteDoctor page itself")
                target = (parse_qs(path.query).get("url") or [""])[0]
                if not slots.acquire(blocking=False):
                    return self._plain(429, "busy: two checks are already running")
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    try:
                        for f in diagnose(target, allow_private=allow_private):  # one line per finding, as known
                            self._line(asdict(f))
                    except ValueError as exc:  # bad input: raised before any network traffic
                        self._line({"check": "input", "status": "fail", "summary": str(exc), "data": {}})
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    slots.release()
                return
            self._plain(404, "not found")

        def log_message(self, fmt, *args):
            pass  # addresses checked stay on this machine, not even in a log

    return Handler


def serve(port: int = 8765, allow_private: bool = False) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(port, allow_private=allow_private))
    server.daemon_threads = True
    note = " (private addresses allowed)" if allow_private else ""
    print(f"SiteDoctor on http://127.0.0.1:{port}{note}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
