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


def to_markdown(target: str, findings: list[Finding], when: str) -> str:
    lines = [f"# SiteDoctor report: {target}", "", f"Checked {when}. Overall: **{ICON[overall(findings)]}**", "",
             "| Check | Result | Details |", "|---|---|---|"]
    lines += [f"| {f.check} | {ICON[f.status]} | {f.summary} |" for f in findings]
    return "\n".join(lines) + "\n"


def to_json(target: str, findings: list[Finding], when: str) -> str:
    return json.dumps({"target": target, "checked": when, "overall": overall(findings),
                       "findings": [asdict(f) for f in findings]}, indent=1, ensure_ascii=False)


def to_prometheus(target: str, findings: list[Finding]) -> str:
    """Text exposition format, readable by Prometheus' textfile collector and Grafana."""
    t = target.replace('"', "")
    lines = ["# HELP sitedoctor_check_status 0 ok, 1 warning, 2 failure", "# TYPE sitedoctor_check_status gauge"]
    lines += [f'sitedoctor_check_status{{target="{t}",check="{f.check}"}} {ORDER[f.status]}' for f in findings]
    by = {f.check: f.data for f in findings}
    if "days_left" in by.get("tls", {}):
        lines += ["# TYPE sitedoctor_tls_days_left gauge", f'sitedoctor_tls_days_left{{target="{t}"}} {by["tls"]["days_left"]}']
    if "median_ms" in by.get("latency", {}):
        lines += ["# TYPE sitedoctor_latency_median_ms gauge",
                  f'sitedoctor_latency_median_ms{{target="{t}"}} {by["latency"]["median_ms"]}']
    return "\n".join(lines) + "\n"
