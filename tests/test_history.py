"""Comparing two runs: matched by key, not by summary text; wrong files are refused with a clear message."""
import json

import pytest

from sitedoctor import cli, history


def report(target, findings, checked="2026-12-18 10:00 UTC"):
    return {"target": target, "checked": checked, "findings": findings}


def f(check, status, summary="x", issues=None):
    return {"check": check, "status": status, "summary": summary, "data": {"issues": issues} if issues else {}}


def test_problems_uses_issue_codes_and_skips_info():
    r = report("a.lv", [f("csp", "warn"), f("tls", "ok"), f("disclosure", "info"),
                        f("seo", "warn", issues=[{"code": "seo.noindex", "status": "warn", "text": "noindex"},
                                                 {"code": "seo.h1_many", "status": "info", "text": "2 h1"}])])
    assert set(history.problems(r)) == {"csp", "seo.noindex"}


def test_fixed_new_and_still_open():
    old = report("https://a.lv", [f("csp", "warn"), f("links", "warn", "3 of 10 links broken"), f("hsts", "fail")])
    new = report("a.lv/", [f("csp", "ok"), f("links", "warn", "1 of 10 links broken"), f("hsts", "fail"),
                           f("referrer", "warn")])
    c = history.compare(old, new)
    assert [x["key"] for x in c["fixed"]] == ["csp"]
    assert [x["key"] for x in c["new"]] == ["referrer"]
    assert [x["key"] for x in c["open"]] == ["hsts", "links"]  # failures first
    assert c["open"][1]["text"] == "1 of 10 links broken"     # the current wording is shown
    assert c["since"] == "2026-12-18 10:00 UTC"


def test_other_site_or_not_a_report_is_refused():
    with pytest.raises(ValueError, match="is for https://other.lv"):
        history.compare(report("https://other.lv", []), report("https://a.lv", []))
    with pytest.raises(ValueError, match="not a SiteDoctor JSON report"):
        history.compare({"rows": []}, report("https://a.lv", []))


def test_cli_compare_writes_changes(http_base, tmp_path, capsys):
    earlier = tmp_path / "before.json"
    url = http_base + "/page-search"
    assert cli.main([url, "--runs", "0", "--allow-private", "--json", str(earlier)]) == 1
    out_md, out_json = tmp_path / "after.md", tmp_path / "after.json"
    cli.main([url, "--runs", "0", "--allow-private", "--compare", str(earlier), "--md", str(out_md), "--json", str(out_json)])
    md = out_md.read_text()
    assert "## Changes since" in md and "**Fixed: 0**" in md and "**New: 0**" in md
    assert "seo.title_missing" in [c["key"] for c in json.loads(out_json.read_text())["changes"]["open"]]
    capsys.readouterr()


def test_cli_compare_with_missing_file_stops_before_any_request(tmp_path, capsys):
    assert cli.main(["https://no-such-site.invalid", "--compare", str(tmp_path / "nope.json")]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_markdown_escapes_site_text_in_details():
    from sitedoctor.checks import Finding
    from sitedoctor.report import to_markdown
    bad = Finding("access", "warn", "1 image", {"issues": [{"code": "access.img_alt", "status": "warn",
                  "text": "1 image(s) without alt text", "examples": ["<script>x</script>|*"]}]})
    md = to_markdown("a.lv", [bad], "now")
    assert "<script>" not in md and "\\|\\*" in md
