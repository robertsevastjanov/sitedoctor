"""Servers for workflow.cjs, which starts and ends this program: SiteDoctor with its normal rules, SiteDoctor with
--allow-private, and a local site with faults for the second one. Prints one line of JSON with the addresses and with
a report without problems (a real run on the healthy test site). The line "stop" on stdin ends the first SiteDoctor.
"""
import json
import sys
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import servers  # noqa: E402
from sitedoctor.cli import diagnose  # noqa: E402
from sitedoctor.report import to_json  # noqa: E402
from sitedoctor.web import make_handler  # noqa: E402

EVIL = "&lt;img src=x onerror=document.title=1&gt;"
servers.ROUTES.update({
    "/seating": (200, servers.SECURE, servers.page(
        '<a href="/products/alto">View chair</a><a href="/products/alto-chair">Alto chair</a>'
        '<a href="/gone">Old catalogue</a><a href="/about">About</a><img src="/img/none.png" alt="A chair">', title="Seating")),
    "/products/alto-chair": (200, servers.SECURE, servers.page("chair", title="Alto chair")),
    "/hostile-page": (200, {**servers.SECURE, "X-Powered-By": "<img src=x onerror=document.title=2>"}, servers.page(
        f'<a href="/none">{EVIL}</a>', title=EVIL)),
})


class Slow(servers.Handler):
    def do_GET(self):  # noqa: N802
        time.sleep(0.4)
        super().do_GET()


def sitedoctor(allow_private: bool):
    server = ThreadingHTTPServer(("127.0.0.1", 0), None)
    server.daemon_threads = True
    server.RequestHandlerClass = make_handler(server.server_address[1], allow_private=allow_private)
    return servers.serve(server)


def address(server) -> str:
    return f"http://127.0.0.1:{server.server_address[1]}"


def clean_report() -> str:
    key, crt = servers.make_cert(servers.tempdir(), 200)
    good = servers.tls_server(key, crt)
    url = f"https://localhost:{good.server_address[1]}/site-ok"
    return to_json(url, diagnose(url, runs=3, context=servers.trusting(crt), allow_private=True), "2026-12-23 10:00 UTC")


public, local, site = sitedoctor(False), sitedoctor(True), servers.http_server()
slow = servers.serve(servers.QuietServer(("127.0.0.1", 0), Slow))
print(json.dumps({"public": address(public), "local": address(local), "site": address(site), "slow": address(slow),
                  "nobody": f"http://127.0.0.1:{servers.free_port()}", "clean": clean_report()}), flush=True)
for line in sys.stdin:
    if line.strip() == "stop":
        public.shutdown()
        public.server_close()
        print("stopped", flush=True)
