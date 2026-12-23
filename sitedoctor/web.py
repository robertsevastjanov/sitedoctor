"""Local web interface: python -m sitedoctor serve  →  http://127.0.0.1:8765

Threat model: the page is only for the person at this computer. Other web pages open in the same browser must
not be able to use SiteDoctor to probe anything.
- Binds to 127.0.0.1 only.
- Host must be 127.0.0.1:<port> or localhost:<port>: defeats DNS rebinding (evil.example resolving to 127.0.0.1).
- The API needs the header X-SiteDoctor: 1 (cross-site pages cannot send it without a CORS preflight, which is
  never approved) and refuses any Origin that is not this page.
- The page never starts a check by itself: an address in ?url= only fills the input field.
- Private, loopback and link-local targets are refused unless started with --allow-private (see safety.py). The
  sample is a server of our own with a rule of its own (see sample.py); no address can be passed to it.
- At most 2 diagnoses at once; idle connections are closed after 15 s; nothing is logged.
- After Cancel, or when the tab is closed, no new connection is made to the site.
- The page runs only its own files (no inline script or style) and builds text nodes, never markup, from
  what a site sends.
This is a design review by the author and an AI reviewer, not a certification.
"""
from __future__ import annotations

import json
import select
import socket
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import parse_qs, urlsplit

from . import advice, report, site
from .checks import Finding
from .cli import iter_diagnose
from .crawl import iter_site
from .links import own_path, try_path
from .safety import LOCAL_ALLOWED, PUBLIC_ONLY, NetworkPolicy, UnsafeTarget
from .sample import NOTE, Sample

STATIC = files("sitedoctor").joinpath("static")
FILES = {path: (STATIC.joinpath(name).read_bytes(), kind) for path, name, kind in (
    ("/", "index.html", "text/html; charset=utf-8"), ("/app.css", "app.css", "text/css; charset=utf-8"),
    ("/app.js", "app.js", "text/javascript; charset=utf-8"), ("/site.js", "site.js", "text/javascript; charset=utf-8"),
    ("/find.js", "find.js", "text/javascript; charset=utf-8"), ("/icon.svg", "icon.svg", "image/svg+xml"),
    ("/dots.svg", "dots.svg", "image/svg+xml"))}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MAX_PARALLEL = 2
MAX_POST = 4_000_000  # bytes: two reports


@dataclass(frozen=True)
class WhileOpen(NetworkPolicy):
    """The given rules, and no new connection once the browser has gone (Cancel, or the tab was closed)."""
    rules: NetworkPolicy = PUBLIC_ONLY
    gone: object = None

    def blocked(self, addresses) -> list[str]:
        return self.rules.blocked(addresses)

    def connect(self, host: str, port: int, timeout: float) -> socket.socket:
        if self.gone():
            raise UnsafeTarget("the check was cancelled")
        return self.rules.connect(host, port, timeout)


def answer(body: dict) -> dict:
    """The texts and files for one report. `earlier` is optional; `sample` marks a run on the sample shop.
    Raises ValueError with a readable sentence."""
    if not isinstance(body, dict):
        raise ValueError("this is not a SiteDoctor JSON report")
    now = report.read_json(body.get("report"))
    now["checked"] = now["checked"] or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    now["note"] = NOTE if body.get("sample") is True else now["note"]
    earlier = report.read_json(body["earlier"]) if body.get("earlier") else None
    if earlier and earlier["note"] == now["note"] == NOTE:
        earlier["target"] = now["target"]  # the same shop: only its port changes when SiteDoctor starts again
    try:
        view = advice.view(now, earlier)
    except (TypeError, AttributeError, KeyError):  # a file edited by hand: right outline, wrong contents
        raise ValueError("this report has been changed and cannot be read") from None
    findings = [Finding(**f) for f in now["findings"]]
    given = now["target"], findings, now["checked"], view["changes"], now["note"]
    return {**view, "report": {**now, "overall": report.overall(findings)},
            "files": {"md": report.to_markdown(*given), "json": report.to_json(*given),
                      "csv": report.to_csv(now["target"], view["rows"], now["checked"])}}


def site_answer(body: dict) -> dict:
    """The same for a whole site: {"site": record, "earlier": record or nothing, "sample": true}."""
    if not isinstance(body, dict):
        raise ValueError("this is not a SiteDoctor site report")
    now = site.read_site(body.get("site"))
    now["checked"] = now["checked"] or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    now["note"] = NOTE if body.get("sample") is True else now["note"]
    earlier = site.read_site(body["earlier"]) if body.get("earlier") else None
    return {**site.view(now, earlier), "record": now}


ANSWERS = {"/api/report": answer, "/api/site-report": site_answer}


def make_handler(port: int, diagnose=None, allow_private: bool = False, sample: Sample | None = None):
    """`diagnose(url, allow_private=…)` replaces the real check in tests."""
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{h}" for h in allowed_hosts}
    slots = threading.BoundedSemaphore(MAX_PARALLEL)
    rules = LOCAL_ALLOWED if allow_private else PUBLIC_ONLY
    sample = sample or Sample()
    page_files = dict(FILES)
    if allow_private:  # the page says which addresses it may check
        page_files["/"] = FILES["/"][0].replace(b"<body>", b'<body data-private="yes">'), FILES["/"][1]

    class Handler(BaseHTTPRequestHandler):
        server_version = "SiteDoctor"
        sys_version = ""
        timeout = 15  # seconds a client may stay silent before the connection is dropped

        def _send(self, status: int, body: bytes, kind: str, **more: str):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            for name, value in more.items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()
            self.wfile.write(body)

        def _plain(self, status: int, text: str):
            self._send(status, text.encode(), "text/plain; charset=utf-8")

        def _json(self, status: int, obj: dict):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _line(self, obj: dict):
            self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
            self.wfile.flush()

        def _refused(self) -> bool:
            """Only the SiteDoctor page itself may use the API."""
            origin = self.headers.get("Origin")
            if self.headers.get("X-SiteDoctor") == "1" and (origin is None or origin in allowed_origins):
                return False
            self._plain(403, "refused: requests must come from the SiteDoctor page itself")
            return True

        def _gone(self) -> bool:
            try:  # the request has been read, so a readable socket without data means the other side has closed it
                ready, _, _ = select.select([self.connection], [], [], 0)
                return bool(ready) and self.connection.recv(1, socket.MSG_PEEK) == b""
            except (OSError, ValueError):
                return True

        def _guarded(self, policy: NetworkPolicy) -> NetworkPolicy:
            return WhileOpen(rules=policy, gone=self._gone)

        def _stream(self, findings, **more: str):
            """One line per finding, as soon as it is known."""
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in more.items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()
            sent = 0
            try:
                for f in findings:
                    self._line(f if isinstance(f, dict) else asdict(f))
                    sent += 1
            except (BrokenPipeError, ConnectionResetError):
                pass  # cancelled
            except Exception as exc:  # before the first line: bad input, refused before any network traffic
                bad_input = isinstance(exc, ValueError) and not sent
                self._line({"check": "input" if bad_input else "internal", "status": "fail", "data": {},
                            "summary": str(exc) if bad_input else f"SiteDoctor could not finish this check ({type(exc).__name__})"})

        def do_GET(self):  # noqa: N802
            if self.headers.get("Host") not in allowed_hosts:
                return self._plain(403, "wrong host")
            path = urlsplit(self.path)
            query = {k: v[0] for k, v in parse_qs(path.query, keep_blank_values=True).items()}
            if path.path in page_files:
                body, kind = page_files[path.path]
                return self._send(200, body, kind, Content_Security_Policy=CSP, Referrer_Policy="no-referrer")
            work = {"/api/diagnose": self._diagnose, "/api/sample": self._sample, "/api/path": self._path,
                    "/api/site": self._site, "/api/sample-site": self._sample_site}.get(path.path)
            if not work:
                return self._plain(404, "not found")
            if self._refused():
                return
            if not slots.acquire(blocking=False):
                return self._plain(429, "busy: two checks are already running")
            try:
                work(query)
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                slots.release()

        def _diagnose(self, query: dict):
            target = query.get("url", "")
            if diagnose:
                return self._stream(diagnose(target, allow_private=allow_private))
            self._stream(iter_diagnose(target, policy=self._guarded(rules)))

        def _site(self, query: dict):
            self._stream(iter_site(query.get("url", ""), policy=self._guarded(rules)))

        def _sample_site(self, query: dict):
            try:
                with sample.serving(query.get("version", "before")) as s:
                    self._stream(iter_site(s.url, context=s.context, policy=self._guarded(s.policy), pause_s=0), X_SiteDoctor_Target=s.url)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})

        def _sample(self, query: dict):
            """Takes a version and a path of the shop, never an address: the sample's rule reaches its own server only."""
            try:
                with sample.serving(query.get("version", "before")) as s:
                    page = s.url.rstrip("/") + own_path(query.get("path") or "/")
                    self._stream(iter_diagnose(page, runs=3, context=s.context, policy=self._guarded(s.policy)),
                                 X_SiteDoctor_Target=page)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})

        def _path(self, query: dict):
            """Really request a proposed address: on the site of `url`, or in the sample when `sample` is given."""
            try:
                if "sample" in query:
                    with sample.serving(query["sample"]) as s:
                        result = try_path(s.url, query.get("path", ""), context=s.context, policy=self._guarded(s.policy))
                else:
                    result = try_path(query.get("url", ""), query.get("path", ""), policy=self._guarded(rules))
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            self._json(200, result)

        def do_POST(self):  # noqa: N802
            if self.headers.get("Host") not in allowed_hosts:
                return self._plain(403, "wrong host")
            work = ANSWERS.get(urlsplit(self.path).path)
            if not work:
                return self._plain(404, "not found")
            if self._refused():
                return
            length = self.headers.get("Content-Length", "")
            if not length.isdigit() or int(length) > MAX_POST:
                return self._json(413, {"error": "the report is too large"})
            try:
                self._json(200, work(json.loads(self.rfile.read(int(length)))))
            except (ValueError, RecursionError) as exc:  # also json.JSONDecodeError and UnicodeDecodeError
                known = type(exc) is ValueError
                self._json(400, {"error": str(exc) if known else "this is not a SiteDoctor JSON report"})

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
