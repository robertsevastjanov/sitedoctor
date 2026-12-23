"""Broken-link check for one page: same-site links, stylesheets, scripts and images.

External links are not fetched: SiteDoctor only contacts the site it was asked to check.
"""
from __future__ import annotations

import http.client
import time
from difflib import SequenceMatcher
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit

from . import checks
from .checks import Finding
from .page import page_title
from .safety import MAX_URL, PUBLIC_ONLY, NetworkPolicy, normalise_url

ATTRS = {"a": "href", "link": "href", "script": "src", "img": "src", "iframe": "src", "source": "src"}
MAX_TEXT = 200
COMPARED = 200  # characters of an address compared
ALIKE = 0.6  # below this two addresses are too different for a proposal


class _Collector(HTMLParser):
    """Every reference in page order: the tag, the address as written and, for a link, the text people click."""

    def __init__(self):
        super().__init__()
        self.refs: list[dict] = []
        self._link: dict | None = None  # the <a> being read; links do not nest

    def handle_starttag(self, tag, attrs):
        want = ATTRS.get(tag)
        if tag == "a":
            self._link = None
        for k, v in attrs:
            if k == want and v:
                self.refs.append({"tag": tag, "ref": v.strip(), "text": ""})
                if tag == "a":
                    self._link = self.refs[-1]
            elif k == "alt" and v and tag == "img":
                self.handle_data(f" {v} ")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "a":
            self._link = None

    def handle_data(self, data):
        if self._link is not None and len(self._link["text"]) < MAX_TEXT:
            self._link["text"] += data[:MAX_TEXT]


def page_links(html: str, base_url: str) -> tuple[list[dict], int, int]:
    """Same-site references ({url, tag, ref, text}, each address once), then how many were skipped: links to other
    sites, and addresses that cannot be read at all (such as "http://[")."""
    p = _Collector()
    p.feed(html)
    base = urlsplit(base_url)
    internal, external, unreadable, seen = [], 0, 0, set()
    for item in p.refs:
        ref = item["ref"]
        if ref.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        if len(ref) > MAX_URL:
            unreadable += 1
            continue
        try:
            url = urldefrag(urljoin(base_url, ref))[0]
            u = urlsplit(url)
            site = (u.hostname, u.port)
        except ValueError:
            unreadable += 1
            continue
        if u.scheme not in ("http", "https"):
            continue
        if site != (base.hostname, base.port):
            external += 1
            continue
        if url not in seen and url != base_url:
            seen.add(url)
            internal.append({**item, "url": url, "text": " ".join(item["text"].split())[:MAX_TEXT]})
    return internal, external, unreadable


def extract_links(html: str, base_url: str) -> tuple[list[str], int]:
    """Return (same-site absolute URLs, number of external links skipped)."""
    links, external, _ = page_links(html, base_url)
    return [link["url"] for link in links], external


def path_of(url: str) -> str:
    u = urlsplit(url)
    return (u.path or "/") + (f"?{u.query}" if u.query else "")


def link_to(url: str, page: str) -> str:
    """The address as it can stand in a link on a page of the same site. A path like //evil.example/x is a page of this
    site when a program asks for it, but a browser reads such a link as another site; the same with /\\evil.example."""
    if urlsplit(url).netloc != urlsplit(page).netloc:
        return url
    path = path_of(url).replace("\\", "%5C")
    return "/." + path if path.startswith("//") else path


def closest(broken: dict, working: list[dict]) -> dict | None:
    """The working link on the same page whose address is most like the broken one. A guess for a person to
    confirm, so it says how alike the two are; None when nothing is close or the reference is not a link."""
    if broken["tag"] != "a":
        return None
    match, best = SequenceMatcher(None), (0, None)
    match.set_seq2(path_of(broken["url"])[:COMPARED])
    for w in working:
        match.set_seq1(path_of(w["url"])[:COMPARED])
        floor = max(best[0], ALIKE)
        if match.real_quick_ratio() >= floor and match.quick_ratio() >= floor and match.ratio() > best[0]:
            best = (match.ratio(), w)
    if best[0] < ALIKE:
        return None
    return {"url": best[1]["url"], "path": link_to(best[1]["url"], broken["url"]), "text": best[1]["text"], "alike": round(best[0], 2)}


def check_links(url: str, html: str, limit: int = 40, timeout: float = 5, context=None,
                policy: NetworkPolicy = PUBLIC_ONLY, budget_s: float = 20) -> Finding:
    links, external, unreadable = page_links(html, url)
    broken, working, checked, began = [], [], 0, time.perf_counter()
    for link in links[:limit]:
        if time.perf_counter() - began > budget_s:
            break
        checked += 1
        try:
            status, _, _ = checks._request(link["url"], timeout, context, policy)
        except (OSError, http.client.HTTPException) as exc:
            broken.append({**link, "status": type(exc).__name__})
            continue
        if status >= 400:
            broken.append({**link, "status": status})
        elif link["tag"] == "a":
            working.append(link)
    began = time.perf_counter()
    for b in broken:  # comparing addresses has its own short limit: a page can be written to make it slow
        b["proposal"] = closest(b, working) if time.perf_counter() - began < 2 else None
    data = {"checked": checked, "found": len(links), "external_skipped": external, "unreadable": unreadable,
            "broken": broken, "working": [{"path": path_of(w["url"]), "text": w["text"]} for w in working],
            "stopped_at_time_limit": checked < min(len(links), limit)}
    if broken:
        first = ", ".join(f"{urlsplit(b['url']).path} ({b['status']})" for b in broken[:3])
        return Finding("links", "warn", f"{len(broken)} of {data['checked']} links broken: {first}", data)
    if not links:
        return Finding("links", "info", "no same-site links on this page", data)
    note = f"; {external} external not checked" if external else ""
    return Finding("links", "ok", f"all {data['checked']} same-site links work{note}", data)


def own_path(path: str) -> str:
    """A plain path on the site, or a ValueError with a readable sentence."""
    path = (path or "").strip()
    if not path.startswith("/") or path.startswith(("//", "/\\")):
        raise ValueError("enter a path on the same site: it starts with one /")
    if len(path) > MAX_URL or any(ord(c) < 32 or ord(c) == 127 for c in path):
        raise ValueError("the path is too long or contains control characters")
    return path


def try_path(page_url: str, path: str, timeout: float = 10, context=None, policy: NetworkPolicy = PUBLIC_ONLY) -> dict:
    """Really request a proposed address on the site of `page_url`, under the same rules as every other request.
    Raises ValueError, before any traffic, for anything that is not a plain path on that site."""
    base = urlsplit(normalise_url(page_url))
    path = own_path(path)
    url = f"{base.scheme}://{base.netloc}{path}"
    start = time.perf_counter()
    f = checks.check_http(url, timeout=timeout, context=context, policy=policy)
    ms = round((time.perf_counter() - start) * 1000)
    status, final = f.data.get("status"), f.data.get("final_url", url)
    return {"path": path, "url": url, "status": status, "ok": status is not None and status < 400, "ms": ms,
            "redirects": max(len(f.data.get("chain", [])) - 1, 0), "final_url": final,
            "title": page_title(f.data.get("_html") or ""), "summary": f.summary, "error": f.data.get("error"),
            "blocked": bool(f.data.get("blocked"))}
