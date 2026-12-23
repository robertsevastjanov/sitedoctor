"""Turn findings into Markdown, JSON, CSV or Prometheus text format, and read a JSON report back."""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict

from .checks import ORDER, Finding
from .safety import MAX_URL

ICON = {"ok": "OK", "info": "info", "warn": "WARN", "fail": "FAIL"}


def overall(findings: list[Finding]) -> str:
    return max((f.status for f in findings), key=lambda s: ORDER[s], default="ok")


def exit_code(findings: list[Finding]) -> int:
    return ORDER[overall(findings)]


# Control characters: a terminal obeys them (colours, window title, clearing the screen). Direction marks: they show a text
# in another order than it is written.
HIDDEN = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]")


def plain(text) -> str:
    """One line of a website's text that is safe to print: what a terminal would obey becomes visible instead."""
    return HIDDEN.sub("\ufffd", re.sub(r"[\t\r\n]", " ", str(text)))


def _md(text: str) -> str:
    """Website-controlled text must not break the table, inject Markdown/HTML or steer the terminal it is printed in."""
    text = plain(text).replace("<", "&lt;").replace(">", "&gt;")
    for ch in "\\`*_[]!|#":
        text = text.replace(ch, "\\" + ch)
    return text


def _label(value: str) -> str:
    """Prometheus label value escaping: backslash, double quote, newline."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def to_markdown(target: str, findings: list[Finding], when: str, changes: dict | None = None, note: str = "") -> str:
    lines = [f"# SiteDoctor report: {_md(target)}", "", f"Checked {_md(when)}. Overall: **{ICON[overall(findings)]}**", ""]
    lines += [_md(note), ""] if note else []
    lines += ["| Check | Result | Details |", "|---|---|---|"]
    lines += [f"| {_md(f.check)} | {ICON[f.status]} | {_md(f.summary)} |" for f in findings]
    details = [(f, i) for f in findings for i in (f.data or {}).get("issues", [])]
    if details:
        lines += ["", "## Page details", ""]
        for f, i in details:
            ex = f" (for example: {_md(', '.join(i['examples']))})" if i.get("examples") else ""
            lines.append(f"- {ICON[i['status']]} {_md(i['text'])}{ex}")
    if changes:
        lines += ["", f"## Changes since {_md(changes['since'])}", ""]
        for title, key in (("Fixed", "fixed"), ("New", "new"), ("Still open", "open")):
            items = changes[key]
            lines.append(f"**{title}: {len(items)}**")
            lines += [f"- {ICON[c['status']]} {_md(c['text'])}" for c in items]
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def to_json(target: str, findings: list[Finding], when: str, changes: dict | None = None, note: str = "") -> str:
    out = {"target": target, "checked": when, "overall": overall(findings), "findings": [asdict(f) for f in findings]}
    if note:
        out["note"] = note
    if changes:
        out["changes"] = changes
    return json.dumps(out, indent=1, ensure_ascii=False)


def _link(item: dict) -> dict:
    """A link of a saved report: known fields of the right kind, nothing else."""
    out = {k: item[k][:MAX_URL] for k in ("url", "ref", "path", "text") if isinstance(item.get(k), str)}
    if "tag" in item:
        out["tag"] = item["tag"] if item["tag"] in ("a", "img", "script", "link", "iframe", "source") else "a"
    if isinstance(item.get("status"), (int, str)):
        out["status"] = item["status"] if isinstance(item["status"], int) else item["status"][:100]
    if isinstance(item.get("alike"), (int, float)):
        out["alike"] = item["alike"]
    if isinstance(item.get("proposal"), dict) and isinstance(item["proposal"].get("path"), str):
        proposal = _link(item["proposal"] | {"proposal": None})
        out["proposal"] = {k: v for k, v in proposal.items() if k != "tag"}
    return out


CHECK_NAME = re.compile(r"[a-z][a-z0-9_.-]{0,59}")


def read_json(data) -> dict:
    """Check a report that comes back from a browser or a file before anything is built from it: only the known
    fields are kept. Raises ValueError with a sentence a person can act on."""
    def bad():
        return ValueError("this is not a SiteDoctor JSON report")

    def text(value, limit=2000):
        if not isinstance(value, str):
            raise bad()
        return value[:limit]

    if not isinstance(data, dict) or not isinstance(data.get("findings"), list) or not data["findings"]:
        raise bad()
    findings = []
    for f in data["findings"][:100]:
        if not isinstance(f, dict) or f.get("status") not in ORDER or not isinstance(f.get("data") or {}, dict):
            raise bad()
        if not CHECK_NAME.fullmatch(text(f.get("check"), 100)):
            raise bad()
        extra = dict(f.get("data") or {})
        issues = extra.get("issues")
        if issues is not None:
            if not isinstance(issues, list):
                raise bad()
            clean = []
            for i in issues[:100]:
                if not isinstance(i, dict) or i.get("status") not in ORDER or not isinstance(i.get("examples") or [], list):
                    raise bad()
                clean.append({"code": text(i.get("code"), 100), "status": i["status"], "text": text(i.get("text"))})
                if i.get("examples"):
                    clean[-1]["examples"] = [str(x)[:200] for x in i["examples"][:20]]
                if isinstance(i.get("more"), int):
                    clean[-1]["more"] = i["more"]
            extra["issues"] = clean
        for key in ("broken", "working"):
            if key in extra:
                if not isinstance(extra[key], list):
                    raise ValueError("this report has been changed and cannot be read")
                extra[key] = [_link(x) for x in extra[key][:200] if isinstance(x, dict)]
        findings.append({"check": text(f.get("check"), 100), "status": f["status"], "summary": text(f.get("summary")), "data": extra})
    return {"target": text(data.get("target")), "checked": text(data.get("checked") or "", 100),
            "note": text(data.get("note") or "", 200), "findings": findings}


FORMULA = frozenset("=+-@\uff1d\uff0b\uff0d\uff20")
MAX_CELL = 10_000


def _cell(value) -> str:
    """A spreadsheet runs a cell that starts like a formula; the text comes from the site, so it is defused. A cell can
    start at the beginning and after a semicolon or a tab too: a spreadsheet set to another language splits the file
    there, and blanks or quotes in between do not stop a formula. One pass, however the text is written."""
    out, start = [], True
    for ch in str(value)[:MAX_CELL]:
        if start and ch in FORMULA:
            out.append("'")
            start = False
        elif ch in ";\t\r\n":
            start = True
        elif not ch.isspace() and ch != '"':
            start = False
        out.append(ch)
    return "".join(out)


def to_csv(target: str, rows: list[dict], when: str) -> str:
    """One line per problem (rows from `advice.rows`), for a spreadsheet or a ticket system."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["no", "severity", "stage", "problem", "where", "evidence", "what to change", "follows from", "key", "address", "checked"])
    for n, r in enumerate(rows, 1):
        w.writerow([n] + [_cell(x) for x in (ICON[r["status"]], r["stage"], r["title"], r["where"], r["evidence"], r["change"],
                                             (r["follows"] or {}).get("title", ""), r["key"], target, when)])
    return out.getvalue()


def to_prometheus(target: str, findings: list[Finding]) -> str:
    """Text exposition format, readable by Prometheus' textfile collector and Grafana."""
    t = _label(target)
    lines = ["# HELP sitedoctor_check_status 0 ok, 1 warning, 2 failure", "# TYPE sitedoctor_check_status gauge"]
    lines += [f'sitedoctor_check_status{{target="{t}",check="{f.check}"}} {ORDER[f.status]}' for f in findings]
    by = {f.check: f.data for f in findings}
    if "days_left" in by.get("tls", {}):
        lines += ["# TYPE sitedoctor_tls_days_left gauge", f'sitedoctor_tls_days_left{{target="{t}"}} {by["tls"]["days_left"]}']
    if "median_ms" in by.get("latency", {}):
        lines += ["# TYPE sitedoctor_latency_median_ms gauge",
                  f'sitedoctor_latency_median_ms{{target="{t}"}} {by["latency"]["median_ms"]}']
    return "\n".join(lines) + "\n"
