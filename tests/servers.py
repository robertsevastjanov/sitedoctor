"""Local HTTP/HTTPS servers with known faults. Used by the tests and by bench/benchmark.py."""
import shutil
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SECURE = {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
          "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
          "Strict-Transport-Security": "max-age=31536000", "Content-Type": "text/html; charset=utf-8"}

LINKS_OK = b'<html><body><a href="/secure">a</a> <a href="/about">b</a> <img src="/logo.png"></body></html>'
LINKS_BROKEN = (b'<html><body><a href="/secure">ok</a> <a href="/gone">gone</a> '
                b'<link rel="stylesheet" href="/old.css"><a href="https://example.invalid/x">ext</a>'
                b'<a href="#top">anchor</a> <a href="mailto:a@b.c">mail</a></body></html>')

# path -> (status, headers, body)
ROUTES = {
    "/": (200, {"Content-Type": "text/plain"}, b"ok"),
    "/secure": (200, SECURE, b"<html><body>fine</body></html>"),
    "/about": (200, SECURE, b"<html><body>about</body></html>"),
    "/logo.png": (200, {"Content-Type": "image/png"}, b"\x89PNG"),
    "/site-ok": (200, SECURE, LINKS_OK),
    "/site-broken-links": (200, SECURE, LINKS_BROKEN),
    "/leaky": (200, {**SECURE, "X-Powered-By": "PHP/7.4.3", "Server": "nginx/1.18.0"}, b"x"),
    "/bare": (200, {"Content-Type": "text/html"}, b"<html></html>"),
    "/old": (301, {"Location": "/"}, b""),
    "/loop-a": (302, {"Location": "/loop-b"}, b""),
    "/loop-b": (302, {"Location": "/loop-a"}, b""),
    "/missing": (404, {}, b"not found"),
}
for i in range(8):
    ROUTES[f"/hop{i}"] = (302, {"Location": f"/hop{i + 1}"}, b"")


class Handler(BaseHTTPRequestHandler):
    def _answer(self, body_too: bool):
        status, headers, body = ROUTES.get(self.path.split("?")[0], (404, {}, b"not found"))
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body_too:
            self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        self._answer(True)

    def do_HEAD(self):  # noqa: N802
        self._answer(False)

    def log_message(self, *args):
        pass


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # rejected TLS handshakes are expected in the "untrusted" cases


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def http_server():
    return serve(QuietServer(("127.0.0.1", 0), Handler))


def make_cert(directory: Path, days: int):
    if not shutil.which("openssl"):
        raise RuntimeError("openssl not installed")
    key, crt = directory / f"key{days}.pem", directory / f"cert{days}.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", crt,
                    "-days", str(days), "-subj", "/CN=localhost/O=SiteDoctor Test",
                    "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
    return key, crt


def tls_server(key, crt):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    server = QuietServer(("127.0.0.1", 0), Handler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    return serve(server)


def trusting(crt):
    return ssl.create_default_context(cafile=str(crt))


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tempdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="sitedoctor-"))
