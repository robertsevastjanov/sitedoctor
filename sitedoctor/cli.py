"""python -m sitedoctor https://example.com [--runs 7] [--md report.md] [--json r.json] [--csv problems.csv]
                                          [--prom r.prom] [--compare earlier.json]
python -m sitedoctor site https://example.com [--pages 50] [--md site.md] [--json site.json] [--csv places.csv]
                                              [--pages-csv pages.csv] [--sitemap sitemap.xml] [--compare earlier.json]

Exit code: 0 all fine, 1 warnings, 2 failures (usable from cron, CI or a monitoring script).
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import advice, checks, history, report, site
from .crawl import MAX_PAGES, iter_site
from .headers import analyse_headers
from .links import check_links
from .page import analyse_page
from .safety import LOCAL_ALLOWED, PUBLIC_ONLY, NetworkPolicy, normalise_url


def iter_diagnose(url: str, runs: int = 7, context=None, allow_private: bool = False, policy: NetworkPolicy | None = None):
    """Yield findings layer by layer, as soon as each is known (the web UI streams them).
    `policy` replaces the choice made by `allow_private` (the web page adds Cancel, the sample its own server).
    Raises ValueError for unusable input before any network traffic."""
    url = normalise_url(url)
    policy = policy or (LOCAL_ALLOWED if allow_private else PUBLIC_ONLY)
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
        yield from analyse_page(html, http_f.data["final_url"])  # no extra requests: the page is already here
        yield check_links(http_f.data["final_url"], html, context=context, policy=policy)
    if runs:
        yield checks.measure_latency(http_f.data.get("final_url", url), runs=runs, context=context, policy=policy)


def diagnose(url: str, runs: int = 7, context=None, allow_private: bool = False) -> list[checks.Finding]:
    return list(iter_diagnose(url, runs, context, allow_private))


def site_main(argv: list[str]) -> int:
    import sys
    ap = argparse.ArgumentParser(prog="sitedoctor site", description="Read a whole site and name what is broken where.")
    ap.add_argument("url")
    ap.add_argument("--pages", type=int, default=MAX_PAGES, help=f"pages to read, 1 to 500 (default {MAX_PAGES})")
    ap.add_argument("--allow-private", action="store_true", help="also read servers on private, loopback or link-local addresses")
    for name, text in (("--md", "the report"), ("--json", "the record, to compare with later"), ("--csv", "one line per place to repair"),
                       ("--pages-csv", "one line per page"), ("--sitemap", "a sitemap of the pages read")):
        ap.add_argument(name, help=text)
    ap.add_argument("--compare", metavar="EARLIER.json", help="say what changed since an earlier --json record")
    args = ap.parse_args(argv)
    try:
        earlier = site.read_site(json.loads(Path(args.compare).read_text())) if args.compare else None
        pages = min(max(args.pages, 1), 500)
        *_, last = iter_site(args.url, policy=LOCAL_ALLOWED if args.allow_private else PUBLIC_ONLY, pages=pages,
                             requests=max(200, pages * 4), budget_s=max(90, pages * 2))
    except (OSError, ValueError) as exc:
        print(f"sitedoctor: {report.plain(exc)}", file=sys.stderr)
        return 2
    if "site" not in last:
        print("sitedoctor: the site gave no page that can be read", file=sys.stderr)
        return 2
    record = {**last["site"], "checked": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "note": ""}
    v = site.view(record, earlier)
    print(v["files"]["md"])
    for path, kind in ((args.md, "md"), (args.json, "json"), (args.csv, "csv"), (args.pages_csv, "pages"), (args.sitemap, "xml")):
        if path:
            Path(path).write_text(v["files"][kind], encoding="utf-8-sig" if kind in ("csv", "pages") else "utf-8", newline="")
    return max((checks.ORDER.get(g["status"], 0) for g in v["groups"]), default=0)


def main(argv: list[str] | None = None) -> int:
    import sys
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["site"]:
        return site_main(argv[1:])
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
    ap.add_argument("--csv", help="the problems only, one line each, with what to change")
    ap.add_argument("--compare", metavar="EARLIER.json", help="show what changed since an earlier --json report")
    args = ap.parse_args(argv)
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    earlier = None
    if args.compare:  # read before any network traffic, so a wrong path fails at once
        try:
            earlier = json.loads(Path(args.compare).read_text())
        except (OSError, ValueError) as exc:
            print(f"sitedoctor: cannot read {args.compare}: {report.plain(exc)}", file=sys.stderr)
            return 2
    try:
        findings = diagnose(args.url, args.runs, allow_private=args.allow_private)
        changes = history.compare(earlier, json.loads(report.to_json(args.url, findings, when))) if args.compare else None
    except ValueError as exc:
        print(f"sitedoctor: {report.plain(exc)}", file=sys.stderr)
        return 2
    md = report.to_markdown(args.url, findings, when, changes)
    print(md)
    if args.md:
        Path(args.md).write_text(md)
    if args.json:
        Path(args.json).write_text(report.to_json(args.url, findings, when, changes))
    if args.csv:
        problems = advice.rows(json.loads(report.to_json(args.url, findings, when)))
        Path(args.csv).write_text(report.to_csv(args.url, problems, when), encoding="utf-8-sig", newline="")
    if args.prom:
        Path(args.prom).write_text(report.to_prometheus(args.url, findings))
    return report.exit_code(findings)
