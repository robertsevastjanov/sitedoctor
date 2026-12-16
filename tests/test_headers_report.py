import json

from sitedoctor import report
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
