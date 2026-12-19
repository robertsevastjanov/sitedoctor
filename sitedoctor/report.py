"""Turn findings into Markdown, JSON or Prometheus text format."""
from __future__ import annotations

import json
from dataclasses import asdict

from .checks import ORDER, Finding

ICON = {"ok": "OK", "info": "info", "warn": "WARN", "fail": "FAIL"}


def overall(findings: list[Finding]) -> str:
    return max((f.status for f in findings), key=lambda s: ORDER[s], default="ok")


def exit_code(findings: list[Finding]) -> int:
    return ORDER[overall(findings)]


def _md(text: str) -> str:
    """Website-controlled text must not break the table or inject Markdown/HTML."""
    text = str(text).replace("\r", " ").replace("\n", " ").replace("<", "&lt;").replace(">", "&gt;")
    for ch in "\\`*_[]!|#":
        text = text.replace(ch, "\\" + ch)
    return text


def _label(value: str) -> str:
    """Prometheus label value escaping: backslash, double quote, newline."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def to_markdown(target: str, findings: list[Finding], when: str, changes: dict | None = None) -> str:
    lines = [f"# SiteDoctor report: {_md(target)}", "", f"Checked {when}. Overall: **{ICON[overall(findings)]}**", "",
             "| Check | Result | Details |", "|---|---|---|"]
    lines += [f"| {f.check} | {ICON[f.status]} | {_md(f.summary)} |" for f in findings]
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


def to_json(target: str, findings: list[Finding], when: str, changes: dict | None = None) -> str:
    out = {"target": target, "checked": when, "overall": overall(findings), "findings": [asdict(f) for f in findings]}
    if changes:
        out["changes"] = changes
    return json.dumps(out, indent=1, ensure_ascii=False)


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
