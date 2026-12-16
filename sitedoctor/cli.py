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


def iter_diagnose(url: str, runs: int = 7, context=None):
    """Yield findings layer by layer, as soon as each is known (the web UI streams them)."""
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    host, https = parts.hostname, parts.scheme == "https"
    port = parts.port or (443 if https else 80)
    dns = checks.check_dns(host)
    yield dns
    if dns.status == "fail":
        return  # nothing below DNS can work
    tcp = checks.check_tcp(host, port)
    yield tcp
    if tcp.status == "fail":
        return
    if https:
        yield checks.check_tls(host, port, context=context)
    http_f = checks.check_http(url, context=context)
    html = http_f.data.pop("_html", None)  # before yielding: the page body is never reported
    yield http_f
    if http_f.status == "fail":
        return  # root cause found; headers of an error page would only bury it (benchmark 2026-12-16)
    yield from analyse_headers(http_f.data["headers"], urlsplit(http_f.data["final_url"]).scheme == "https")
    if html is not None:
        yield check_links(http_f.data["final_url"], html, context=context)
    if runs:
        yield checks.measure_latency(http_f.data.get("final_url", url), runs=runs, context=context)


def diagnose(url: str, runs: int = 7, context=None) -> list[checks.Finding]:
    return list(iter_diagnose(url, runs, context))


def main(argv: list[str] | None = None) -> int:
    import sys
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["serve"]:
        from .web import serve
        serve(int(argv[1]) if len(argv) > 1 else 8765)
        return 0
    ap = argparse.ArgumentParser(prog="sitedoctor", description="Diagnose a website layer by layer.")
    ap.add_argument("url")
    ap.add_argument("--runs", type=int, default=7, help="latency samples (0 = skip)")
    ap.add_argument("--md"), ap.add_argument("--json"), ap.add_argument("--prom")
    args = ap.parse_args(argv)
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    findings = diagnose(args.url, args.runs)
    md = report.to_markdown(args.url, findings, when)
    print(md)
    if args.md:
        Path(args.md).write_text(md)
    if args.json:
        Path(args.json).write_text(report.to_json(args.url, findings, when))
    if args.prom:
        Path(args.prom).write_text(report.to_prometheus(args.url, findings))
    return report.exit_code(findings)
