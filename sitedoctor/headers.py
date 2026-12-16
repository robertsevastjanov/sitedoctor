"""Security header review.

Rules follow the MDN HTTP Observatory and OWASP Secure Headers Project recommendations (used as
references; no code copied): https://github.com/mdn/mdn-http-observatory (MPL-2.0),
https://github.com/OWASP/secure-headers-project (Apache-2.0).
"""
from __future__ import annotations

import re

from .checks import Finding


def analyse_headers(headers: dict[str, str], https: bool) -> list[Finding]:
    h = {k.lower(): v for k, v in headers.items()}
    out: list[Finding] = []

    if https:
        if "strict-transport-security" in h:
            out.append(Finding("hsts", "ok", "Strict-Transport-Security present", {"value": h["strict-transport-security"]}))
        else:
            out.append(Finding("hsts", "fail", "Strict-Transport-Security missing: browsers may still try plain HTTP",
                               {"strict-transport-security": None}))

    csp = h.get("content-security-policy")
    out.append(Finding("csp", "ok", "Content-Security-Policy present", {"value": csp}) if csp else
               Finding("csp", "warn", "Content-Security-Policy missing: no second line of defence against XSS",
                       {"content-security-policy": None}))

    nosniff = h.get("x-content-type-options", "").strip().lower() == "nosniff"
    out.append(Finding("nosniff", "ok" if nosniff else "warn",
                       "X-Content-Type-Options: nosniff" if nosniff else "X-Content-Type-Options: nosniff missing",
                       {"x-content-type-options": h.get("x-content-type-options")}))

    framed = "x-frame-options" in h or (csp and "frame-ancestors" in csp)
    out.append(Finding("framing", "ok" if framed else "warn",
                       "clickjacking protection present" if framed else
                       "no X-Frame-Options or CSP frame-ancestors: the page can be framed (clickjacking)",
                       {"x-frame-options": h.get("x-frame-options"),
                        "csp frame-ancestors": next((d.strip() for d in (csp or "").split(";")
                                                     if d.strip().startswith("frame-ancestors")), None)}))

    out.append(Finding("referrer", "ok" if "referrer-policy" in h else "warn",
                       "Referrer-Policy present" if "referrer-policy" in h else "Referrer-Policy missing",
                       {"referrer-policy": h.get("referrer-policy")}))

    if "x-powered-by" in h:
        out.append(Finding("disclosure", "warn", f"X-Powered-By reveals the stack: {h['x-powered-by']}"))
    if re.search(r"\d", h.get("server", "")):
        out.append(Finding("disclosure", "info", f"Server header shows a version: {h['server']}"))
    return out
