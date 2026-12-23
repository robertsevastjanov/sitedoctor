"""The sample behind "Try sample": a fictional shop with planted problems, served by this computer to itself.

It needs no internet. The pages are in examples/demo-shop, "before" and "after" the repair, and both are served at
the same address, as on a real site. HTTPS uses a throw-away certificate made by openssl; without openssl the shop
runs over plain HTTP. The server starts with the first sample and ends with SiteDoctor.

The sample has its own network rule, which reaches this one server and nothing else. The refusal of private addresses
for everything a person types stays as it is: typing the sample's address by hand is refused.
"""
from __future__ import annotations

import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from pathlib import Path

from . import shop
from .safety import NetworkPolicy, UnsafeTarget

SHOP = Path(__file__).resolve().parent.parent / "examples" / "demo-shop"
VERSIONS = ("before", "after")
NOTE = "Sample data: Demo Bakery, a fictional shop that SiteDoctor runs on this computer."
HARDENED = {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "strict-origin-when-cross-origin", "Strict-Transport-Security": "max-age=31536000"}


class ShopHandler(BaseHTTPRequestHandler):
    timeout = 10

    def do_GET(self):  # noqa: N802
        path, version = self.path.split("?")[0], self.server.version
        self.server.requests += 1
        if path == "/":
            self._send(200, "text/html; charset=utf-8", (SHOP / version / "index.html").read_bytes())
        elif path in self.server.pages(version):
            status, kind, body = self.server.pages(version)[path]
            if status in (301, 302):
                self._send(status, "text/plain", body, Location=kind)
            else:
                self._send(status, kind, body)
        elif path.startswith("/js/") and path.endswith(".js"):
            self._send(200, "application/javascript", b"void 0;")
        elif path.startswith("/img/") and path.endswith(".png"):
            self._send(200, "image/png", b"\x89PNG")
        else:
            self._send(404, "text/plain", b"not found")

    def _send(self, status: int, kind: str, body: bytes, **more: str):
        extra = HARDENED if self.server.version == "after" else {"X-Powered-By": "PHP/7.4.3"}
        self.send_response(status)
        for name, value in {"Content-Type": kind, **extra, **more, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Shop(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address=("127.0.0.1", 0), version: str = "before"):
        super().__init__(address, ShopHandler)
        self.version, self.requests, self.origin, self._pages = version, 0, f"http://localhost:{self.server_address[1]}", {}

    def pages(self, version: str) -> dict:
        if (version, self.origin) not in self._pages:
            self._pages[version, self.origin] = shop.pages(version, self.origin)
        return self._pages[version, self.origin]

    def handle_error(self, request, client_address):
        pass  # a connection that ends without a request is normal here: the check of the connection does just that


@dataclass(frozen=True)
class OneServer(NetworkPolicy):
    """Reaches one port of this computer. Not the internet, not the local network, not another local program."""
    port: int = 0

    def blocked(self, addresses) -> list[str]:
        return [a for a in addresses if not ip_address(a.split("%", 1)[0]).is_loopback]

    def connect(self, host: str, port: int, timeout: float) -> socket.socket:
        if host != "localhost" or port != self.port:
            raise UnsafeTarget(f"the sample contacts only its own server, not {host}:{port}")
        return socket.create_connection(("127.0.0.1", port), timeout=timeout)


def make_certificate() -> tuple[ssl.SSLContext, ssl.SSLContext] | None:
    """(for the server, for the client that trusts only this server); None without a working openssl. The key is
    removed from the disk as soon as it is loaded."""
    if not shutil.which("openssl"):
        return None
    folder = Path(tempfile.mkdtemp(prefix="sitedoctor-sample-"))
    try:
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", folder / "key.pem",
                        "-out", folder / "cert.pem", "-days", "200", "-subj", "/CN=localhost/O=Demo Bakery sample",
                        "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True, timeout=30)
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(folder / "cert.pem", folder / "key.pem")
        return server, ssl.create_default_context(cafile=str(folder / "cert.pem"))
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class Sample:
    """Starts the shop when it is first needed and serves one version at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self.shop: Shop | None = None
        self.url = ""
        self.context: ssl.SSLContext | None = None
        self.policy = OneServer()

    def _start(self):
        if self.shop:
            return
        server, certificate = Shop(), make_certificate()
        if certificate:
            server_side, self.context = certificate
            # the handshake belongs to the thread of the connection: a silent client must not stop the others
            server.socket = server_side.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        port = server.server_address[1]
        self.url, self.policy = f"{'https' if certificate else 'http'}://localhost:{port}/", OneServer(port=port)
        server.origin = self.url.rstrip("/")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.shop = server

    @contextmanager
    def serving(self, version: str):
        """Both versions share one address, so a run holds the shop until it has finished."""
        if version not in VERSIONS:
            raise ValueError("the sample has two versions: before and after")
        with self._lock:
            self._start()
            self.shop.version = version
            yield self

    def stop(self):
        if self.shop:
            self.shop.shutdown()
            self.shop.server_close()
            self.shop = None
