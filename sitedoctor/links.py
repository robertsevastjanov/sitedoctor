"""Broken-link check for one page: same-site links, stylesheets, scripts and images.

External links are not fetched: SiteDoctor only contacts the site it was asked to check.
"""
from __future__ import annotations

import http.client
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit

import time

from . import checks
from .checks import Finding
from .safety import PUBLIC_ONLY, NetworkPolicy

ATTRS = {"a": "href", "link": "href", "script": "src", "img": "src", "iframe": "src", "source": "src"}


class _Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag, attrs):
        want = ATTRS.get(tag)
        for k, v in attrs:
            if k == want and v:
                self.refs.append(v.strip())


def extract_links(html: str, base_url: str) -> tuple[list[str], int]:
    """Return (same-site absolute URLs, number of external links skipped)."""
    p = _Collector()
    p.feed(html)
    base = urlsplit(base_url)
    internal, external, seen = [], 0, set()
    for ref in p.refs:
        if ref.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        url = urldefrag(urljoin(base_url, ref))[0]
        u = urlsplit(url)
        if u.scheme not in ("http", "https"):
            continue
        if (u.hostname, u.port) != (base.hostname, base.port):
            external += 1
            continue
        if url not in seen and url != base_url:
            seen.add(url)
            internal.append(url)
    return internal, external


def check_links(url: str, html: str, limit: int = 40, timeout: float = 5, context=None,
                policy: NetworkPolicy = PUBLIC_ONLY, budget_s: float = 20) -> Finding:
    links, external = extract_links(html, url)
    broken, checked, began = [], 0, time.perf_counter()
    for link in links[:limit]:
        if time.perf_counter() - began > budget_s:
            break
        checked += 1
        try:
            status, _, _ = checks._request(link, timeout, context, policy)
        except (OSError, http.client.HTTPException) as exc:
            broken.append({"url": link, "status": type(exc).__name__})
            continue
        if status >= 400:
            broken.append({"url": link, "status": status})
    data = {"checked": checked, "found": len(links), "external_skipped": external, "broken": broken,
            "stopped_at_time_limit": checked < min(len(links), limit)}
    if broken:
        first = ", ".join(f"{urlsplit(b['url']).path} ({b['status']})" for b in broken[:3])
        return Finding("links", "warn", f"{len(broken)} of {data['checked']} links broken: {first}", data)
    if not links:
        return Finding("links", "info", "no same-site links on this page", data)
    note = f"; {external} external not checked" if external else ""
    return Finding("links", "ok", f"all {data['checked']} same-site links work{note}", data)
