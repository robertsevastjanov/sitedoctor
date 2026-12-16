import socket

from sitedoctor import checks
from sitedoctor.safety import LOCAL_ALLOWED as LOCAL
from conftest import trusting


def test_dns_resolves_localhost():
    f = checks.check_dns("localhost")
    assert f.status == "ok"
    assert "127.0.0.1" in f.data["ipv4"] or "::1" in f.data["ipv6"]


def test_dns_failure_is_a_result_not_an_exception():
    def broken(*a, **k):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
    f = checks.check_dns("nope.invalid", resolver=broken)
    assert f.status == "fail" and "does not resolve" in f.summary


def test_tcp_open_and_closed(http_base):
    port = int(http_base.rsplit(":", 1)[1])
    assert checks.check_tcp("127.0.0.1", port, policy=LOCAL).status == "ok"
    with socket.socket() as s:  # a port nobody listens on
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    assert checks.check_tcp("127.0.0.1", free, timeout=1, policy=LOCAL).status == "fail"


def test_http_ok_redirect_and_404(http_base):
    plain = checks.check_http(http_base + "/", policy=LOCAL)
    assert plain.data["status"] == 200 and plain.status == "warn"  # plain HTTP, never upgraded to HTTPS
    f = checks.check_http(http_base + "/old", policy=LOCAL)
    assert f.data["status"] == 200 and len(f.data["chain"]) == 2
    assert f.status == "warn" and "not redirected to HTTPS" in f.summary
    assert checks.check_http(http_base + "/missing", policy=LOCAL).status == "fail"


def test_too_many_redirects(http_base):
    f = checks.check_http(http_base + "/hop0", max_redirects=5, policy=LOCAL)
    assert f.status == "fail" and "more than 5 redirects" in f.summary


def test_latency_uses_median(http_base):
    f = checks.measure_latency(http_base + "/", runs=5, policy=LOCAL)
    assert f.data["ok_runs"] == 5
    assert f.data["min_ms"] <= f.data["median_ms"] <= f.data["max_ms"]


def test_untrusted_certificate_fails(tls_long):
    port, _ = tls_long
    f = checks.check_tls("localhost", port, policy=LOCAL)
    assert f.status == "fail" and "not trusted" in f.summary


def test_trusted_certificate_details(tls_long):
    port, crt = tls_long
    f = checks.check_tls("localhost", port, context=trusting(crt), policy=LOCAL)
    assert f.status == "ok"
    assert 195 <= f.data["days_left"] <= 200
    assert f.data["names"] == ["localhost"]
    assert f.data["version"] in ("TLSv1.2", "TLSv1.3")


def test_certificate_expiring_soon_warns(tls_short):
    port, crt = tls_short
    f = checks.check_tls("localhost", port, context=trusting(crt), policy=LOCAL)
    assert f.status == "warn" and "expires in" in f.summary


def test_https_request_through_tls(tls_long):
    port, crt = tls_long
    f = checks.check_http(f"https://localhost:{port}/secure", context=trusting(crt), policy=LOCAL)
    assert f.status == "ok" and f.data["headers"]["x-content-type-options"] == "nosniff"


def test_trust_store_is_found():
    # Without a CA bundle every HTTPS site looks broken (a false alarm seen on 2026-12-15).
    assert checks.trust_store() is not None
