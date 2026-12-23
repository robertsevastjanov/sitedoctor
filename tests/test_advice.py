"""From findings to rows: a cause first, a text to copy for every problem, and nothing from a site as markup."""
import re
from pathlib import Path

import pytest

from sitedoctor import advice, page
from sitedoctor.cli import diagnose
from sitedoctor.report import read_json, to_json

CHECKS = ["dns", "target", "tcp", "tls", "http", "hsts", "csp", "nosniff", "framing", "referrer", "disclosure", "links", "latency"]
CODES = sorted({code for code, status in re.findall(r'_issue\("([\w.]+)", "?(\w+)', Path(page.__file__).read_text()) if status != "info"})


def report(*findings, target="https://site.lv/"):
    return {"target": target, "checked": "2026-12-23 10:00 UTC", "findings": [
        {"check": check, "status": status, "summary": summary, "data": data} for check, status, summary, data in findings]}


def ran(url, **more):
    return read_json(__import__("json").loads(to_json(url, diagnose(url, runs=0, allow_private=True, **more), "2026-12-23 10:00 UTC")))


def test_the_list_of_codes_is_read_from_the_engine():
    assert len(CODES) >= 12 and "access.img_alt" in CODES and "forms.password_http" in CODES


@pytest.mark.parametrize("key", CHECKS + CODES)
def test_every_problem_of_the_engine_has_a_card(key):
    data = {"issues": [{"code": key, "status": "warn", "text": "raw text", "examples": ["/x"]}]} if "." in key else {}
    if key == "links":
        data = {"broken": [{"url": "https://site.lv/gone", "tag": "a", "ref": "/gone", "text": "Old", "status": 404, "proposal": None}]}
    around = [("http", "warn", "answers over http:// without a redirect", {})] if key == "forms.password_http" else []  # never without it
    row = next(r for r in advice.rows(report(*around, (key.split(".")[0], "fail", "raw text", data))) if r["key"] == key)
    assert row["title"] != "raw text" and row["stage"] in advice.STAGES
    assert row["evidence"] and row["why"] and row["change"] and row["now"]["word"]
    assert row["snippets"] and all(s["one"].strip() and s["all"].strip() for s in row["snippets"])


def test_the_cause_comes_first_and_the_consequence_below_it(tls_long):
    port, _ = tls_long
    rows = advice.rows(ran(f"https://localhost:{port}/secure"))
    assert [(r["key"], r["root"]) for r in rows] == [("tls", True), ("http", False)]
    assert rows[1]["follows"] == {"key": "tls", "how": "Follows from", "title": rows[0]["title"]}


def test_a_warning_can_be_the_cause_of_a_failure(http_base):
    rows = advice.rows(ran(http_base + "/login-post"))
    assert [(r["key"], r["status"], r["root"]) for r in rows] == [("http", "warn", True), ("forms.password_http", "fail", False)]


def test_one_change_that_repairs_two_problems(http_base):
    rows = {r["key"]: r for r in advice.rows(ran(http_base + "/bare"))}
    assert rows["framing"]["follows"]["key"] == "csp" and not rows["csp"]["root"]
    assert "frame-ancestors" in rows["csp"]["snippets"][0]["one"]


def test_text_to_copy_is_escaped():
    evil = '"><script>alert(1)</script>'
    link = {"url": "https://site.lv/a", "tag": "a", "ref": evil, "text": evil, "status": 404, "proposal": None}
    row, = advice.rows(report(("links", "warn", "1 of 1", {"broken": [link], "working": []})))
    for text in (row["links"][0]["now"], row["snippets"][0]["one"]):
        assert "<script>" not in text and "&lt;script&gt;" in text


def test_a_link_without_a_similar_one_gets_no_invented_address():
    link = {"url": "https://site.lv/gone", "tag": "a", "ref": "/gone", "text": "Old", "status": 404, "proposal": None}
    row, = advice.rows(report(("links", "warn", "1 of 1", {"broken": [link], "working": []})))
    assert row["links"][0]["proposal"] is None and "[address that works]" in row["snippets"][0]["one"]


def test_an_unknown_problem_is_shown_as_it_is():
    row, = advice.rows(report(("future", "warn", "something new", {})))
    assert row["title"] == "something new" and row["snippets"] == [] and row["change"] == ""


def test_a_good_result_says_what_was_not_checked(http_base):
    good = advice.not_checked(ran(http_base + "/site-ok"))
    assert any("one page" in t for t in good) and any("WCAG" in t for t in good)
    stopped = advice.not_checked(ran("https://no-such-site.invalid/"))
    assert stopped[0].startswith("Everything after “Name”")
    assert any("1 link to other sites" in t for t in advice.not_checked(ran(http_base + "/site-broken-links")))


def test_a_tag_from_a_saved_report_cannot_become_markup():
    evil = report(("links", "warn", "1 broken", {"broken": [
        {"url": "https://site.lv/x", "tag": "script src=//evil.example></script><b", "text": "t", "status": 404},
        {"url": "https://site.lv/y", "tag": ["a"], "text": 5, "status": 404}], "working": []}))
    text = __import__("json").dumps(advice.rows(read_json(evil)), default=str)
    assert "evil.example" not in text and "<b" not in text
