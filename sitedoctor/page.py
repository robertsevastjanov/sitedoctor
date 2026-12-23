"""Page checks on the HTML SiteDoctor already downloaded: search, basic accessibility, forms, page weight.

No extra requests are made. These are static checks of one page: a page can pass all of them and still be
hard to use or rank badly. They are not a WCAG audit and not an SEO score. The limits are SiteDoctor's own
choices and are listed in the README; the accessibility rules point at the WCAG 2.2 success criteria they
relate to (used as a reference; no code copied).
"""
from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urlsplit

from .checks import ORDER, Finding

SKIP_FIELDS = {"hidden", "submit", "button", "reset", "image"}
MAX_EXAMPLES = 5
LARGE_HTML = 500_000
BLOCKING_WARN = 4


def _short(text: str, n: int = 80) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


class _Page(HTMLParser):
    """Collects what the checks need in one pass. Never raises on broken HTML (html.parser is lenient)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.title, self.title_seen, self._in_title, self._svg = "", False, False, 0
        self.description = self.robots = self.viewport = None
        self.h1, self.h1_text, self._in_h1 = 0, "", False  # the text of the first main heading only
        self.images = self.scripts = self.styles = 0
        self.no_alt: list[str] = []
        self.blocking: list[str] = []
        self._in_head = False
        self.fields: list[dict] = []
        self.label_for: set[str] = set()
        self._label_depth = 0
        self._controls: list[dict] = []      # open <a href> and <button> elements
        self.unnamed: list[str] = []
        self._forms: list[dict] = []
        self.forms: list[dict] = []
        self.loose_password = False          # a password field outside any <form>

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "svg":
            self._svg += 1
        elif tag == "html" and self.lang is None:
            self.lang = a.get("lang", "").strip()
        elif tag == "head":
            self._in_head = True
        elif tag == "body":
            self._in_head = False
        elif tag == "title" and not self.title_seen and not self._svg:
            self._in_title, self.title_seen = True, True
        elif tag == "meta":
            name = a.get("name", "").lower()
            if name in ("description", "robots", "viewport"):
                setattr(self, name, a.get("content", ""))
        elif tag == "h1":
            self.h1 += 1
            self._in_h1 = self.h1 == 1
        elif tag == "link" and "stylesheet" in a.get("rel", "").lower().split():
            self.styles += 1
        elif tag == "script" and a.get("src"):
            self.scripts += 1
            if self._in_head and "async" not in a and "defer" not in a and a.get("type", "").lower() != "module":
                self.blocking.append(_short(a["src"]))
        elif tag == "img":
            self.images += 1
            decorative = a.get("aria-hidden", "").lower() == "true" or a.get("role", "").lower() in ("presentation", "none")
            if "alt" not in a and not decorative:
                self.no_alt.append(_short(a.get("src", "(no src)")))
            if self._controls and a.get("alt", "").strip():
                self._controls[-1]["named"] = True
        elif tag == "label":
            self._label_depth += 1
            if a.get("for"):
                self.label_for.add(a["for"])
        elif tag == "form":
            self._forms.append({"method": (a.get("method") or "get").lower(), "password": False,
                                "action": _short(a.get("action", ""), 80)})
        if tag in ("input", "select", "textarea"):
            kind = a.get("type", "text").lower() if tag == "input" else tag
            if kind == "password":
                if self._forms:
                    self._forms[-1]["password"] = True
                else:
                    self.loose_password = True
            if kind not in SKIP_FIELDS:
                named = bool(a.get("aria-label", "").strip() or a.get("aria-labelledby", "").strip()
                             or a.get("title", "").strip() or self._label_depth)
                self.fields.append({"id": a.get("id", ""), "name": _short(a.get("name") or a.get("id") or kind, 40),
                                    "named": named, "placeholder": bool(a.get("placeholder", "").strip())})
        if tag == "a":  # an <a> cannot contain another <a>: browsers close the open one first
            for i in range(len(self._controls) - 1, -1, -1):
                if self._controls[i]["tag"] == "a":
                    self._close_control(self._controls.pop(i))
        if (tag == "a" and "href" in a) or tag == "button":
            if len(self._controls) >= 8:  # deeper nesting is broken HTML; keeps a hostile page linear
                self._close_control(self._controls.pop(0))
            named = bool(a.get("aria-label", "").strip() or a.get("aria-labelledby", "").strip() or a.get("title", "").strip())
            self._controls.append({"tag": tag, "named": named, "text": False, "where": _short(a.get("href", "button"), 60)})

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in ("svg", "label", "form", "a", "button", "title"):
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "svg" and self._svg:
            self._svg -= 1
        elif tag == "title":
            self._in_title = False
        elif tag == "h1":
            self._in_h1 = False
        elif tag == "head":
            self._in_head = False
        elif tag == "label" and self._label_depth:
            self._label_depth -= 1
        elif tag == "form" and self._forms:
            self.forms.append(self._forms.pop())
        elif tag in ("a", "button"):
            for i in range(len(self._controls) - 1, -1, -1):
                if self._controls[i]["tag"] == tag:
                    self._close_control(self._controls.pop(i))
                    break

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_h1 and len(self.h1_text) < 200:
            self.h1_text += data[:200]
        if self._controls and data.strip():
            for c in self._controls:
                c["text"] = True

    def _close_control(self, c):
        if not c["named"] and not c["text"]:
            self.unnamed.append(c["where"])

    def finish(self):
        self.close()
        while self._controls:
            self._close_control(self._controls.pop())
        self.forms += self._forms
        self._forms = []
        for f in self.fields:
            if f["id"] and f["id"] in self.label_for:
                f["named"] = True


def _issue(code: str, status: str, text: str, examples: list[str] | None = None) -> dict:
    out = {"code": code, "status": status, "text": text}
    if examples:
        out["examples"] = examples[:MAX_EXAMPLES]
        if len(examples) > MAX_EXAMPLES:
            out["more"] = len(examples) - MAX_EXAMPLES
    return out


def _finding(check: str, issues: list[dict], ok_text: str, data: dict) -> Finding:
    if not issues:
        return Finding(check, "ok", ok_text, data)
    status = max((i["status"] for i in issues), key=lambda s: ORDER[s])
    worst = sorted(issues, key=lambda i: -ORDER[i["status"]])
    text = "; ".join(i["text"] for i in worst[:2]) + (f"; {len(issues) - 2} more" if len(issues) > 2 else "")
    return Finding(check, status, text, {**data, "issues": worst})


def _search(p: _Page) -> Finding:
    issues, title, desc = [], _short(p.title, 200), (p.description or "").strip()
    if not title:
        issues.append(_issue("seo.title_missing", "warn", "no <title>: search results and browser tabs show only the address"))
    elif not 10 <= len(title) <= 70:
        issues.append(_issue("seo.title_length", "info", f"the title is {len(title)} characters; search results show about 50 to 60"))
    if not desc:
        issues.append(_issue("seo.description_missing", "warn", "no meta description: search engines choose a snippet themselves"))
    elif not 50 <= len(desc) <= 160:
        issues.append(_issue("seo.description_length", "info", f"the meta description is {len(desc)} characters; about 50 to 160 fits"))
    if p.h1 == 0:
        issues.append(_issue("seo.h1_missing", "warn", "no <h1>: the main topic of the page is not marked"))
    elif p.h1 > 1:
        issues.append(_issue("seo.h1_many", "info", f"{p.h1} <h1> headings; one main heading is clearer"))
    if "noindex" in (p.robots or "").lower():
        issues.append(_issue("seo.noindex", "warn", "robots meta says noindex: search engines are told not to list this page"))
    return _finding("seo", issues, "title, description and one main heading present",
                    {"title": title, "description_chars": len(desc), "h1": p.h1, "h1_text": _short(p.h1_text, 120),
                     "robots": p.robots})


def _zoom_blocked(viewport: str) -> bool:
    parts = dict(kv.split("=", 1) for kv in viewport.replace(" ", "").lower().replace(";", ",").split(",") if "=" in kv)
    if parts.get("user-scalable") in ("no", "0"):
        return True
    try:
        return float(parts.get("maximum-scale", "10")) < 2
    except ValueError:
        return False


def _access(p: _Page) -> Finding:
    issues = []
    if not p.lang:
        issues.append(_issue("access.lang_missing", "warn", "<html> has no lang: screen readers have to guess the language (WCAG 3.1.1)"))
    if p.no_alt:
        issues.append(_issue("access.img_alt", "warn", f"{len(p.no_alt)} image(s) without alt text (WCAG 1.1.1)", p.no_alt))
    unlabelled = [f for f in p.fields if not f["named"]]
    if unlabelled:
        hint = "; a placeholder is not a label" if any(f["placeholder"] for f in unlabelled) else ""
        issues.append(_issue("access.field_label", "warn", f"{len(unlabelled)} form field(s) without a label (WCAG 1.3.1){hint}",
                             [f["name"] for f in unlabelled]))
    if p.unnamed:
        issues.append(_issue("access.unnamed_control", "warn",
                             f"{len(p.unnamed)} link(s) or button(s) without readable text (WCAG 2.4.4)", p.unnamed))
    if p.viewport is None:
        issues.append(_issue("access.viewport_missing", "warn", "no viewport meta tag: phones show the desktop layout zoomed out"))
    elif _zoom_blocked(p.viewport):
        issues.append(_issue("access.zoom_blocked", "warn", "the viewport blocks zooming: people who need larger text cannot zoom (WCAG 1.4.4)"))
    return _finding("access", issues, "basic checks passed: language, alt text, field labels, link text, zoom",
                    {"images": p.images, "fields": len(p.fields),
                     "viewport": None if p.viewport is None else _short(p.viewport, 200),
                     "note": "static checks of one page, not a WCAG audit"})


def _forms(p: _Page, https: bool) -> Finding:
    with_password = [f for f in p.forms if f["password"]]
    if not p.forms and not p.loose_password:
        return Finding("forms", "info", "no forms on this page", {"forms": 0})
    issues = []
    if (with_password or p.loose_password) and not https:
        issues.append(_issue("forms.password_http", "fail", "a password field on a page served over plain HTTP: passwords travel unencrypted"))
    by_get = [f["action"] or "(the page itself)" for f in with_password if f["method"] == "get"]
    if by_get:
        issues.append(_issue("forms.password_get", "warn", "a form with a password uses GET: the password ends up in the address and in server logs", by_get))
    return _finding("forms", issues, f"{len(p.forms)} form(s), no password problems found",
                    {"forms": len(p.forms), "with_password": len(with_password) + p.loose_password})


def _weight(p: _Page, size: int) -> Finding:
    kb = round(size / 1000)
    stats = f"HTML {kb} KB · {p.scripts} scripts · {p.styles} stylesheets · {p.images} images"
    issues = []
    if size >= 1_000_000:
        issues.append(_issue("weight.html_large", "warn", "the HTML is over 1 MB (SiteDoctor stopped reading there)"))
    elif size > LARGE_HTML:
        issues.append(_issue("weight.html_large", "warn", f"the HTML is {kb} KB; over 500 KB slows the first view on phones"))
    if p.blocking:
        status = "warn" if len(p.blocking) >= BLOCKING_WARN else "info"
        issues.append(_issue("weight.blocking_scripts", status,
                             f"{len(p.blocking)} script(s) in <head> without async or defer delay the first paint", p.blocking))
    data = {"html_bytes": size, "scripts": p.scripts, "stylesheets": p.styles, "images": p.images}
    f = _finding("weight", issues, stats, data)
    if issues:
        f.summary = f"{stats}; {f.summary}"
    return f


def page_title(html: str) -> str:
    """Only the title: enough to recognise a page. Empty when there is none or it cannot be read."""
    p = _Page()
    try:
        p.feed(html[:50_000])
    except Exception:  # same rule as in analyse_page: broken HTML is never our crash
        return ""
    return _short(p.title, 200)


def analyse_page(html: str, url: str) -> list[Finding]:
    """Four findings for the final page: seo, access, forms, weight. `url` is the address after redirects."""
    p = _Page()
    try:
        p.feed(html)
        p.finish()
    except Exception as exc:  # html.parser is lenient; this guards the "a broken site never crashes us" rule
        return [Finding("seo", "info", f"the page could not be read as HTML ({type(exc).__name__})")]
    return [_search(p), _access(p), _forms(p, urlsplit(url).scheme == "https"), _weight(p, len(html.encode("utf-8", "replace")))]
