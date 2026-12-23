"""Read a whole site, page by page: what its links, its redirects and its sitemap really lead to.

How it behaves towards a site:
- It starts at one page and follows links in the order a visitor meets them, on the same host only. Links to other
  sites are counted, never opened.
- Every address is asked for once, one after another, with a pause in between (longer when robots.txt asks for it).
- robots.txt is obeyed. An address it closes is counted and named, not opened.
- It ends at MAX_PAGES pages, MAX_REQUESTS requests or BUDGET_S seconds, and the result says which part is missing.
Nothing here judges: `site.py` turns the record into problems.
"""
from __future__ import annotations

import http.client
import re
import time
from collections import deque
from dataclasses import asdict
from html import unescape
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urldefrag, urljoin, urlsplit

from . import checks
from .links import page_links, path_of
from .page import analyse_page
from .safety import MAX_URL, PUBLIC_ONLY, NetworkPolicy, UnsafeTarget, normalise_url

NAME = "sitedoctor"      # the name robots.txt can use for this program
MAX_PAGES = 50
MAX_REQUESTS = 200       # pages, files, robots.txt and sitemaps together
BUDGET_S = 90
PAUSE_S = 0.15
MAX_PAUSE_S = 10         # the longest pause robots.txt can ask for
MAX_KNOWN = 5000         # addresses remembered; a page with a million links must not fill the memory
MAX_VARIANTS = 5         # addresses that differ only after "?": calendars and filters never end
MAX_FROM = 20            # pages named for one address; the rest is counted
MAX_LISTED = 2000        # addresses taken from the sitemaps
MAX_SITEMAPS = 5
MAX_ROBOT_RULES = 500
MOVED = (301, 302, 303, 307, 308)


# --- robots.txt ----------------------------------------------------------------------------------------------------

def read_robots(text: str) -> dict:
    """The rules for this program (its own group, or the group for everyone), the pause and the sitemaps."""
    groups, sitemaps, agents, rules = [], [], [], None
    for raw in text[:200_000].splitlines():
        field, colon, value = raw.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if not colon:
            continue
        if field == "sitemap":
            sitemaps.append(value[:MAX_URL])
        elif field == "user-agent":
            if rules is not None or not agents:  # a new group starts after the rules of the one before
                agents, rules = [], None
                groups.append({"agents": agents, "rules": [], "pause": 0.0})
            agents.append(value.lower())
        elif field in ("allow", "disallow", "crawl-delay") and groups:
            rules = groups[-1]["rules"]
            if field == "crawl-delay":
                try:
                    groups[-1]["pause"] = min(max(float(value), 0.0), MAX_PAUSE_S) if value.lower() != "nan" else 0.0
                except ValueError:
                    pass
            elif value and len(rules) < MAX_ROBOT_RULES:
                rules.append((field == "allow", _plain(value[:MAX_URL])))
    mine = [g for g in groups if NAME in g["agents"]] or [g for g in groups if "*" in g["agents"]]
    return {"rules": [r for g in mine for r in g["rules"]], "pause": max((g["pause"] for g in mine), default=0.0),
            "sitemaps": sitemaps[:MAX_SITEMAPS]}


def _plain(path: str) -> str:
    """One spelling for "/ē" and "/%C4%93"."""
    return quote(unquote(path, errors="replace"), safe="/%:=&?~#+!$,;'@()*[]|")


def _fits(pattern: str, path: str) -> bool:
    """"*" stands for any text, "$" for the end. Each piece is looked for once, from left to right."""
    ends = pattern.endswith("$")
    first, *rest = (pattern[:-1] if ends else pattern).split("*")
    if not path.startswith(first):
        return False
    if not rest:
        return not ends or path == first
    at = len(first)
    for piece in rest[:-1]:
        at = path.find(piece, at)
        if at < 0:
            return False
        at += len(piece)
    last = rest[-1]
    return path.endswith(last) and len(path) - len(last) >= at if ends else path.find(last, at) >= 0


def allowed(rules: list, path: str) -> bool:
    """The longest rule that fits decides; of two equally long ones the one that allows."""
    path = _plain(path)
    best = max(((len(pattern), allow) for allow, pattern in rules if _fits(pattern, path)), default=(0, True))
    return best[1]


# --- one page --------------------------------------------------------------------------------------------------------

class _Extra(HTMLParser):
    """What the one-page checks do not report: the canonical address, the description, files over plain HTTP."""

    def __init__(self):
        super().__init__()
        self.canonical, self.description, self.robots, self.plain = "", "", "", []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        rel = a.get("rel", "").lower().split()
        if tag == "link" and "canonical" in rel and not self.canonical:
            self.canonical = a.get("href", "").strip()
        elif tag == "meta" and a.get("name", "").lower() == "description" and not self.description:
            self.description = " ".join(a.get("content", "").split())[:400]
        elif tag == "meta" and a.get("name", "").lower() in ("robots", NAME):
            self.robots += " " + a.get("content", "")[:200].lower()
        source = a.get("src") if tag in ("script", "img", "iframe") else a.get("href") if tag == "link" and "stylesheet" in rel else ""
        if source and source.strip().lower().startswith("http://"):
            self.plain.append({"tag": tag, "url": source.strip()[:MAX_URL]})


def _join(base: str, ref: str) -> str:
    """The absolute address, or "" when it cannot be read."""
    try:
        u = urlsplit(urldefrag(urljoin(base, ref))[0])
        host = u.netloc.lower().removesuffix({"http": ":80", "https": ":443"}.get(u.scheme, "-"))
        u.port  # raises for a port that is not a number
        url = u._replace(netloc=host, path=u.path or "/").geturl()  # one page, one spelling: "https://a.example" is "https://A.example:443/"
        return url if len(url) <= MAX_URL else ""
    except ValueError:
        return ""


def _facts(html: str, url: str, headers: dict) -> dict:
    extra = _Extra()
    try:
        extra.feed(html)
    except Exception:  # noqa: BLE001 - a page that cannot be parsed has no such facts
        extra = _Extra()
    findings = [asdict(f) for f in analyse_page(html, url)]
    seo = next((f["data"] for f in findings if f["check"] == "seo"), {})
    https = urlsplit(url).scheme == "https"
    return {"title": seo.get("title") or "", "description": extra.description,
            "noindex": "noindex" in extra.robots or "noindex" in headers.get("x-robots-tag", "").lower(),
            "canonical": _join(url, extra.canonical) if extra.canonical else "",
            "plain": extra.plain[:MAX_FROM] if https else [], "findings": findings}


# --- the way through the site ------------------------------------------------------------------------------------------

LOC = re.compile(r"<(?:\w{1,20}:)?loc>([^<]{1,4000})<")


class _Site:
    def __init__(self, start, context, policy, pages, requests, budget_s, pause_s):
        self.start, self.context, self.policy = start, context, policy
        self.max_pages, self.max_requests, self.budget_s, self.pause_s = pages, requests, budget_s, pause_s
        self.began, self.last, self.requests = time.monotonic(), 0.0, 0
        self.host = urlsplit(start).hostname
        self.robots = {"status": None, "rules": [], "pause": 0.0, "sitemaps": []}
        self.seen: dict[str, dict] = {}     # every address asked for, with its answer
        self.known: set[str] = set()        # every address met
        self.into: dict[str, dict] = {}     # address -> the pages that lead to it
        self.pages, self.files = deque(), deque()
        self.variants: dict[str, int] = {}
        self.closed: list[str] = []
        self.count = {"external": 0, "unreadable": 0, "variants": 0, "forgotten": 0}
        self.stopped, self.over = "", False

    # requests

    def full(self) -> str:
        if time.monotonic() - self.began > self.budget_s:
            return "time"
        return "requests" if self.requests >= self.max_requests else ""

    def ask(self, url: str, body: int = checks.MAX_BODY) -> tuple[int | str, dict, bytes, int]:
        pause = max(self.pause_s, self.robots["pause"]) - (time.monotonic() - self.last)
        if self.last and pause > 0:
            time.sleep(pause)
        self.requests += 1
        t = time.monotonic()
        try:
            status, headers, data = checks._request(url, 10, self.context, self.policy, limit=body)
        except UnsafeTarget:
            status, headers, data = "Refused", {}, b""
        except (OSError, http.client.HTTPException) as exc:
            status, headers, data = type(exc).__name__, {}, b""
        self.last = time.monotonic()
        return status, headers, data, round((self.last - t) * 1000)

    def ours(self, url: str) -> bool:
        try:
            u = urlsplit(url)
            return u.scheme in ("http", "https") and u.hostname == self.host and u.port == urlsplit(self.start).port
        except ValueError:
            return False

    def text_file(self, url: str) -> tuple[int | str, str]:
        """robots.txt or a sitemap: follows redirects on this host."""
        for _ in range(4):
            status, headers, data, _ms = self.ask(url)
            to = _join(url, headers.get("location", "")) if status in MOVED else ""
            if not to:
                return status, data.decode("utf-8", "replace")
            if not self.ours(to):
                return "Other site", ""
            url = to
        return "Too many redirects", ""

    # addresses

    def meet(self, url: str, depth: int, via: str, page: bool, first: bool = False):
        """An address was found; it is asked for later, once."""
        if url in self.known:
            return
        if len(self.known) >= MAX_KNOWN:
            self.count["forgotten"] += 1
            return
        self.known.add(url)
        u = urlsplit(url)
        if u.query and page:
            self.variants[u.path] = self.variants.get(u.path, 0) + 1
            if self.variants[u.path] > MAX_VARIANTS:
                self.count["variants"] += 1
                return
        page = page and not (first and self.over)  # the page limit is reached: only see whether the redirect arrives
        queue = self.pages if page else self.files
        (queue.appendleft if first else queue.append)((url, depth, via, page))

    def visit(self, url: str, depth: int, via: str, page: bool) -> dict:
        status, headers, data, ms = self.ask(url, checks.MAX_BODY if page else 0)
        kind = headers.get("content-type", "").split(";")[0].strip().lower()[:80]
        out = {"url": url, "status": status, "kind": "file", "type": kind, "depth": depth, "via": via, "ms": ms}
        self.seen[url] = out
        if status in MOVED:
            to = _join(url, headers.get("location", ""))
            out |= {"kind": "moved", "to": to}
            if to and self.ours(to):
                self.meet(to, depth, via, page, first=True)  # the same click leads there
            return out
        if "html" not in kind or not page:
            return out
        out |= {"kind": "page", "kb": round(len(data) / 1000, 1)}
        if status != 200:
            return out
        html = data.decode("utf-8", "replace")
        out |= _facts(html, url, headers)
        links, external, unreadable = page_links(html, url)
        links = list({x["url"]: x for x in reversed([{**x, "url": _join(url, x["url"])} for x in links]) if x["url"] not in ("", url)}.values())[::-1]
        out["links"] = len(links)
        self.count["external"] += external
        self.count["unreadable"] += unreadable
        for link in links:
            into = self.into.setdefault(link["url"], {"total": 0, "from": []}) if len(self.into) < MAX_KNOWN or link["url"] in self.into else None
            if into is None:
                continue
            into["total"] += 1
            if len(into["from"]) < MAX_FROM:
                into["from"].append({"url": url, "text": link["text"], "tag": link["tag"]})
            self.meet(link["url"], depth + 1, "link", link["tag"] in ("a", "iframe"))
        return out

    # the sitemap

    def sitemap(self) -> dict:
        named = [_join(self.start, s) for s in self.robots["sitemaps"]]
        todo = deque([s for s in named if s and self.ours(s)] or [urljoin(self.start, "/sitemap.xml")])
        out = {"url": todo[0], "status": None, "listed": [], "complete": not any(s and not self.ours(s) for s in named)}
        read = 0
        while todo and read < MAX_SITEMAPS and not self.full():
            status, text = self.text_file(todo.popleft())
            read += 1
            out["status"] = status if out["status"] in (None, 200) else out["status"]
            if status != 200:
                out["complete"] = out["complete"] and read == 1
                continue
            index = "<sitemapindex" in text[:5000]
            for found in LOC.finditer(text):
                url = _join(self.start, unescape(found[1]).strip())
                if not url or not self.ours(url):
                    continue
                if index:
                    todo.append(url)
                elif len(out["listed"]) < MAX_LISTED:
                    out["listed"].append(url)
                else:
                    out["complete"] = False
            out["complete"] = out["complete"] and len(text) < checks.MAX_BODY
        out["complete"] = out["complete"] and not todo
        out["listed"] = list(dict.fromkeys(out["listed"]))
        return out

    # the whole way

    def run(self):
        root = urljoin(self.start, "/")
        status, text = self.text_file(root + "robots.txt")
        if status == 200:
            self.robots |= read_robots(text)
        elif not isinstance(status, int) or status >= 500:
            self.robots["rules"] = [(False, "/")]  # RFC 9309: no answer about the rules means "keep out"
        self.robots["status"] = status
        if status == "Refused":  # a private address, or cancelled: nothing else will answer either
            yield self.line({"url": self.start, "status": "Refused"})
            return
        listed = self.sitemap()
        yield self.line(None)
        self.known.add(self.start)
        self.pages.append((self.start, 0, "start", True))
        done, added = 0, False
        while True:
            self.over = done >= self.max_pages
            if not self.pages and not added and not self.over:  # the links are used up: what only the sitemap knows
                added = True
                for url in listed["listed"]:
                    self.meet(url, -1, "sitemap", True)
            queue = self.pages if self.pages and not self.over else self.files
            self.stopped = self.full() if queue else ""
            if not queue or self.stopped:
                break
            url, *how = queue.popleft()
            if how[1] != "start" and not allowed(self.robots["rules"], path_of(url)):  # asked here and not when a
                self.closed.append(url)                    # link is met: thousands of links must not wait for it
                continue
            record = self.visit(url, *how)
            done += record["kind"] == "page"
            yield self.line(record)
        if not self.stopped and (self.pages or not added):
            self.stopped = "pages"
        yield {"site": self.record(listed)}

    def line(self, record: dict | None) -> dict:
        """One line of progress: what was asked for last, and how much is known by now."""
        short = {k: record[k] for k in ("url", "status", "kind", "depth", "via") if k in record} if record else None
        return {"last": short, "asked": self.requests, "waiting": len(self.pages) + len(self.files)}

    def record(self, listed: dict) -> dict:
        keep = set(self.seen)
        return {"format": 1, "target": self.start, "pages": [r for r in self.seen.values() if r["kind"] == "page"],
                "others": [r for r in self.seen.values() if r["kind"] != "page"],
                "into": {u: v for u, v in self.into.items() if u in keep}, "sitemap": listed,
                "robots": {"status": self.robots["status"], "pause": self.robots["pause"], "closed": len(self.closed),
                           "named": self.closed[:MAX_FROM]},
                "left": {"why": self.stopped, "pages": len(self.pages), "files": len(self.files), **self.count},
                "requests": self.requests, "seconds": round(time.monotonic() - self.began, 1)}


def iter_site(url: str, context=None, policy: NetworkPolicy = PUBLIC_ONLY, pages: int = MAX_PAGES, requests: int = MAX_REQUESTS,
              budget_s: float = BUDGET_S, pause_s: float = PAUSE_S):
    """Yield one line of progress per request and the whole record at the end ({"site": …}).
    Raises ValueError for unusable input before any network traffic, and for a first page that does not open."""
    url = normalise_url(url)
    first = checks.check_http(url, context=context, policy=policy)
    if first.status == "fail":
        raise ValueError(f"The first page does not open: {first.summary}")
    start = _join(first.data["final_url"], "")
    if not start:
        raise ValueError("The first page has an address that cannot be read")
    yield from _Site(start, context, policy, pages, requests, budget_s, pause_s).run()
