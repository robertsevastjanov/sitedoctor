"""From the record of a crawl (`crawl.py`) to work: one group per kind of problem, every page named with its evidence.

Pure functions, no requests. The problems inside a page keep the titles, the reasons and the repairs of the one-page
check (`advice.py`); what only a whole site can show (links, redirects, repeated titles, the sitemap) is added here.
A record that comes back from a browser or a file is checked field by field before anything is built from it.
"""
from __future__ import annotations

import csv
import io
import json
import time
from html import escape
from http import HTTPStatus
from urllib.parse import urlsplit

from . import advice
from .links import closest, link_to, path_of
from .report import _cell, _md, read_json
from .safety import MAX_URL

SEVERITY = ("note", "warn", "fail")
WORD = {"fail": "FAIL", "warn": "WARN", "note": "note"}
SLOW_MS = 1000
DEEP = 3
MAX_HOPS = 5
CLOSED = (401, 403, 407, 429)  # an answer to this program, which says nothing about a visitor with a browser


def reason(status) -> str:
    """"404 Not Found"; for a request without an answer the name of the error."""
    if not isinstance(status, int):
        return f"No answer ({status})"
    try:
        return f"{status} {HTTPStatus(status).phrase}"
    except ValueError:
        return str(status)


def _way(url: str, by: dict) -> tuple[list[str], bool]:
    """Every address a visitor passes from `url` on, and whether the way goes round in a circle."""
    way = [url]
    while by.get(way[-1], {}).get("kind") == "moved" and by[way[-1]].get("to"):
        to = by[way[-1]]["to"]
        if to in way:
            return way + [to], True
        way.append(to)
        if len(way) > MAX_HOPS + 1:
            return way, True
    return way, False


TEXT = {  # key: (status, title, why, change)
    "site.broken": ("fail", "Broken links", "A visitor who clicks gets an error page and often leaves. Search engines stop there too.",
                    "Change the address in the link, or bring the page back. If it moved, redirect the old address to the new one."),
    "site.server": ("fail", "Pages the server cannot show", "The address is right, but the server fails while it answers. Every visitor of the page sees the error.",
                    "Look at the server log for this address and this time: the cause is written there."),
    "site.loop": ("fail", "Redirects that never arrive", "The browser is sent from one address to the next until it gives up. The page behind the link cannot be opened.",
                  "Remove one of the rules, so that the last address answers with a page."),
    "site.mixed": ("fail", "Files loaded over plain HTTP", "Browsers block scripts, styles and frames that a secure page loads over plain HTTP, and warn about pictures.",
                   "Load the file over https://, or from your own site."),
    "site.chain": ("warn", "Several redirects in a row", "Each redirect is one more request before anything appears, and on a phone the wait is easy to feel.",
                   "Point the link, and the first redirect, straight to the last address."),
    "site.title_same": ("warn", "Pages with the same title", "In search results and browser tabs these pages cannot be told apart.",
                        "Give each page a title that says what only this page offers."),
    "site.sitemap_bad": ("warn", "The sitemap lists pages that cannot be found", "The sitemap promises search engines a page. An error, a redirect or a page closed to them wastes that visit.",
                         "List only pages that answer 200, may be indexed and are the final address."),
    "site.orphan": ("warn", "Pages no link leads to", "The sitemap knows these pages, but a visitor who clicks through the site never meets them.",
                    "Link them from a page people visit, or take them out of the sitemap."),
    "site.slow": ("warn", "Pages that answer slowly", "Measured once from this computer: the time until the whole HTML had arrived, without pictures and scripts.",
                  "Open the page alone to measure it again. If it stays slow, look at caching and database queries."),
    "site.canonical": ("warn", "The main address of a page does not open", "The page names another address as its original (canonical). Search engines then list that one, and it does not open.",
                       "Name an address that answers 200: usually the page's own."),
    "site.moved": ("note", "Links that go through a redirect", "The link works, with one more request than needed.",
                   "Write the new address into the link."),
    "site.description_same": ("note", "Pages with the same description", "Search engines then choose a piece of the text themselves.",
                              "Describe each page in one or two sentences of its own."),
    "site.deep": ("note", f"Pages more than {DEEP} clicks away", "The further a page is from the start, the fewer people and search engines reach it.",
                  "Link it from a page closer to the start, if it matters."),
    "site.sitemap_none": ("note", "No sitemap", "Search engines find pages through links. A sitemap also tells them about new and rarely linked ones.",
                          "Publish the file below as /sitemap.xml and name it in robots.txt. It lists the pages read in this check."),
    "site.sitemap_left": ("note", "Pages missing from the sitemap", "Links lead to these pages, but the sitemap does not list them.",
                          "Add them, if they should be found."),
}


def groups(site: dict) -> list[dict]:
    """The problems of a site, the most serious first; inside a group the pages in the order they were met."""
    by = {r["url"]: r for r in site["pages"] + site["others"]}
    good = [r for r in site["pages"] if r["status"] == 200]
    into = site["into"]
    out: dict[str, dict] = {}

    def add(key: str, url: str, evidence: str, **more):
        if key not in out:
            status, title, why, change = TEXT[key]
            out[key] = {"key": key, "status": status, "title": title, "why": why, "change": change, "caution": "", "items": []}
        came = into.get(url) or {"total": 0, "from": []}
        out[key]["items"].append({"url": url, "path": path_of(url), "evidence": evidence, "after": "", "proposal": None,
                                  "from": [{"path": path_of(f["url"]), "url": f["url"], "text": f["text"]} for f in came["from"]],
                                  "from_total": came["total"], **more})

    began = time.perf_counter()
    working = [{"url": r["url"], "text": r["title"]} for r in good]
    for r in by.values():
        url, status = r["url"], r["status"]
        way, circle = _way(url, by)
        if r["kind"] == "moved":
            if url not in into and r["via"] == "link":
                continue  # a step inside another way: it is told once, where the way starts
            steps = " → ".join(path_of(w) if urlsplit(w).netloc == urlsplit(url).netloc else w for w in way[1:])
            if circle:
                add("site.loop", url, f"{status} → {steps}")
            elif not r.get("to"):
                add("site.server", url, f"{status} without a readable address")
            elif into.get(url):
                add("site.chain" if len(way) > 2 else "site.moved", url, f"{status} → {steps}", after=link_to(way[-1], url))
        elif not isinstance(status, int) or status >= 500:
            add("site.server", url, reason(status))
        elif status >= 400 and status not in CLOSED and into.get(url):
            link = {"url": url, "tag": into[url]["from"][0]["tag"] if into[url]["from"] else "a"}
            near = closest(link, working) if time.perf_counter() - began < 2 else None
            add("site.broken", url, reason(status), proposal={"path": near["path"], "text": near["text"]} if near else None)

    for r in good:
        url = r["url"]
        for f in r["plain"]:
            add("site.mixed", url, f"<{f['tag']}> {f['url']}")
        if r["ms"] > SLOW_MS:
            add("site.slow", url, f"{r['ms']:,} ms")
        if r["depth"] > DEEP:
            add("site.deep", url, f"{r['depth']} clicks from the start")
        target = by.get(r["canonical"])
        if target and target["status"] != 200 and target["status"] not in CLOSED:
            add("site.canonical", url, f"{path_of(r['canonical'])}: {reason(target['status'])}")

    for field, key in (("title", "site.title_same"), ("description", "site.description_same")):
        same: dict[str, list] = {}
        for r in good:
            if r[field] and not r["noindex"]:
                same.setdefault(" ".join(r[field].lower().split()), []).append(r)
        for pages in same.values():
            for r in pages if len(pages) > 1 else ():
                add(key, r["url"], r[field], together=len(pages))

    listed, whole = site["sitemap"]["listed"], not site["left"]["why"]
    if not listed:
        if site["sitemap"]["status"] != 200:
            add("site.sitemap_none", site["sitemap"]["url"], reason(site["sitemap"]["status"]), after=sitemap_xml(site))
    else:
        names = set(listed)
        for url in listed:
            r = by.get(url)
            if url in site["robots"]["named"]:
                add("site.sitemap_bad", url, "robots.txt asks programs not to open it")
            elif r and r["kind"] == "moved":
                add("site.sitemap_bad", url, f"{r['status']} → {path_of(r['to']) if r.get('to') else 'no address'}")
            elif r and r["status"] != 200 and r["status"] not in CLOSED:
                add("site.sitemap_bad", url, reason(r["status"]))
            elif r and r.get("noindex"):
                add("site.sitemap_bad", url, "noindex: the page asks not to be listed")
            elif r and r["via"] == "sitemap" and whole:
                add("site.orphan", url, "Only in the sitemap")
        if site["sitemap"]["complete"]:
            for r in good:
                if r["url"] not in names and not r["noindex"]:
                    add("site.sitemap_left", r["url"], "Not in the sitemap")

    for r in good:
        for row in advice.rows({"target": r["url"], "checked": site["checked"], "findings": r["findings"]}):
            g = out.setdefault(row["key"], {"key": row["key"], "status": row["status"], "title": row["title"], "why": row["why"],
                                            "change": row["change"], "caution": row["caution"], "items": []})
            g["status"] = max(g["status"], row["status"], key=SEVERITY.index)
            came = into.get(r["url"]) or {"total": 0, "from": []}
            g["items"].append({"url": r["url"], "path": path_of(r["url"]), "after": row["snippets"][0]["all"] if row["snippets"] else "",
                               "evidence": row["evidence"] + (f" and {row['more']} more" if row["more"] else ""), "proposal": None,
                               "from": [{"path": path_of(f["url"]), "url": f["url"], "text": f["text"]} for f in came["from"]],
                               "from_total": came["total"]})
    order = {key: n for n, key in enumerate([*TEXT, *out])}
    return sorted(out.values(), key=lambda g: (-SEVERITY.index(g["status"]), order[g["key"]]))


def sitemap_xml(site: dict) -> str:
    """A sitemap of the pages that were read, answer 200 and may be listed."""
    urls = [r["url"] for r in site["pages"] if r["status"] == 200 and not r["noindex"] and (not r["canonical"] or r["canonical"] == r["url"])]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join(f"  <url><loc>{escape(u)}</loc></url>\n" for u in urls) + "</urlset>\n")


def not_read(site: dict) -> list[str]:
    """What the result does not say, with the numbers of this run."""
    left, robots, out = site["left"], site["robots"], []
    several = lambda n, one, many: f"{n:,} {one if n == 1 else many}"  # noqa: E731
    waiting = left["pages"] + left["files"]
    if left["why"]:
        limit = {"pages": "the limit of pages", "requests": "the limit of requests", "time": "the time limit"}[left["why"]]
        out.append(f"{several(waiting, 'address', 'addresses')} met but not opened: {limit} was reached." if waiting else
                   f"The rest of the site: {limit} was reached.")
    if robots["closed"]:
        out.append(f"{several(robots['closed'], 'address', 'addresses')} that robots.txt asks programs not to open"
                   + (f": {', '.join(path_of(u) for u in robots['named'][:3])}." if robots["named"] else "."))
    if isinstance(robots["status"], int) and robots["status"] >= 500 or not isinstance(robots["status"], int):
        out.append(f"All other pages: robots.txt gives no usable answer ({reason(robots['status'])}), which means “keep out”.")
    shut = sum(r["status"] in CLOSED for r in site["pages"] + site["others"])
    if shut:
        out.append(f"{several(shut, 'address', 'addresses')} closed to SiteDoctor (401, 403 or 429). A visitor may still see them.")
    if left["variants"]:
        out.append(f"{several(left['variants'], 'address', 'addresses')} that differ from an opened one only after the question mark.")
    if left["external"]:
        out.append(f"{several(left['external'], 'link', 'links')} to other sites: SiteDoctor opens only the site it checks.")
    if left["unreadable"]:
        out.append(f"{several(left['unreadable'], 'link address', 'link addresses')} that cannot be read.")
    if site["sitemap"]["listed"] and not site["sitemap"]["complete"]:
        out.append("A part of the sitemap: it is longer than SiteDoctor reads, compressed, or on another site.")
    return out + ["Links and text that JavaScript adds after loading, and pages behind a login.",
                  "Certificate, connection, response headers and repeated speed: open a page alone for these."]


def view(site: dict, earlier: dict | None = None) -> dict:
    """Everything the screen and the files show about a site."""
    found = groups(site)
    worst: dict[str, dict] = {}
    for g in found:
        for item in g["items"]:
            w = worst.setdefault(item["url"], {"worst": g["status"], "keys": []})
            if g["key"] not in w["keys"]:
                w["keys"].append(g["key"])
    pages = [{"url": r["url"], "path": path_of(r["url"]), "status": r["status"], "ms": r["ms"], "kb": r["kb"], "depth": r["depth"],
              "title": r.get("title", ""), "in": (site["into"].get(r["url"]) or {"total": 0})["total"],
              "worst": worst.get(r["url"], {}).get("worst", ""), "keys": worst.get(r["url"], {}).get("keys", [])} for r in site["pages"]]
    changes = None
    if earlier:
        before = {g["key"]: g for g in groups(earlier)}
        now = {g["key"] for g in found}
        for g in found:
            g["before"] = len(before[g["key"]]["items"]) if g["key"] in before else 0
        changes = {"since": earlier["checked"], "fixed": [{"title": g["title"], "count": len(g["items"])} for k, g in before.items() if k not in now],
                   "before": sum(len(g["items"]) for g in before.values()), "after": sum(len(g["items"]) for g in found)}
    out = {"target": site["target"], "host": urlsplit(site["target"]).netloc, "checked": site["checked"], "note": site["note"],
           "seconds": site["seconds"], "requests": site["requests"], "groups": found, "pages": pages, "whole": not site["left"]["why"],
           "clean": sum(not p["worst"] or p["worst"] == "note" for p in pages), "not_read": not_read(site), "changes": changes,
           "sitemap": {"url": site["sitemap"]["url"], "status": site["sitemap"]["status"], "listed": len(site["sitemap"]["listed"])},
           "robots": {"status": site["robots"]["status"], "closed": site["robots"]["closed"], "pause": site["robots"]["pause"]}}
    out["files"] = {"md": to_markdown(out), "csv": to_csv(out), "pages": pages_csv(out), "xml": sitemap_xml(site),
                    "json": json.dumps(site, indent=1, ensure_ascii=False)}
    return out


# --- files ---------------------------------------------------------------------------------------------------------------

def _from(item: dict, limit: int = 3) -> str:
    names = [f["path"] + (f" (“{f['text']}”)" if f["text"] else "") for f in item["from"][:limit]]
    more = item["from_total"] - len(names)
    return ", ".join(names) + (f" and {more} more" if more > 0 else "")


def to_markdown(v: dict) -> str:
    total = sum(len(g["items"]) for g in v["groups"])
    lines = [f"# SiteDoctor site report: {_md(v['target'])}", "", f"Checked {_md(v['checked'])}. {len(v['pages'])} page{'s' * (len(v['pages']) != 1)} read, "
             f"{v['clean']} without a failure or warning.", ""]
    lines += [_md(v["note"]), ""] if v["note"] else []
    if v["changes"]:
        lines += [f"Since {_md(v['changes']['since'])}: {v['changes']['before']} places before, {total} now.", ""]
        lines += [f"- Fixed: {_md(g['title'])} ({g['count']})" for g in v["changes"]["fixed"]] + [""] * bool(v["changes"]["fixed"])
    for g in v["groups"]:
        lines += [f"## {WORD[g['status']]}: {_md(g['title'])} ({len(g['items'])})", "", _md(g["why"]), "", f"**What to change:** {_md(g['change'])}", ""]
        if g["caution"]:
            lines += [f"**Careful:** {_md(g['caution'])}", ""]
        for item in g["items"]:
            line = f"- {_md(item['path'])}: {_md(item['evidence'][:300])}"
            if item["from"] and g["key"] in LINKED:
                line += f". Linked from {_md(_from(item))}"
            if item["proposal"]:
                line += f". Closest page: {_md(item['proposal']['path'])}"
            lines.append(line)
        lines.append("")
    lines += ["## Not checked", ""] + [f"- {_md(t)}" for t in v["not_read"]]
    return "\n".join(lines).rstrip("\n") + "\n"


LINKED = ("site.broken", "site.server", "site.loop", "site.chain", "site.moved")  # the repair is on the page with the link


def to_csv(v: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["severity", "problem", "address", "evidence", "linked from", "closest page", "what to change", "key", "checked"])
    for g in v["groups"]:
        for item in g["items"]:
            w.writerow([_cell(x) for x in (WORD[g["status"]], g["title"], item["url"], item["evidence"], _from(item, 20) if g["key"] in LINKED else "",
                                           (item["proposal"] or {}).get("path", ""), g["change"], g["key"], v["checked"])])
    return out.getvalue()


def pages_csv(v: dict) -> str:
    title = {g["key"]: g["title"] for g in v["groups"]}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["address", "answer", "title", "clicks from the start", "links to it", "answer time ms", "html kb", "problems"])
    for p in v["pages"]:
        w.writerow([_cell(p["url"]), _cell(p["status"]), _cell(p["title"]), p["depth"] if p["depth"] >= 0 else "", p["in"], p["ms"], p["kb"],
                    _cell("; ".join(title[k] for k in p["keys"]))])
    return out.getvalue()


# --- reading a record back -------------------------------------------------------------------------------------------------

def read_site(data) -> dict:
    """Only known fields of the right kind are kept. Raises ValueError with a sentence a person can act on."""
    def bad():
        return ValueError("this is not a SiteDoctor site report")

    def text(x, limit=MAX_URL):
        if not isinstance(x, str):
            raise bad()
        return x[:limit]

    def address(x):
        x = text(x)
        try:
            u = urlsplit(x)
            if u.scheme in ("http", "https") and u.hostname:
                return x
        except ValueError:
            pass
        raise bad()

    def number(x, top=10**9):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not -1 <= x <= top:  # also refuses NaN
            raise bad()
        return x

    def status(x):
        return int(number(x, 999)) if isinstance(x, (int, float)) and not isinstance(x, bool) else text(x, 60)

    def some(x, limit, kind=dict):
        if not isinstance(x, list) or not all(isinstance(i, kind) for i in x[:limit]):
            raise bad()
        return x[:limit]

    if not isinstance(data, dict) or data.get("format") != 1:
        raise bad()
    try:
        target = address(data["target"])
        host = urlsplit(target).hostname

        def ours(x):
            x = address(x)
            if urlsplit(x).hostname != host:
                raise bad()
            return x

        def record(r):
            kind = r["kind"]
            if kind not in ("page", "moved", "file") or r["via"] not in ("start", "link", "sitemap"):
                raise bad()
            out = {"url": ours(r["url"]), "status": status(r["status"]), "kind": kind, "type": text(r["type"], 80), "depth": int(number(r["depth"], 1000)),
                   "via": r["via"], "ms": int(number(r["ms"]))}
            if kind == "moved":
                out["to"] = address(r["to"]) if r["to"] else ""
            if kind == "page":
                out["kb"] = number(r["kb"])
                if out["status"] == 200:
                    out |= {"title": text(r["title"], 400), "description": text(r["description"], 400), "noindex": r["noindex"] is True,
                            "canonical": address(r["canonical"]) if r["canonical"] else "", "links": int(number(r["links"])),
                            "plain": [{"tag": text(p["tag"], 10), "url": text(p["url"])} for p in some(r["plain"], 20)],
                            "findings": read_json({"target": r["url"], "findings": r["findings"]})["findings"]}
            return out

        pages = [record(r) for r in some(data["pages"], 500)]
        others = [record(r) for r in some(data["others"], 2000)]
        if any(r["kind"] != "page" for r in pages) or any(r["kind"] == "page" for r in others) or not isinstance(data["into"], dict):
            raise bad()
        into = {}
        for url, v in list(data["into"].items())[:3000]:
            came = [{"url": ours(f["url"]), "text": text(f["text"], 200), "tag": text(f["tag"], 10)} for f in some(v["from"], 20)]
            into[ours(url)] = {"total": max(int(number(v["total"])), len(came)), "from": came}
        sm, rb, left = data["sitemap"], data["robots"], data["left"]
        if left["why"] not in ("", "pages", "requests", "time"):
            raise bad()
        return {"format": 1, "target": target, "checked": text(data.get("checked") or "", 100), "note": text(data.get("note") or "", 200),
                "pages": pages, "others": others, "into": into,
                "sitemap": {"url": ours(sm["url"]), "status": status(sm["status"]), "complete": sm["complete"] is True,
                            "listed": [ours(u) for u in some(sm["listed"], 2000, str)]},
                "robots": {"status": status(rb["status"]), "pause": number(rb["pause"], 60), "closed": int(number(rb["closed"])),
                           "named": [ours(u) for u in some(rb["named"], 20, str)]},
                "left": {"why": left["why"], **{k: int(number(left[k])) for k in ("pages", "files", "external", "unreadable", "variants", "forgotten")}},
                "requests": int(number(data["requests"])), "seconds": number(data["seconds"])}
    except (KeyError, TypeError, AttributeError):
        raise bad() from None
