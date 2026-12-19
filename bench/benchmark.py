"""Fault-detection benchmark: local sites with KNOWN faults; does SiteDoctor find each one, and only those?

    .venv/bin/python bench/benchmark.py --label baseline

Measures: detection rate (expected faults found), false alarms (problems reported that are not planted),
time per diagnosis. No internet needed. Results go to bench/results/<date>-<label>.{json,md}.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import servers  # noqa: E402
from sitedoctor.cli import diagnose  # noqa: E402

PROBLEM = {"warn", "fail"}


def scenarios():
    tmp = servers.tempdir()
    key, crt = servers.make_cert(tmp, 200)
    skey, scrt = servers.make_cert(tmp, 10)
    plain = servers.http_server().server_address[1]
    good = servers.tls_server(key, crt).server_address[1]
    short = servers.tls_server(skey, scrt).server_address[1]
    ok, soon = servers.trusting(crt), servers.trusting(scrt)
    # (name, url, ssl context, expected problem checks); expected is exactly what was planted
    return [
        ("healthy site", f"https://localhost:{good}/site-ok", ok, set()),
        ("untrusted certificate", f"https://localhost:{good}/secure", None, {"tls", "http"}),
        ("certificate expires in 10 days", f"https://localhost:{short}/secure", soon, {"tls"}),
        ("page not found (404)", f"https://localhost:{good}/missing", ok, {"http"}),
        ("redirect loop", f"https://localhost:{good}/loop-a", ok, {"http"}),
        ("plain HTTP, no HTTPS redirect", f"http://127.0.0.1:{plain}/secure", None, {"http"}),
        ("server not listening", f"https://localhost:{servers.free_port()}/", ok, {"tcp"}),
        ("domain does not resolve", "https://no-such-site.invalid/", ok, {"dns"}),
        ("no security headers", f"https://localhost:{good}/bare", ok, {"hsts", "csp", "nosniff", "framing", "referrer"}),
        ("stack disclosed in headers", f"https://localhost:{good}/leaky", ok, {"disclosure"}),
        ("broken internal links", f"https://localhost:{good}/site-broken-links", ok, {"links"}),
        ("no title, description or main heading", f"https://localhost:{good}/page-search", ok, {"seo"}),
        ("noindex left from staging", f"https://localhost:{good}/page-noindex", ok, {"seo"}),
        ("image without alt, field without label, empty link", f"https://localhost:{good}/page-access", ok, {"access"}),
        ("password form sent with GET", f"https://localhost:{good}/login-get", ok, {"forms"}),
        ("login form over plain HTTP", f"http://127.0.0.1:{plain}/login-post", None, {"http", "forms"}),
        ("five render-blocking scripts", f"https://localhost:{good}/page-heavy", ok, {"weight"}),
    ]


def run(label: str) -> dict:
    rows = []
    for name, url, ctx, expected in scenarios():
        start = time.perf_counter()
        findings = diagnose(url, runs=3, context=ctx, allow_private=True)  # local fixtures
        ms = round((time.perf_counter() - start) * 1000)
        found = {f.check for f in findings if f.status in PROBLEM}
        rows.append({"scenario": name, "expected": sorted(expected), "found": sorted(found),
                     "missed": sorted(expected - found), "false_alarms": sorted(found - expected), "ms": ms})
    planted = sum(len(r["expected"]) for r in rows)
    missed = sum(len(r["missed"]) for r in rows)
    summary = {
        "label": label, "date": date.today().isoformat(), "scenarios": len(rows),
        "faults_planted": planted, "faults_detected": planted - missed,
        "detection_rate": round((planted - missed) / planted, 3),
        "false_alarms": sum(len(r["false_alarms"]) for r in rows),
        "scenarios_fully_correct": sum(not r["missed"] and not r["false_alarms"] for r in rows),
        "median_ms": sorted(r["ms"] for r in rows)[len(rows) // 2],
    }
    return {"summary": summary, "rows": rows}


def to_md(result: dict) -> str:
    s = result["summary"]
    out = [f"# SiteDoctor fault benchmark: {s['label']} ({s['date']})", "",
           f"Detected **{s['faults_detected']}/{s['faults_planted']}** planted faults "
           f"({s['detection_rate']:.0%}), **{s['false_alarms']}** false alarms, "
           f"{s['scenarios_fully_correct']}/{s['scenarios']} scenarios fully correct, median {s['median_ms']} ms.", "",
           "| Scenario | Expected | Missed | False alarms | ms |", "|---|---|---|---|---|"]
    for r in result["rows"]:
        out.append(f"| {r['scenario']} | {', '.join(r['expected']) or '-'} | {', '.join(r['missed']) or '-'} | "
                   f"{', '.join(r['false_alarms']) or '-'} | {r['ms']} |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    res = run(a.label)
    stem = ROOT / "bench" / "results" / f"{res['summary']['date']}-{a.label}"
    # not with_suffix(): a label such as "v0.2.1" already contains a dot
    Path(f"{stem}.json").write_text(json.dumps(res, indent=1))
    Path(f"{stem}.md").write_text(to_md(res))
    print(to_md(res))
