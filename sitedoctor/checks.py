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
from urllib.parse import urljoin, urlsplit

import os

ORDER = {"ok": 0, "info": 0, "warn": 1, "fail": 2}


def trust_store() -> str | None:
    """Pick a CA bundle. The python.org macOS build ships without one, which made every site look broken
    (found on the first real run, 2026-12-15). Order: SSL_CERT_FILE, Python's default, certifi, system file."""
    if os.environ.get("SSL_CERT_FILE"):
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


def check_tcp(host: str, port: int, timeout: float = 5) -> Finding:
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError as exc:
        return Finding("tcp", "fail", f"cannot connect to {host}:{port} ({type(exc).__name__})", {"ms": _ms(start)})
    ms = _ms(start)
    return Finding("tcp", "ok", f"connected to {host}:{port} in {ms} ms", {"ms": ms})


def check_tls(host: str, port: int = 443, timeout: float = 5, context: ssl.SSLContext | None = None,
              now: float | None = None, warn_days: int = 30) -> Finding:
    ctx = context or default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                cert, version, cipher = tls.getpeercert(), tls.version(), tls.cipher()[0]
    except ssl.SSLCertVerificationError as exc:
        return Finding("tls", "fail", f"certificate not trusted: {exc.verify_message}")
    except (ssl.SSLError, OSError) as exc:
        return Finding("tls", "fail", f"TLS handshake failed ({type(exc).__name__})")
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


def _request(url: str, timeout: float, context: ssl.SSLContext | None = None) -> tuple[int, dict, bytes]:
    parts = urlsplit(url)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout,
                                           context=context or default_context())
    else:
        conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=timeout)
    try:
        conn.request("GET", path, headers={"User-Agent": "SiteDoctor/0.1", "Accept": "*/*"})
        resp = conn.getresponse()
        body = resp.read(1_000_000)
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, body
    finally:
        conn.close()


def check_http(url: str, max_redirects: int = 5, timeout: float = 10,
               context: ssl.SSLContext | None = None) -> Finding:
    chain, current = [], url
    for _ in range(max_redirects + 1):
        try:
            status, headers, body = _request(current, timeout, context)
        except (OSError, http.client.HTTPException) as exc:
            return Finding("http", "fail", f"request to {current} failed ({type(exc).__name__})", {"chain": chain})
        chain.append({"url": current, "status": status, "location": headers.get("location")})
        if status in (301, 302, 303, 307, 308) and headers.get("location"):
            current = urljoin(current, headers["location"])
            continue
        data = {"chain": chain, "final_url": current, "status": status, "headers": headers}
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
                    context: ssl.SSLContext | None = None) -> Finding:
    """Full GET time (connect + TLS + response) repeated `runs` times; the median resists outliers."""
    samples = []
    for _ in range(runs):
        start = time.perf_counter()
        try:
            _request(url, timeout, context)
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
