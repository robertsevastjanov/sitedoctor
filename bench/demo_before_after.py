"""Before/after demonstration on a fictional local shop (examples/demo-shop).

    python bench/demo_before_after.py                 # writes examples/demo-shop/report-*.md and .json
    python bench/demo_before_after.py --serve before  # keeps the shop running on http://127.0.0.1:8767/

The first mode serves both versions over HTTPS with a throw-away certificate on the same address, runs the
real checks on each and writes the comparison. Nothing leaves this computer.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import servers  # noqa: E402
from sitedoctor import history, report  # noqa: E402
from sitedoctor.cli import diagnose  # noqa: E402

SHOP = ROOT / "examples" / "demo-shop"
HARDENED = {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "strict-origin-when-cross-origin", "Strict-Transport-Security": "max-age=31536000"}
ABOUT = servers.page("<p>A fictional bakery.</p>", title="About Demo Bakery")
state = {"version": "before"}


class Shop(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        path, v = self.path.split("?")[0], state["version"]
        extra = HARDENED if v == "after" else {"X-Powered-By": "PHP/7.4.3"}
        if path == "/":
            self._send(200, "text/html; charset=utf-8", (SHOP / v / "index.html").read_bytes(), extra)
        elif path in ("/about", "/cart") or (path == "/offer" and v == "after"):
            self._send(200, "text/html; charset=utf-8", ABOUT, extra)
        elif path.startswith("/js/") and path.endswith(".js"):
            self._send(200, "application/javascript", b"void 0;", extra)
        elif path.startswith("/img/") and path.endswith(".png"):
            self._send(200, "image/png", b"\x89PNG", extra)
        else:
            self._send(404, "text/plain", b"not found", extra)

    def _send(self, status, ctype, body, extra):
        self.send_response(status)
        for k, val in {"Content-Type": ctype, **extra}.items():
            self.send_header(k, val)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def write_reports() -> None:
    key, crt = servers.make_cert(servers.tempdir(), 200)
    import ssl
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    srv = servers.QuietServer(("127.0.0.1", 0), Shop)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    servers.serve(srv)
    url = f"https://localhost:{srv.server_address[1]}/"
    earlier = None
    for v in ("before", "after"):
        state["version"] = v
        when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        findings = diagnose(url, runs=3, context=servers.trusting(crt), allow_private=True)
        changes = history.compare(earlier, __import__("json").loads(report.to_json(url, findings, when))) if earlier else None
        js = report.to_json(url, findings, when, changes)
        (SHOP / f"report-{v}.json").write_text(js)
        (SHOP / f"report-{v}.md").write_text(report.to_markdown(url, findings, when, changes))
        earlier = __import__("json").loads(js)
        print(f"{v}: overall {report.overall(findings)}, {len(history.problems(earlier))} problems")
    if changes:
        print(f"fixed {len(changes['fixed'])}, new {len(changes['new'])}, still open {len(changes['open'])}")
    srv.shutdown()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--serve", choices=["before", "after"], help="keep one version running on http://127.0.0.1:8767/")
    a = ap.parse_args()
    if not a.serve:
        return write_reports()
    state["version"] = a.serve
    srv = servers.QuietServer(("127.0.0.1", 8767), Shop)
    print(f"demo shop ({a.serve}) on http://127.0.0.1:8767/ ; check it with: python3 -m sitedoctor serve --allow-private")
    srv.serve_forever()


if __name__ == "__main__":
    main()
