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


def page(body: str, title: str = "SiteDoctor test page", head: str = "") -> bytes:
    """A complete page with no planted page problems; scenarios add exactly one fault on top."""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>' + title + '</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="description" content="A page served by the SiteDoctor test server, with no planted page problems.">'
            + head + '</head><body><h1>' + title + '</h1>' + body + '</body></html>').encode()


LINKS_OK = page('<a href="/secure">a</a> <a href="/about">b</a> <img src="/logo.png" alt="logo">')
LINKS_BROKEN = page('<a href="/secure">ok</a> <a href="/gone">gone</a> '
                    '<link rel="stylesheet" href="/old.css"><a href="https://example.invalid/x">ext</a>'
                    '<a href="#top">anchor</a> <a href="mailto:a@b.c">mail</a>')
NO_SEARCH_BASICS = (b'<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width">'
                    b'</head><body><p>No title, no description, no main heading.</p></body></html>')
ACCESS_FAULTS = page('<img src="/logo.png"><form><input name="q" placeholder="Search"><button>Go</button></form>'
                     '<a href="/secure"><svg aria-hidden="true"></svg></a>')
NOINDEX = page("<p>left over from staging</p>", head='<meta name="robots" content="noindex, nofollow">')
LOGIN = page('<form method="{m}"><label>User <input name="user"></label>'
             '<label>Password <input type="password" name="pw"></label><button>Sign in</button></form>')
HEAVY = page("<p>five render-blocking scripts</p>", head="".join(f'<script src="/js/{i}.js"></script>' for i in range(5)))
JS = {"Content-Type": "application/javascript"}

# path -> (status, headers, body)
ROUTES = {
    "/": (200, {"Content-Type": "text/plain"}, b"ok"),
    "/secure": (200, SECURE, page("fine")),
    "/about": (200, SECURE, page("about")),
    "/logo.png": (200, {"Content-Type": "image/png"}, b"\x89PNG"),
    "/site-ok": (200, SECURE, LINKS_OK),
    "/site-broken-links": (200, SECURE, LINKS_BROKEN),
    "/leaky": (200, {**SECURE, "X-Powered-By": "PHP/7.4.3", "Server": "nginx/1.18.0"}, page("x")),
    "/bare": (200, {"Content-Type": "text/html"}, page("bare")),
    "/old": (301, {"Location": "/"}, b""),
    "/loop-a": (302, {"Location": "/loop-b"}, b""),
    "/loop-b": (302, {"Location": "/loop-a"}, b""),
    "/missing": (404, {}, b"not found"),
    "/to-private": (302, {"Location": "http://127.0.0.1/secure"}, b""),
    "/to-metadata": (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b""),
    "/to-ftp": (302, {"Location": "ftp://example.com/file"}, b""),
    "/hostile": (200, {**SECURE, "Server": 'nginx/1.0 <img src=x onerror="document.title=\'pwned\'">',
                       "X-Powered-By": "PHP/8 | injected\\n# heading"}, page("hostile")),
    "/page-search": (200, SECURE, NO_SEARCH_BASICS),
    "/page-access": (200, SECURE, ACCESS_FAULTS),
    "/page-noindex": (200, SECURE, NOINDEX),
    "/login-get": (200, SECURE, LOGIN.replace(b"{m}", b"get")),
    "/login-post": (200, SECURE, LOGIN.replace(b"{m}", b"post")),
    "/page-heavy": (200, SECURE, HEAVY),
}
for i in range(5):
    ROUTES[f"/js/{i}.js"] = (200, JS, b"void 0;")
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
        if self.path in ("/drip-body", "/drip-headers"):
            return self._drip(self.path == "/drip-headers")
        self._answer(True)

    def _drip(self, in_headers: bool):
        """A hostile/slow server: one byte at a time, forever (ends when the client hangs up)."""
        import time
        try:
            if in_headers:
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Slow: ")
                chunk = b"a"
            else:
                self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 100000\r\n\r\n")
                chunk = b"."
            for _ in range(200):
                self.wfile.write(chunk)
                self.wfile.flush()
                time.sleep(0.2)
        except OSError:
            pass
        self.close_connection = True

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
