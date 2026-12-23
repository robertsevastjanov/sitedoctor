"""Before/after demonstration on a fictional local shop (examples/demo-shop).

    python bench/demo_before_after.py                 # writes examples/demo-shop/report-*.md and .json
    python bench/demo_before_after.py --serve before  # keeps the shop running on http://127.0.0.1:8767/

The first mode serves both versions over HTTPS with a throw-away certificate on the same address, runs the
real checks on each and writes the comparison. Nothing leaves this computer. "Try sample" in the web page uses
the same shop (sitedoctor/sample.py).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sitedoctor import history, report  # noqa: E402
from sitedoctor.cli import iter_diagnose  # noqa: E402
from sitedoctor.sample import NOTE, SHOP, VERSIONS, Sample, Shop  # noqa: E402


def write_reports() -> None:
    sample, earlier, changes = Sample(), None, None
    for version in VERSIONS:
        with sample.serving(version) as s:
            findings = list(iter_diagnose(s.url, runs=3, context=s.context, policy=s.policy))
        when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        if earlier:
            changes = history.compare(earlier, json.loads(report.to_json(sample.url, findings, when)))
        text = report.to_json(sample.url, findings, when, changes, NOTE)
        (SHOP / f"report-{version}.json").write_text(text)
        (SHOP / f"report-{version}.md").write_text(report.to_markdown(sample.url, findings, when, changes, NOTE))
        earlier = json.loads(text)
        print(f"{version}: overall {report.overall(findings)}, {len(history.problems(earlier))} problems")
    print(f"fixed {len(changes['fixed'])}, new {len(changes['new'])}, still open {len(changes['open'])}")
    sample.stop()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--serve", choices=VERSIONS, help="keep one version running on http://127.0.0.1:8767/")
    a = ap.parse_args()
    if not a.serve:
        return write_reports()
    shop = Shop(("127.0.0.1", 8767), a.serve)
    print(f"demo shop ({a.serve}) on http://127.0.0.1:8767/ ; check it with: python3 -m sitedoctor serve --allow-private")
    shop.serve_forever()


if __name__ == "__main__":
    main()
