"""python -m sitedoctor https://example.com [--runs 7] [--md report.md] [--json r.json] [--prom r.prom]

Exit code: 0 all fine, 1 warnings, 2 failures (usable from cron, CI or a monitoring script).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import checks, report
from .headers import analyse_headers
from .links import check_links
from .safety import LOCAL_ALLOWED, PUBLIC_ONLY, normalise_url


def iter_diagnose(url: str, runs: int = 7, context=None, allow_private: bool = False):
    """Yield findings layer by layer, as soon as each is known (the web UI streams them).
    Raises ValueError for unusable input before any network traffic."""
    url = normalise_url(url)
    policy = LOCAL_ALLOWED if allow_private else PUBLIC_ONLY
    parts = urlsplit(url)
    host, https = parts.hostname, parts.scheme == "https"
    port = parts.port or (443 if https else 80)
    dns = checks.check_dns(host)
    yield dns
    if dns.status == "fail":
        return  # nothing below DNS can work
    blocked = policy.blocked(dns.data["ipv4"] + dns.data["ipv6"])
    if blocked:
        yield checks.Finding("target", "fail", f"not checked: {host} points to a private or local address "
                             f"({blocked[0]}). Use --allow-private to check servers on your own network.",
                             {"blocked": blocked})
        return
    tcp = checks.check_tcp(host, port, policy=policy)
    yield tcp
    if tcp.status == "fail":
        return
    if https:
        yield checks.check_tls(host, port, context=context, policy=policy)
    http_f = checks.check_http(url, context=context, policy=policy)
    html = http_f.data.pop("_html", None)  # before yielding: the page body is never reported
    yield http_f
    if http_f.status == "fail":
        return  # root cause found; headers of an error page would only bury it (benchmark 2026-12-16)
    yield from analyse_headers(http_f.data["headers"], urlsplit(http_f.data["final_url"]).scheme == "https")
    if html is not None:
        yield check_links(http_f.data["final_url"], html, context=context, policy=policy)
    if runs:
        yield checks.measure_latency(http_f.data.get("final_url", url), runs=runs, context=context, policy=policy)


def diagnose(url: str, runs: int = 7, context=None, allow_private: bool = False) -> list[checks.Finding]:
    return list(iter_diagnose(url, runs, context, allow_private))


def main(argv: list[str] | None = None) -> int:
    import sys
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["serve"]:
        sp = argparse.ArgumentParser(prog="sitedoctor serve", description="Local web page on 127.0.0.1.")
        sp.add_argument("port", nargs="?", type=int, default=8765)
        sp.add_argument("--allow-private", action="store_true",
                        help="also check servers on private, loopback or link-local addresses")
        a = sp.parse_args(argv[1:])
        from .web import serve
        serve(a.port, allow_private=a.allow_private)
        return 0
    ap = argparse.ArgumentParser(prog="sitedoctor", description="Diagnose a website layer by layer.")
    ap.add_argument("url")
    ap.add_argument("--runs", type=int, default=7, help="latency samples (0 = skip)")
    ap.add_argument("--allow-private", action="store_true",
                    help="also check servers on private, loopback or link-local addresses")
    ap.add_argument("--md"), ap.add_argument("--json"), ap.add_argument("--prom")
    args = ap.parse_args(argv)
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    try:
        findings = diagnose(args.url, args.runs, allow_private=args.allow_private)
    except ValueError as exc:
        print(f"sitedoctor: {exc}", file=sys.stderr)
        return 2
    md = report.to_markdown(args.url, findings, when)
    print(md)
    if args.md:
        Path(args.md).write_text(md)
    if args.json:
        Path(args.json).write_text(report.to_json(args.url, findings, when))
    if args.prom:
        Path(args.prom).write_text(report.to_prometheus(args.url, findings))
    return report.exit_code(findings)
