"""Local web interface: python -m sitedoctor serve  →  http://127.0.0.1:8765

Security: binds to 127.0.0.1 only. A web page you visit could still try to make your browser call this local
server (and use it to probe your network), so the API (1) accepts only Host 127.0.0.1/localhost on our port,
which defeats DNS rebinding, and (2) requires the header X-SiteDoctor: 1, which a cross-site page cannot send
without a CORS preflight that we never approve.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import parse_qs, urlsplit

from .cli import iter_diagnose

PAGE = files("sitedoctor").joinpath("static/index.html").read_bytes()


def make_handler(port: int, diagnose=iter_diagnose):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "SiteDoctor"
        sys_version = ""

        def _plain(self, status: int, text: str):
            body = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            if self.headers.get("Host") not in allowed_hosts:
                return self._plain(403, "wrong host")
            path = urlsplit(self.path)
            if path.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "frame-ancestors 'none'")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Length", str(len(PAGE)))
                self.end_headers()
                self.wfile.write(PAGE)
                return
            if path.path == "/api/diagnose":
                if self.headers.get("X-SiteDoctor") != "1":
                    return self._plain(403, "missing X-SiteDoctor header")
                target = (parse_qs(path.query).get("url") or [""])[0].strip()
                if not target or len(target) > 2000 or any(c.isspace() for c in target):
                    return self._plain(400, "give one web address")
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    for f in diagnose(target):  # one JSON line per finding, sent the moment it is known
                        self.wfile.write((json.dumps(asdict(f), ensure_ascii=False) + "\n").encode())
                        self.wfile.flush()
                except (ValueError, TypeError) as exc:
                    line = {"check": "input", "status": "fail", "summary": f"not a usable address ({exc})", "data": {}}
                    self.wfile.write((json.dumps(line) + "\n").encode())
                except BrokenPipeError:
                    pass
                return
            self._plain(404, "not found")

        def log_message(self, fmt, *args):
            pass  # addresses checked stay on this machine, not even in a log

    return Handler


def serve(port: int = 8765) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(port))
    print(f"SiteDoctor on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
