import csv
import io
import json

import pytest

from sitedoctor import advice, cli, report
from sitedoctor.checks import Finding
from sitedoctor.headers import analyse_headers

GOOD = {"Strict-Transport-Security": "max-age=31536000", "Content-Security-Policy": "default-src 'self'",
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"}


def by_check(findings):
    return {f.check: f for f in findings}


def test_good_headers_all_ok():
    assert {f.status for f in analyse_headers(GOOD, https=True)} == {"ok"}


def test_missing_headers():
    f = by_check(analyse_headers({}, https=True))
    assert f["hsts"].status == "fail"
    assert f["csp"].status == f["nosniff"].status == f["framing"].status == "warn"


def test_hsts_not_required_on_plain_http():
    assert "hsts" not in by_check(analyse_headers({}, https=False))


def test_csp_frame_ancestors_counts_as_framing_protection():
    f = by_check(analyse_headers({"content-security-policy": "frame-ancestors 'none'"}, https=False))
    assert f["framing"].status == "ok"


def test_disclosure():
    found = [f for f in analyse_headers({"X-Powered-By": "PHP/7.4", "Server": "nginx/1.18"}, https=False)
             if f.check == "disclosure"]
    assert [f.status for f in found] == ["warn", "info"]


def test_report_formats_and_exit_code():
    fs = [Finding("dns", "ok", "x"), Finding("tls", "warn", "y", {"days_left": 9}),
          Finding("latency", "ok", "z", {"median_ms": 120})]
    assert report.overall(fs) == "warn" and report.exit_code(fs) == 1
    assert "| tls | WARN | y |" in report.to_markdown("t", fs, "now")
    assert json.loads(report.to_json("t", fs, "now"))["overall"] == "warn"
    prom = report.to_prometheus("t", fs)
    assert 'sitedoctor_tls_days_left{target="t"} 9' in prom
    assert 'sitedoctor_check_status{target="t",check="tls"} 1' in prom


def test_diagnose_stops_at_dns_failure(monkeypatch):
    from sitedoctor import checks, cli
    monkeypatch.setattr(checks, "check_dns", lambda host: Finding("dns", "fail", "does not resolve"))
    assert [f.check for f in cli.diagnose("https://nope.invalid")] == ["dns"]


def test_diagnose_skips_latency_when_http_fails(http_base):
    from sitedoctor import cli
    checks_run = [f.check for f in cli.diagnose(http_base + "/missing", runs=3, allow_private=True)]
    assert "http" in checks_run and "latency" not in checks_run


def saved(**more):
    return {"target": "https://site.lv/", "checked": "2026-12-23 10:00 UTC", "findings": [
        {"check": "hsts", "status": "fail", "summary": "missing", "data": {}},
        {"check": "seo", "status": "warn", "summary": "1", "data": {"issues": [{"code": "seo.noindex", "status": "warn", "text": "t"}]}}], **more}


def test_a_report_read_back_is_the_same():
    data = json.loads(report.to_json("https://site.lv/", [Finding("dns", "ok", "found", {"ipv4": ["93.184.216.34"]})], "now", note="Sample data"))
    again = report.read_json(data)
    assert again["findings"] == data["findings"] and (again["target"], again["checked"], again["note"]) == ("https://site.lv/", "now", "Sample data")
    assert set(report.read_json({**saved(), "extra": "dropped"})) == {"target", "checked", "note", "findings"}


@pytest.mark.parametrize("data", [
    None, [], "text", {}, {"a": 1}, {"target": "x", "findings": []}, {"target": 5, "findings": saved()["findings"]},
    saved(findings=[{"check": "x", "status": "great", "summary": "s"}]), saved(findings=[{"check": "x", "status": "ok"}]),
    saved(findings=[{"check": "x", "status": "ok", "summary": "s", "data": [1]}]),
    saved(findings=[{"check": "seo", "status": "ok", "summary": "s", "data": {"issues": "many"}}]),
    saved(findings=[{"check": "seo", "status": "ok", "summary": "s", "data": {"issues": [{"code": "a"}]}}])])
def test_other_files_are_refused_with_a_sentence(data):
    with pytest.raises(ValueError, match="not a SiteDoctor JSON report"):
        report.read_json(data)


def test_a_site_cannot_steer_the_terminal(capsys, monkeypatch):
    """Escape sequences in a title or a header: visible in the printed report, never obeyed."""
    evil = "a\x1b]0;owned\x07b\x1b[2Jc\x9b31md\u202ee\x00\x7f"
    text = report.to_markdown("https://a.example/", [Finding("page", "warn", evil, {"issues": [{"code": "x", "status": "warn", "text": evil, "examples": [evil]}]})], "now")
    assert "owned" in text and not [c for c in text if c != "\n" and (ord(c) < 32 or 127 <= ord(c) < 160 or c == "\u202e")]
    assert "Rēķins, 5\u00a0€, ģimene 👩\u200d🌾" in report.to_markdown("https://a.example/", [Finding("page", "warn", "Rēķins, 5\u00a0€, ģimene 👩\u200d🌾", {})], "now")

    def fails(*a, **k):
        raise ValueError("no answer: " + evil)
        yield
    monkeypatch.setattr(cli, "iter_site", fails)
    monkeypatch.setattr(cli, "diagnose", lambda *a, **k: next(fails()))
    assert cli.main(["site", "https://a.example"]) == 2 and cli.main(["https://a.example"]) == 2
    assert "owned" in (err := capsys.readouterr().err) and "\x1b" not in err and "\x9b" not in err


def test_csv_has_one_line_per_problem_and_no_formulas():
    evil = saved()
    evil["findings"].append({"check": "disclosure", "status": "warn", "summary": "=HYPERLINK(1)", "data": {}})
    evil["findings"].append({"check": "future", "status": "warn", "summary": "=1+1", "data": {}})
    lines = list(csv.reader(io.StringIO(report.to_csv("@target", advice.rows(evil), "now"))))
    assert len(lines) == 5 and lines[0][:4] == ["no", "severity", "stage", "problem"] and [x[0] for x in lines[1:]] == ["1", "2", "3", "4"]
    assert not [cell for line in lines for cell in line if cell[:1] in ("=", "+", "-", "@")]


@pytest.mark.parametrize("evidence", ["x;=1+1;", "x; =1+1", 'x;"=1+1"', "x\t@SUM(1)", "a\r\n-1", " =1+1", "\uff1d1+1", "a, b;+1"])
def test_no_formula_starts_after_another_separator(evidence):
    evil = saved()
    evil["findings"].append({"check": "future", "status": "warn", "summary": evidence, "data": {}})
    text = report.to_csv("https://site.lv/", advice.rows(evil), "now")
    for delimiter in ",;\t":
        cells = [cell.strip(' "') for line in csv.reader(io.StringIO(text), delimiter=delimiter) for cell in line]
        assert not [cell for cell in cells if cell[:1] in tuple("=+-@\uff1d")], (delimiter, cells)


def test_a_long_run_of_separators_is_read_once():
    import time
    began = time.perf_counter()
    for text in ("\t" * 200_000, ' "' * 100_000, "; " * 100_000 + "=1"):
        report._cell(text)
    assert time.perf_counter() - began < 1


def test_a_check_name_from_a_file_cannot_carry_markup():
    for name in ("<img src=x>", "a|b", "A", "", "x" * 80, "links\n"):
        with pytest.raises(ValueError):
            report.read_json(saved(findings=[{"check": name, "status": "ok", "summary": "s"}]))
    assert "<b>" not in report.to_markdown("https://site.lv/", [Finding("<b>", "ok", "s")], "now")


def test_command_line_writes_csv(tmp_path, http_base):
    out = tmp_path / "problems.csv"
    code = cli.main([http_base + "/bare", "--allow-private", "--runs", "1", "--csv", str(out)])
    text = out.read_text(encoding="utf-8-sig")
    assert code == 1 and "Content-Security-Policy" in text and text.startswith("no,severity,")
