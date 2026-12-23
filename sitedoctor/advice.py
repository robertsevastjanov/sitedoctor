"""From findings to work: one row per problem, with the cause first, what to change and the exact text to copy.

The input is a report in the JSON form (`report.to_json`), so a live run and a file opened from disk take the same
way. Nothing here makes a request. Parts in [square brackets] are for a person to fill in: SiteDoctor does not know
what a picture shows. Rows use the keys of `history.problems`, so a table, a comparison and an exported file always
speak about the same problems.
"""
from __future__ import annotations

import re
from html import escape
from http import HTTPStatus
from urllib.parse import urlsplit

from . import history
from .checks import ORDER

STAGES = ("Name", "Connection", "Certificate", "Server", "Protection", "Page", "Speed")
STAGE = {"dns": "Name", "target": "Connection", "tcp": "Connection", "tls": "Certificate", "http": "Server",
         "hsts": "Protection", "csp": "Protection", "nosniff": "Protection", "framing": "Protection",
         "referrer": "Protection", "disclosure": "Protection", "seo": "Page", "access": "Page", "forms": "Page",
         "weight": "Page", "links": "Page", "latency": "Speed"}
STOPS = ("dns", "target", "tcp", "tls", "http")  # a failure here ends the way: nothing after it can work

HEADERS = {"hsts": ("Strict-Transport-Security", "max-age=31536000"),
           "csp": ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"),
           "nosniff": ("X-Content-Type-Options", "nosniff"),
           "framing": ("X-Frame-Options", "DENY"),
           "referrer": ("Referrer-Policy", "strict-origin-when-cross-origin")}

VIEWPORT = '<meta name="viewport" content="width=device-width, initial-scale=1">'


class _Run:
    """What the texts need to know about one run."""

    def __init__(self, report: dict):
        self.by = {}
        for f in report["findings"]:
            if f["check"] not in self.by or ORDER[f["status"]] > ORDER[self.by[f["check"]]["status"]]:
                self.by[f["check"]] = f
        self.when = report.get("checked") or "just now"
        self.problems = history.problems(report)
        self.issues = {i["code"]: i for f in report["findings"] for i in f["data"].get("issues") or []}
        http = self.data("http")
        self.target = report["target"]
        self.url = http.get("final_url") or self.target
        parts = urlsplit(self.url if "://" in self.url else "https://" + self.url)
        self.https = parts.scheme == "https"
        self.path = parts.path or "/"
        name = parts.hostname or ""
        self.host = name if re.fullmatch(r"[\w.-]+", name) else "example.com"
        self.h1, self.title = self.data("seo").get("h1_text") or "", self.data("seo").get("title") or ""

    def data(self, check: str) -> dict:
        return (self.by.get(check) or {}).get("data") or {}

    def text(self, check: str) -> str:
        return (self.by.get(check) or {}).get("summary") or ""

    def status(self, check: str) -> str | None:
        return (self.by.get(check) or {}).get("status")

    def message(self, check: str, what: str, ask: str) -> dict:
        """A letter to the people who run the server: facts first, one request, no guessing."""
        fine = [STAGE[c].lower() for c in ("dns", "tcp", "tls", "http") if self.status(c) in ("ok", "info")]
        works = f"These steps work: {', '.join(fine)}.\n" if fine else ""
        return snippet("Message to your host", f"Hello,\n\n{what}\nAddress: {self.target}\nChecked: {self.when}\n"
                                               f"Result: {self.text(check)}\n{works}\n{ask}\n\nThank you")


def snippet(where: str, one: str, all_: str | None = None) -> dict:
    return {"for": where, "one": one, "all": all_ or one}


def _attr(text: str) -> str:
    return escape(str(text), quote=True)


def _reason(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:  # a number outside the standard, such as 520
        return "Error"


# --- the way to the page: name, connection, certificate, server, speed -------------------------------------------

def _dns(r: _Run) -> dict:
    return {"title": "The name does not resolve", "where": r.host, "evidence": r.text("dns"),
            "now": ("NO ADDRESS", "The name has no server behind it", r.host), "after": ("RESOLVES", "", f"{r.host}  A  [server address]"),
            "why": "A browser first asks for the address behind the name. There is none, so nothing after this step can work.",
            "change": "Check the spelling first. If it is right, the domain has expired or has no A or AAAA record.",
            "snippets": [r.message("dns", f"the name {r.host} does not resolve.",
                                   "Please check that the domain is paid and active, and that it has an A or AAAA record "
                                   "for our web server.")]}


def _target(r: _Run) -> dict:
    return {"title": "Private address, not contacted", "where": r.host, "evidence": r.text("target"),
            "now": ("REFUSED", "A private or local address", r.host), "after": ("ALLOWED", "", "--allow-private"),
            "why": "SiteDoctor contacts only public addresses, so that no web page can use it to look into your network. "
                   "This is a rule of SiteDoctor, not a fault of the site.",
            "change": "To check a server of your own, stop SiteDoctor and start it with this choice.",
            "snippets": [snippet("Terminal", "python3 -m sitedoctor serve --allow-private")]}


def _tcp(r: _Run) -> dict:
    late = r.data("tcp").get("error") == "TimeoutError"
    port = urlsplit(r.url).port or (443 if r.https else 80) if "://" in r.url else 443
    return {"title": "The server does not answer in time" if late else "The server refuses the connection",
            "where": f"{r.host}:{port}", "evidence": r.text("tcp"),
            "now": ("TIMEOUT" if late else "NO ANSWER", "No connection within 5 seconds" if late else "Nothing accepts connections here",
                    f"{r.host}:{port}"),
            "after": ("OPEN", "", f"{r.host}:{port}"),
            "why": "The name is found, but nothing at that address accepts a connection. "
                   + ("A server that is down, a wrong address or a firewall that drops requests looks like this." if late else
                      "The web server is stopped, or a firewall closes the port."),
            "change": f"Start the web server and open port {port} in the firewall.",
            "snippets": [r.message("tcp", f"the server for {r.host} does not accept connections on port {port}.",
                                   f"Please check that the web server is running and that port {port} is open.")]}


def _tls(r: _Run) -> dict:
    text, data = r.text("tls"), r.data("tls")
    if r.status("tls") == "warn" and "protocol" in text:
        old = data.get("version") or "an old version"
        return {"title": "Old encryption version", "where": r.host, "evidence": text,
                "now": (str(old).upper(), "Browsers are giving it up", str(old)), "after": ("TLS 1.3", "", "TLS 1.2 and 1.3"),
                "why": "Current browsers refuse TLS 1.0 and 1.1, so part of the visitors cannot open the site.",
                "change": "Allow only TLS 1.2 and 1.3.",
                "snippets": [snippet("nginx", "ssl_protocols TLSv1.2 TLSv1.3;"),
                             snippet("Apache", "SSLProtocol -all +TLSv1.2 +TLSv1.3")]}
    days = data.get("days_left")
    if r.status("tls") == "warn":
        title, word, label = f"The certificate expires in {days} days", f"{days} DAYS", "Left until the site stops opening"
    elif "expired" in text:
        title, word, label = "The certificate has expired", "EXPIRED", "Browsers show a warning instead of the site"
    elif "mismatch" in text or "not valid for" in text:
        title, word, label = "The certificate is for another name", "WRONG NAME", "Browsers show a warning instead of the site"
    elif "self-signed" in text or "self signed" in text:
        title, word, label = "The certificate is self-signed", "SELF-SIGNED", "No authority vouches for it"
    elif "certificate" in text:
        title, word, label = "The certificate is not trusted", "NOT TRUSTED", "Browsers show a warning instead of the site"
    else:
        title, word, label = "The secure connection fails", "NO TLS", "The server and SiteDoctor could not agree"
    return {"title": title, "where": r.host, "evidence": text, "now": (word, label, r.host), "after": ("VALID", "", r.host),
            "why": "The certificate proves that visitors talk to this site and encrypts the traffic. When it fails, browsers "
                   "stop people before they see the page.",
            "change": "Renew or reinstall the certificate for this name, with its intermediate certificates, and switch on automatic renewal.",
            "snippets": [r.message("tls", f"{title[0].lower()}{title[1:]}: {r.host}.",
                                   "Please install a valid certificate for this name, including the intermediate "
                                   "certificates, and switch on automatic renewal.")]}


def _http(r: _Run) -> dict:
    text, data = r.text("http"), r.data("http")
    if r.status("http") == "warn":
        secure = f"https://{r.host}{r.path}"
        return {"title": "Plain HTTP is not redirected to HTTPS", "where": r.url, "evidence": "answers over http:// without a redirect",
                "now": ("HTTP", "Anyone on the same network can read it", r.url), "after": ("HTTPS", "", secure),
                "why": "Text, forms and passwords on a plain HTTP page can be read and changed on the way.",
                "change": "Send every plain HTTP request to the same address with https://.",
                "caution": "HTTPS has to work first, otherwise visitors land on an error.",
                "snippets": [snippet("nginx", f"server {{\n    listen 80;\n    server_name {r.host};\n"
                                              f"    return 301 https://$host$request_uri;\n}}"),
                             snippet("Apache", "RewriteEngine On\nRewriteCond %{HTTPS} off\n"
                                               "RewriteRule ^ https://%{HTTP_HOST}%{REQUEST_URI} [R=301,L]")]}
    status, error = data.get("status"), data.get("error")
    if isinstance(status, int):
        title, word, label = f"The page answers {status}", str(status), _reason(status)
        why = ("The server was reached, but it failed while it built the page." if status >= 500 else
               "The server was reached, but there is no page at this address." if status in (404, 410) else
               "The server was reached, but it does not let this request in.")
    elif data.get("blocked"):
        title, word, label = "The site redirects to an address that is not contacted", "BLOCKED", "Redirect to a private or unusual address"
        why = "Visitors are sent to an address inside a private network or to something that is not a web page."
    elif "redirects" in text and not error:
        title, word, label = "The site redirects in a circle", "LOOP", "More than 5 redirects"
        why = "Every address sends the browser to the next one, and none of them is a page."
    elif error == "TimeoutError":
        title, word, label = "The page does not arrive in time", "TIMEOUT", "No complete answer within 10 seconds"
        why = "The server accepted the connection and then did not finish its answer. Most visitors have left by then."
    else:
        title, word, label = "The server gives no usable answer", "NO ANSWER", "The request broke off"
        why = "The connection was made, but the request ended without a page."
    return {"title": title, "where": r.url, "evidence": text, "now": (word, label, r.url), "after": ("200 OK", "", r.url),
            "why": why, "change": "Look at the server log for this time: the cause is written there, not in the browser.",
            "snippets": [r.message("http", f"the page does not open: {label[0].lower()}{label[1:]}.",
                                   "Please look at the server log for this time and tell me the cause.")]}


def _latency(r: _Run) -> dict:
    d = r.data("latency")
    lost = (d.get("runs") or 0) - (d.get("ok_runs") or 0)
    if not d:
        title, word, label = "The page stopped answering", "NO ANSWER", "None of the repeated requests succeeded"
    elif lost:
        title, word, label = "Some requests get no answer", f"{lost} OF {d['runs']}", "Requests without an answer"
    else:
        title, word, label = "Slow answers", f"{d.get('median_ms')} MS", "Median time for one full answer"
    return {"title": title, "where": r.path, "evidence": r.text("latency"), "now": (word, label, r.path), "after": ("UNDER 1 S", "", r.path),
            "why": "The time covers the connection, the certificate and the whole answer, measured from this computer. "
                   "Pictures and scripts come on top of it.",
            "change": "Repeat from another network. If it stays slow, look at caching, database queries and where the server stands.",
            "snippets": [r.message("latency", "the page answers slowly or not every time.",
                                   "Please check caching and the load of the server at this time.")]}


# --- protection: response headers --------------------------------------------------------------------------------

HEADER_TEXT = {
    "hsts": ("Browsers may still try plain HTTP", "Without this rule a browser can open the site over plain HTTP first. On a "
             "shared network that first request can be read or changed.",
             "Send the header with every HTTPS answer.",
             "Only when every page works over HTTPS: browsers remember the rule for a year."),
    "csp": ("No content security policy", "If someone manages to put a script into a page, nothing stops the browser from running it.",
            "Start with this policy and add the other sites your pages really load from.",
            "A strict policy blocks inline scripts and files from other sites. Send it as "
            "Content-Security-Policy-Report-Only first and read the browser console."),
    "nosniff": ("Browsers may guess file types", "A browser that guesses can run an uploaded text or picture as a script.",
                "Send the header with every answer.", ""),
    "framing": ("Other sites can frame this page", "Under an invisible frame, visitors can be led to click your "
                "buttons without knowing it (clickjacking).",
                "Forbid frames.", "Use SAMEORIGIN instead of DENY if your own pages show this one in a frame."),
    "referrer": ("No referrer policy", "Current browsers pass only the site name to other sites. Older ones pass the full address, "
                 "with everything after the question mark.",
                 "State the rule yourself, so that every browser follows it.", ""),
}


def _lines(server: str, keys: list[str]) -> str:
    pairs = [HEADERS[k] for k in keys]
    if server == "nginx":
        return "\n".join(f'add_header {n} "{v}" always;' for n, v in pairs)
    if server == "Apache":
        return "\n".join(f'Header always set {n} "{v}"' for n, v in pairs)
    return "\n".join(["/*"] + [f"  {n}: {v}" for n, v in pairs])  # Netlify and Cloudflare Pages: a file named _headers


def _header(r: _Run, key: str) -> dict:
    name, value = HEADERS[key]
    title, why, change, caution = HEADER_TEXT[key]
    sent = (r.data(key).get(name.lower()) or "").strip()
    missing = [k for k in HEADERS if k in r.problems]
    return {"title": title, "where": "Response header", "evidence": f"{name}: {sent or 'not sent'}",
            "now": ("WRONG" if sent else "MISSING", "Sent with another value" if sent else "Not in the server's answer", f"{name}: {sent or 'not sent'}"),
            "after": ("SET", "", f"{name}: {value}"), "why": why, "change": change, "caution": caution,
            "items": [{"now": f"{HEADERS[k][0]}: {(r.data(k).get(HEADERS[k][0].lower()) or 'not sent')}",
                       "after": ": ".join(HEADERS[k]), "key": k} for k in missing],
            "snippets": [snippet(s, _lines(s, [key]), _lines(s, missing)) for s in ("nginx", "Apache", "_headers")]}


def _disclosure(r: _Run) -> dict:
    value = r.text("disclosure").split(": ", 1)[-1]
    if value.upper().startswith("PHP"):
        how = [snippet("php.ini", "expose_php = Off"), snippet("nginx", "fastcgi_hide_header X-Powered-By;")]
    elif value.lower().startswith("express"):
        how = [snippet("Express", 'app.disable("x-powered-by");'), snippet("nginx", "proxy_hide_header X-Powered-By;")]
    else:
        how = [snippet("nginx", "proxy_hide_header X-Powered-By;")]
    return {"title": "The server tells which software it runs", "where": "Response header", "evidence": f"X-Powered-By: {value}",
            "now": ("EXPOSED", "Sent to every visitor", f"X-Powered-By: {value}"), "after": ("HIDDEN", "", "X-Powered-By: not sent"),
            "why": "An exact version lets an attacker look up its known weaknesses.",
            "change": "Switch the header off. It has no use for visitors.",
            "snippets": how + [snippet("Apache", "Header always unset X-Powered-By")]}


# --- the page itself ---------------------------------------------------------------------------------------------

def _html(title, where, evidence, now, after, why, change, pairs, caution="") -> dict:
    """A change in the page's HTML. `pairs` = (as it is now, as it should be) for every element named by the check."""
    return {"title": title, "where": where, "evidence": evidence, "now": now, "after": after, "why": why, "change": change,
            "caution": caution, "items": [{"now": a, "after": b} for a, b in pairs],
            "snippets": [snippet("HTML", pairs[0][1], "\n".join(b for _, b in pairs))]}


def _seo(r: _Run, key: str) -> dict:
    if key == "seo.title_missing":
        new = f"<title>{escape(r.h1) or '[name of the page and of the site]'}</title>"
        return _html("The page has no title", "<head>", "no <title> element", ("NO TITLE", "Search results show only the address", "<title> not found"),
                     ("TITLE", "", new), "The title is the headline in search results and the name of the browser tab.",
                     "Add one title of 10 to 70 characters. " + ("The proposal is the page's own main heading: add what the page offers."
                                                                 if r.h1 else "Name the page and the site."), [("<title> not found", new)])
    if key == "seo.description_missing":
        new = '<meta name="description" content="[what this page offers and for whom, 50 to 160 characters]">'
        return _html("No description for search results", "<head>", "no meta description", ("NO TEXT", "Search engines pick a sentence themselves", "description not found"),
                     ("TEXT", "", new), "The description is the text under the headline in search results.",
                     "Write one or two sentences in place of the brackets.", [("description not found", new)])
    if key == "seo.h1_missing":
        new = f"<h1>{escape(r.title) or '[main topic of the page]'}</h1>"
        return _html("No main heading", "<body>", "no <h1> element", ("NO HEADING", "The topic of the page is not marked", "<h1> not found"),
                     ("HEADING", "", new), "Search engines and screen readers use the main heading to tell what the page is about.",
                     "Mark the main heading of the page as <h1>, once.", [("<h1> not found", new)])
    now = f'<meta name="robots" content="{_attr(r.data("seo").get("robots") or "noindex")}">'
    return _html("Hidden from search engines", "<head>", now, ("NOINDEX", "Search engines are told to leave this page out", now),
                 ("LISTED", "", "line removed"), "The page asks search engines not to list it. Often this line is left over from a test site.",
                 "Find this line and delete it, unless the page is meant to stay hidden.", [(now, now)]) | {"remove": True}


def _access(r: _Run, key: str) -> dict:
    issue = r.issues.get(key) or {}
    found = [str(x) for x in issue.get("examples") or []]
    total = len(found) + (issue.get("more") or 0)
    if key == "access.lang_missing":
        return _html("The language of the page is not set", "<html>", "<html> without lang", ("NO LANG", "Screen readers guess the language", "<html>"),
                     ("LANG", "", '<html lang="en">'), "A screen reader reads the text with the voice of a language. Without this it can pick the wrong one (WCAG 3.1.1).",
                     "Add the language of the text: en for English, lv for Latvian, ru for Russian.", [("<html>", '<html lang="en">')])
    if key == "access.img_alt":
        pairs = [(f'<img src="{_attr(x)}">', f'<img src="{_attr(x)}" alt="[what the picture shows]">') for x in found]
        return _html("Pictures without a text alternative", f"{total} picture{'s' * (total != 1)}", ", ".join(found),
                     (f"{total} × NO ALT", "Silent for people who cannot see them", pairs[0][0] if pairs else "<img>"),
                     ("ALT TEXT", "", pairs[0][1] if pairs else ""), "Screen readers read the alt text instead of the picture. It also shows when a picture does not load (WCAG 1.1.1).",
                     "Say in a few words what each picture shows. For pure decoration write alt=\"\".", pairs or [("<img>", '<img alt="[what the picture shows]">')])
    if key == "access.field_label":
        pairs = [(f'<input name="{_attr(x)}">', f'<label>[what to enter] <input name="{_attr(x)}"></label>') for x in found]
        return _html("Form fields without a label", f"{total} field{'s' * (total != 1)}", ", ".join(found),
                     (f"{total} × NO LABEL", "People do not hear what to enter", pairs[0][0] if pairs else "<input>"),
                     ("LABEL", "", pairs[0][1] if pairs else ""), "A placeholder disappears while typing and many screen readers do not read it (WCAG 1.3.1).",
                     "Put a label around each field. Keep the other attributes of the field.", pairs or [("<input>", "<label>[what to enter] <input></label>")])
    if key == "access.unnamed_control":
        pairs = [("<button></button>", '<button aria-label="[what it does]">') if x == "button" else
                 (f'<a href="{_attr(x)}"></a>', f'<a href="{_attr(x)}" aria-label="[where it leads]">') for x in found]
        return _html("Links or buttons without text", f"{total} element{'s' * (total != 1)}", ", ".join(found),
                     (f"{total} × NO NAME", "A screen reader only says “link”", pairs[0][0] if pairs else "<a>"),
                     ("NAMED", "", pairs[0][1] if pairs else ""), "An icon has no words. People who listen to the page do not learn where it leads (WCAG 2.4.4).",
                     "Name each one. For a link that holds only a picture, the alt text of the picture is enough.", pairs or [("<a>", '<a aria-label="[where it leads]">')])
    if key == "access.viewport_missing":
        return _html("No layout for phones", "<head>", "no viewport meta tag", ("NO VIEWPORT", "Phones show the desktop page, very small", "viewport not found"),
                     ("VIEWPORT", "", VIEWPORT), "Without this line a phone draws the page as wide as a desktop screen and shrinks it.",
                     "Add this line to the head.", [("viewport not found", VIEWPORT)])
    now = f'<meta name="viewport" content="{_attr(r.data("access").get("viewport") or "…")}">'
    return _html("Zooming is blocked", "<head>", now, ("LOCKED", "People who need larger text cannot zoom", now), ("ZOOM", "", VIEWPORT),
                 "The page forbids zooming on phones (WCAG 1.4.4).", "Replace the line. Nothing else changes.", [(now, VIEWPORT)])


def _forms(r: _Run, key: str) -> dict:
    if key == "forms.password_http":
        cause = _http(r) if r.status("http") == "warn" else {"snippets": []}
        return {"title": "A password travels without encryption", "where": "Form with a password", "evidence": f"password field on {r.url}",
                "now": ("PLAIN HTTP", "Anyone on the same network can read the password", r.url), "after": ("HTTPS", "", f"https://{r.host}{r.path}"),
                "why": "Everything typed into this form crosses the network as readable text.",
                "change": "Serve the page over HTTPS and redirect plain HTTP to it.", "snippets": cause["snippets"]}
    actions = [str(x) for x in (r.issues.get(key) or {}).get("examples") or []]
    known = [a for a in actions if not a.startswith("(")]
    pairs = [(f'<form method="get" action="{_attr(a)}">', f'<form method="post" action="{_attr(a)}">') for a in known] or \
            [('<form method="get">', '<form method="post">')]
    return _html("A password ends up in the address", f"Form {known[0]}" if known else "Form with a password", pairs[0][0],
                 ("GET", "The password becomes part of the address", pairs[0][0]), ("POST", "", pairs[0][1]),
                 "Addresses are kept in the browser history and in server logs, with the password in them.",
                 "Send the form with POST. The server has to accept POST at this address.", pairs)


def _weight(r: _Run, key: str) -> dict:
    d = r.data("weight")
    if key == "weight.html_large":
        size = f"{round((d.get('html_bytes') or 0) / 1000)} KB"
        return {"title": "The HTML is very large", "where": r.path, "evidence": f"{size} of HTML", "now": (size, "Before pictures and scripts", r.path),
                "after": ("UNDER 500 KB", "", r.path), "why": "A phone has to load and read all of it before it can show the page.",
                "change": "Look for pictures stored inside the HTML (data:), long inline scripts and hidden parts of the page.",
                "snippets": [snippet("Search the HTML for", "data:image")]}
    found = [str(x) for x in (r.issues.get(key) or {}).get("examples") or []]
    total = len(found) + ((r.issues.get(key) or {}).get("more") or 0)
    pairs = [(f'<script src="{_attr(x)}"></script>', f'<script src="{_attr(x)}" defer></script>') for x in found] or \
            [("<script src>", "<script src defer>")]
    return _html("Scripts hold back the first view", f"{total} scripts in <head>", ", ".join(found),
                 (f"{total} × WAIT", "The page stays white until they are loaded", pairs[0][0]), ("DEFER", "", pairs[0][1]),
                 "The browser stops drawing at each of these scripts until it has loaded and run it.",
                 "Add defer: the scripts load in the background and run in the same order after the page is read.", pairs,
                 "A script that writes into the page while it loads (document.write) cannot be deferred.")


KIND = {"a": "Broken link", "img": "Missing picture", "script": "Missing script", "link": "Missing stylesheet or icon",
        "iframe": "Broken frame", "source": "Missing media file"}


def _tag(link: dict, address: str) -> str:
    tag, text = link.get("tag", "a"), escape(str(link.get("text") or ""))
    if tag == "a" or tag not in KIND:  # a saved report can hold any word here
        return f'<a href="{_attr(address)}">{text or "[link text]"}</a>'
    return f'<{tag} {"href" if tag == "link" else "src"}="{_attr(address)}">'


def _links(r: _Run) -> dict:
    broken = [b for b in r.data("links").get("broken") or [] if isinstance(b, dict) and b.get("url")]
    out = []
    for b in broken:
        u = urlsplit(str(b["url"]))
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        status = b.get("status")
        proposal = b.get("proposal") if isinstance(b.get("proposal"), dict) else None
        reason = _reason(status) if isinstance(status, int) else \
            "No answer in time" if status == "TimeoutError" else "No usable answer"
        out.append({"tag": b.get("tag", "a"), "ref": b.get("ref") or path, "text": b.get("text") or "", "path": path,
                    "status": status, "word": str(status) if isinstance(status, int) else "TIMEOUT" if status == "TimeoutError" else "NO ANSWER",
                    "reason": reason, "kind": KIND.get(b.get("tag", "a"), "Broken link"), "proposal": proposal,
                    "now": _tag(b, b.get("ref") or path), "after": _tag(b, proposal["path"] if proposal else "[address that works]")})
    first = out[0] if out else {"kind": "Broken link", "word": "BROKEN", "reason": "", "path": r.path, "now": "", "after": "", "text": "", "proposal": None}
    many = len(out) > 1
    where = f"{len(out)} links and files" if many else f"“{first['text']}”" if first["text"] else first["kind"].split(" ")[-1].capitalize()
    return {"title": f"{len(out)} broken links" if many else first["kind"], "where": where,
            "evidence": ", ".join(f"{x['path']} ({x['word']})" for x in out[:3]) + (f" and {len(out) - 3} more" if len(out) > 3 else ""),
            "now": (first["word"], first["reason"], first["path"]), "after": ("200 OK", "", first["proposal"]["path"] if first["proposal"] else ""),
            "why": "People who follow it meet an error instead of the page. Search engines stop there too.",
            "change": "Point it to an address that works. SiteDoctor proposes the most similar working link on the same page: test it, then replace the link.",
            "items": [{"now": x["now"], "after": x["after"]} for x in out], "links": out, "working": r.data("links").get("working") or [],
            "snippets": [snippet("HTML", first["after"], "\n".join(x["after"] for x in out))]}


def _card(r: _Run, key: str) -> dict:
    if key in HEADERS:
        return _header(r, key)
    direct = {"dns": _dns, "target": _target, "tcp": _tcp, "tls": _tls, "http": _http, "latency": _latency,
              "disclosure": _disclosure, "links": _links}
    if key in direct:
        return direct[key](r)
    group = {"seo": _seo, "access": _access, "forms": _forms, "weight": _weight}.get(key.split(".")[0])
    if group and "." in key:
        return group(r, key)
    text = r.problems[key]["text"]  # a key from a newer or edited report: show what it says, promise nothing
    return {"title": text, "where": r.path, "evidence": text, "now": ("PROBLEM", "", text), "after": ("", "", ""),
            "why": "", "change": "", "snippets": []}


def _follows(r: _Run, key: str) -> tuple[str, str] | None:
    """(cause, how) when this problem goes away together with another one."""
    if key == "http" and r.status("tls") == "fail":
        return "tls", "Follows from"
    if key == "forms.password_http" and "http" in r.problems:
        return "http", "Follows from"
    if key == "framing" and "csp" in r.problems:
        return "csp", "Same change as"  # the proposed policy contains frame-ancestors
    return None


def rows(report: dict) -> list[dict]:
    """Every problem of a report, the cause first and what follows from it directly below."""
    r = _Run(report)
    order = {k: n for n, k in enumerate(r.problems)}
    out = {}
    for key, problem in r.problems.items():
        check = key.split(".")[0]
        card = _card(r, key)
        link = _follows(r, key)
        for side in ("now", "after"):
            word, label, code = card[side]
            card[side] = {"word": word, "label": label, "code": code}
        out[key] = {"key": key, "status": problem["status"], "stage": STAGE.get(check, "Page"), "items": [], "caution": "", "remove": False,
                    **card, "text": problem["text"], "more": (r.issues.get(key) or {}).get("more") or 0,
                    "follows": {"key": link[0], "how": link[1]} if link else None,
                    "root": problem["status"] == "fail" and key in STOPS and not link}
    for row in out.values():
        if row["follows"]:
            cause = out[row["follows"]["key"]]
            row["follows"]["title"] = cause["title"]
            cause["root"] = cause["root"] or row["follows"]["how"] == "Follows from"

    def rank(row):
        head = out[row["follows"]["key"]] if row["follows"] else row
        worst = max(ORDER[x["status"]] for x in out.values()
                    if x is head or (x["follows"] and x["follows"]["key"] == head["key"]))
        return -worst, STAGES.index(head["stage"]), order[head["key"]], row is not head, order[row["key"]]

    return sorted(out.values(), key=rank)


def not_checked(report: dict) -> list[str]:
    """What a good result does not say. The numbers come from this run."""
    r = _Run(report)
    stop = next((c for c in STOPS if r.status(c) == "fail"), None)
    out = []
    if stop:
        out.append(f"Everything after “{STAGE[stop]}”: the way stopped there.")
    links = r.data("links")
    if links.get("external_skipped"):
        n = links["external_skipped"]
        out.append(f"{n} link{'s' * (n != 1)} to other sites: SiteDoctor contacts only the site it checks.")
    left = (links.get("found") or 0) - (links.get("checked") or 0)
    if left > 0:
        out.append(f"{left} of {links['found']} links on this page: the limit is 40 links or 20 seconds.")
    if links.get("unreadable"):
        out.append(f"{links['unreadable']} link address{'es' * (links['unreadable'] != 1)} that cannot be read.")
    if not stop and "seo" not in r.by:
        out.append("The content of the page: the server's answer is not HTML.")
    return out + ["Other pages: this check is about one page. Site reads the whole website.",
                  "Content that JavaScript adds after loading, and pages behind a login.",
                  "Speed for real visitors: the times are measured from this computer.",
                  "Full accessibility (WCAG), legal and privacy rules."]


def view(report: dict, earlier: dict | None = None) -> dict:
    """Everything the working screens show about a run, and about its difference to an earlier one."""
    r = _Run(report)
    table = rows(report)
    changes = history.compare(earlier, report) if earlier else None
    if changes:
        before = {x["key"]: x for x in rows(earlier)}
        now = {x["key"]: x for x in table}
        place = {key: n for n, key in enumerate([*now, *before])}
        for group in ("fixed", "new", "open"):
            changes[group].sort(key=lambda item: place[item["key"]])  # the order of the table
            for item in changes[group]:
                row = now.get(item["key"]) or before[item["key"]]
                item |= {"title": row["title"], "stage": row["stage"], "where": row["where"]}
                item["was"] = before[item["key"]]["evidence"] if item["key"] in before else None
                item["now"] = now[item["key"]]["evidence"] if item["key"] in now else None
        changes["before"], changes["after"] = len(before), len(now)
    return {"page": {"host": urlsplit(r.url).netloc or r.target, "path": r.path, "url": r.url, "title": r.title, "h1": r.h1},
            "counts": {s: sum(x["status"] == s for x in table) for s in ("fail", "warn")},
            "rows": table, "not_checked": not_checked(report), "changes": changes}
