"""Network checks, one function per layer: DNS → TCP → TLS → HTTP → latency.

Each check returns a Finding and never raises for a broken site: a broken site is a result.
"""
from __future__ import annotations

import http.client
import socket
import ssl
import statistics
import time
from dataclasses import dataclass, field
from urllib.parse import quote, urljoin, urlsplit

from . import __version__
from .safety import PUBLIC_ONLY, NetworkPolicy, UnsafeTarget

import os
import threading

ORDER = {"ok": 0, "info": 0, "warn": 1, "fail": 2}


def trust_store() -> str | None:
    """Pick a CA bundle. The python.org macOS build ships without one, which made every site look broken
    (found on the first real run, 2026-12-15). Order: SSL_CERT_FILE, Python's default, certifi, system file."""
    if os.environ.get("SSL_CERT_FILE") and os.path.exists(os.environ["SSL_CERT_FILE"]):
        return os.environ["SSL_CERT_FILE"]
    paths = ssl.get_default_verify_paths()
    if paths.cafile and os.path.exists(paths.cafile):
        return paths.cafile
    try:
        import certifi  # optional
        return certifi.where()
    except ImportError:
        pass
    for candidate in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
        if os.path.exists(candidate):
            return candidate
    return None


def default_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=trust_store())


@dataclass
class Finding:
    check: str
    status: str  # ok | info | warn | fail
    summary: str
    data: dict = field(default_factory=dict)


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


def check_dns(host: str, resolver=socket.getaddrinfo) -> Finding:
    start = time.perf_counter()
    try:
        infos = resolver(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        return Finding("dns", "fail", f"{host} does not resolve ({exc.strerror})", {"ms": _ms(start)})
    v4 = sorted({i[4][0] for i in infos if i[0] == socket.AF_INET})
    v6 = sorted({i[4][0] for i in infos if i[0] == socket.AF_INET6})
    return Finding("dns", "ok", f"{host} → {', '.join(v4 + v6)}", {"ipv4": v4, "ipv6": v6, "ms": _ms(start)})


def check_tcp(host: str, port: int, timeout: float = 5, policy: NetworkPolicy = PUBLIC_ONLY) -> Finding:
    start = time.perf_counter()
    try:
        with policy.connect(host, port, timeout):
            pass
    except UnsafeTarget as exc:
        return Finding("tcp", "fail", f"not contacted: {exc}", {"blocked": True})
    except OSError as exc:
        return Finding("tcp", "fail", f"cannot connect to {host}:{port} ({type(exc).__name__})",
                       {"ms": _ms(start), "error": type(exc).__name__})
    ms = _ms(start)
    return Finding("tcp", "ok", f"connected to {host}:{port} in {ms} ms", {"ms": ms})


def check_tls(host: str, port: int = 443, timeout: float = 5, context: ssl.SSLContext | None = None,
              now: float | None = None, warn_days: int = 30, policy: NetworkPolicy = PUBLIC_ONLY) -> Finding:
    try:
        ctx = context or default_context()
        with policy.connect(host, port, timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                cert, version, cipher = tls.getpeercert(), tls.version(), tls.cipher()[0]
    except ssl.SSLCertVerificationError as exc:
        return Finding("tls", "fail", f"certificate not trusted: {exc.verify_message}", {"error": type(exc).__name__})
    except UnsafeTarget as exc:
        return Finding("tls", "fail", f"not contacted: {exc}", {"blocked": True})
    except (ssl.SSLError, OSError) as exc:
        return Finding("tls", "fail", f"TLS handshake failed ({type(exc).__name__})", {"error": type(exc).__name__})
    days_left = int((ssl.cert_time_to_seconds(cert["notAfter"]) - (now or time.time())) // 86400)
    issuer = dict(x[0] for x in cert["issuer"])
    names = [v for k, v in cert.get("subjectAltName", ()) if k == "DNS"]
    data = {"version": version, "cipher": cipher, "days_left": days_left, "not_after": cert["notAfter"],
            "issuer": issuer.get("organizationName") or issuer.get("commonName"), "names": names}
    if days_left < 0:
        return Finding("tls", "fail", f"certificate expired {-days_left} days ago", data)
    if days_left < warn_days:
        return Finding("tls", "warn", f"certificate expires in {days_left} days", data)
    if version in ("TLSv1", "TLSv1.1"):
        return Finding("tls", "warn", f"old protocol {version}", data)
    return Finding("tls", "ok", f"{version}, issuer {data['issuer']}, expires in {days_left} days", data)


MAX_BODY = 1_000_000  # bytes read from any response; the rest is ignored


class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host, port, policy, timeout):
        super().__init__(host, port, timeout=timeout)
        self._policy = policy

    def connect(self):
        self.sock = self._policy.connect(self.host, self.port, self.timeout)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, port, policy, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self._policy, self._ctx = policy, context

    def connect(self):
        sock = self._policy.connect(self.host, self.port, self.timeout)
        self.sock = self._ctx.wrap_socket(sock, server_hostname=self.host)


def _request(url: str, timeout: float, context: ssl.SSLContext | None = None,
             policy: NetworkPolicy = PUBLIC_ONLY, limit: int | None = None) -> tuple[int, dict, bytes]:
    """One GET, connected only to addresses the policy approved. `timeout` is a wall-clock limit for the whole
    request: a server that answers one byte at a time is cut off (security review 2026-12-16 measured 241 s
    for a single diagnosis without it). Raises OSError / HTTPException on failure."""
    parts = urlsplit(url)
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise UnsafeTarget(f"refused address with an invalid port: {url[:200]!r}") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
        raise UnsafeTarget(f"refused address {url[:200]!r} (only plain http/https, no user name)")
    # Browsers percent-encode spaces and letters such as "ē"; http.client refuses them. "%" stays as it is.
    path = quote((parts.path or "/") + (f"?{parts.query}" if parts.query else ""), safe="/%:=&?~#+!$,;'@()*[]|")
    if parts.scheme == "https":
        conn = _PinnedHTTPS(parts.hostname, port, policy, timeout, context or default_context())
    else:
        conn = _PinnedHTTP(parts.hostname, port, policy, timeout)
    expired = threading.Event()

    def cut_off():
        expired.set()
        if conn.sock is not None:
            try:
                conn.sock.shutdown(socket.SHUT_RDWR)  # wakes a blocked read on Linux and macOS
            except OSError:
                pass

    timer = threading.Timer(timeout, cut_off)
    timer.daemon = True
    timer.start()
    try:
        conn.request("GET", path, headers={"User-Agent": f"SiteDoctor/{__version__}", "Accept": "*/*"})
        resp = conn.getresponse()
        body = resp.read(MAX_BODY if limit is None else limit)
        if expired.is_set():
            raise TimeoutError(f"no complete answer within {timeout:g} s")
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, body
    except (OSError, http.client.HTTPException):
        if expired.is_set():
            raise TimeoutError(f"no complete answer within {timeout:g} s") from None
        raise
    finally:
        timer.cancel()
        conn.close()


def _redact(headers: dict) -> dict:
    """Cookies set by the site are not copied into reports (they can be session secrets)."""
    out = dict(headers)
    if "set-cookie" in out:
        out["set-cookie"] = "[hidden by SiteDoctor]"
    return out


def check_http(url: str, max_redirects: int = 5, timeout: float = 10,
               context: ssl.SSLContext | None = None, policy: NetworkPolicy = PUBLIC_ONLY) -> Finding:
    chain, current = [], url
    for _ in range(max_redirects + 1):
        try:
            status, headers, body = _request(current, timeout, context, policy)
        except UnsafeTarget as exc:
            where = "redirect blocked" if chain else "not contacted"
            return Finding("http", "fail", f"{where}: {exc}", {"chain": chain, "blocked": True})
        except (OSError, http.client.HTTPException) as exc:
            return Finding("http", "fail", f"request to {current} failed ({type(exc).__name__})",
                           {"chain": chain, "error": type(exc).__name__})
        chain.append({"url": current, "status": status, "location": headers.get("location")})
        if status in (301, 302, 303, 307, 308) and headers.get("location"):
            try:
                current = urljoin(current, headers["location"])
                urlsplit(current)
            except ValueError:  # such as "http://[": the site is broken, not the check
                return Finding("http", "fail", f"{current} redirects to an address that cannot be read",
                               {"chain": chain, "error": "BadLocation"})
            continue
        data = {"chain": chain, "final_url": current, "status": status, "headers": _redact(headers)}
        if "html" in headers.get("content-type", ""):
            data["_html"] = body.decode("utf-8", "replace")  # private: used by the link check, not reported
        if status >= 400:
            return Finding("http", "fail", f"{current} answered {status}", data)
        if urlsplit(url).scheme == "http" and urlsplit(current).scheme != "https":
            return Finding("http", "warn", f"{status}, but plain HTTP is not redirected to HTTPS", data)
        hops = f" after {len(chain) - 1} redirect(s)" if len(chain) > 1 else ""
        return Finding("http", "ok", f"{status}{hops}", data)
    return Finding("http", "fail", f"more than {max_redirects} redirects", {"chain": chain})


def measure_latency(url: str, runs: int = 7, timeout: float = 10, slow_ms: int = 1000,
                    context: ssl.SSLContext | None = None, policy: NetworkPolicy = PUBLIC_ONLY,
                    budget_s: float = 30) -> Finding:
    """Full GET time (connect + TLS + response) repeated `runs` times; the median resists outliers.
    Stops early after `budget_s` seconds so a slow site cannot hold the tool for minutes."""
    samples, began = [], time.perf_counter()
    for _ in range(runs):
        if time.perf_counter() - began > budget_s:
            break
        start = time.perf_counter()
        try:
            _request(url, timeout, context, policy)
        except (OSError, http.client.HTTPException):
            continue
        samples.append(_ms(start))
    if not samples:
        return Finding("latency", "fail", "no successful request")
    med = round(statistics.median(samples))
    data = {"runs": runs, "ok_runs": len(samples), "median_ms": med, "min_ms": min(samples), "max_ms": max(samples)}
    status = "warn" if med > slow_ms or len(samples) < runs else "ok"
    return Finding("latency", status, f"median {med} ms over {len(samples)}/{runs} runs "
                                      f"(min {min(samples)}, max {max(samples)})", data)
