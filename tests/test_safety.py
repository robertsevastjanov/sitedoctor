"""Security behaviour: input validation, private-network policy (SSRF), address pinning, report escaping."""
import socket

import pytest

from sitedoctor import checks, cli, report
from sitedoctor.checks import Finding
from sitedoctor.safety import LOCAL_ALLOWED, PUBLIC_ONLY, NetworkPolicy, UnsafeTarget, is_public, normalise_url


@pytest.mark.parametrize("bad", ["", "   ", "ftp://example.com", "file:///etc/passwd", "javascript:alert(1)",
                                 "https://user:pw@example.com", "https://exa mple.com", "https://example.com\r\nX: y",
                                 "https://example.com:99999/", "https://:443/", "x" * 2001])
def test_bad_input_is_refused_before_any_network(bad):
    with pytest.raises(ValueError):
        normalise_url(bad)


def test_bare_domain_becomes_https():
    assert normalise_url(" example.com ") == "https://example.com"


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254",
                                "100.64.0.1", "0.0.0.0", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "224.0.0.1"])
def test_private_and_special_addresses_are_not_public(ip):
    assert not is_public(ip)


@pytest.mark.parametrize("ip", ["8.8.8.8", "35.157.26.135", "2606:4700:4700::1111"])
def test_public_addresses(ip):
    assert is_public(ip)


def fake_resolver(mapping):
    def resolve(host, port, proto=0):
        ip = mapping[host]
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return [(fam, socket.SOCK_STREAM, 6, "", (ip, port))]
    return resolve


def test_numeric_and_mixed_answers_are_refused():
    # decimal form of 127.0.0.1, and a name that answers with one public and one private address
    pol = NetworkPolicy(resolver=fake_resolver({"2130706433": "127.0.0.1"}))
    with pytest.raises(UnsafeTarget):
        pol.resolve("2130706433", 80)

    def mixed(host, port, proto=0):
        return [(socket.AF_INET, 1, 6, "", ("8.8.8.8", port)), (socket.AF_INET, 1, 6, "", ("192.168.0.1", port))]
    with pytest.raises(UnsafeTarget):
        NetworkPolicy(resolver=mixed).resolve("rebind.example", 80)


def test_real_decimal_ip_is_refused_by_default():
    with pytest.raises(UnsafeTarget):
        PUBLIC_ONLY.resolve("2130706433", 80)   # the system resolver turns this into 127.0.0.1


def test_local_target_refused_by_default_and_stops_the_journey(http_base):
    findings = cli.diagnose(http_base + "/secure", runs=0)
    assert [f.check for f in findings] == ["dns", "target"]
    assert findings[-1].status == "fail" and "--allow-private" in findings[-1].summary


class FirstHopOnly(NetworkPolicy):
    """Lets the test server ('localhost') through, then applies the real public-only rules: a stand-in for
    a public site that redirects into the private network."""
    def resolve(self, host, port):
        return ["127.0.0.1"] if host == "localhost" else PUBLIC_ONLY.resolve(host, port)


@pytest.mark.parametrize("path", ["/to-private", "/to-metadata", "/to-ftp"])
def test_redirects_into_private_network_or_other_schemes_are_blocked(http_base, path):
    port = http_base.rsplit(":", 1)[1]
    f = checks.check_http(f"http://localhost:{port}{path}", policy=FirstHopOnly())
    assert f.status == "fail" and f.summary.startswith("redirect blocked") and f.data["blocked"]
    assert len(f.data["chain"]) == 1   # the private address was never contacted


def test_connection_goes_to_the_checked_address(http_base):
    # 'pinned.test' does not exist in DNS; the request works only if the vetted address is used directly
    port = int(http_base.rsplit(":", 1)[1])
    pol = NetworkPolicy(allow_private=True, resolver=fake_resolver({"pinned.test": "127.0.0.1"}))
    status, headers, _ = checks._request(f"http://pinned.test:{port}/secure", 5, policy=pol)
    assert status == 200 and headers["x-content-type-options"] == "nosniff"


def test_body_read_is_capped():
    assert checks.MAX_BODY == 1_000_000


def test_hostile_header_text_is_escaped_in_reports(http_base):
    findings = cli.diagnose(http_base + "/hostile", runs=0, allow_private=True)
    md = report.to_markdown("t", findings, "now")
    assert "<img" not in md and "&lt;img" in md
    assert "\\| injected" in md          # a pipe from the site cannot open a new table column
    prom = report.to_prometheus('a"b\nc', [Finding("dns", "ok", "x")])
    assert 'target="a\\"b\\nc"' in prom


@pytest.mark.parametrize("path", ["/drip-body", "/drip-headers"])
def test_slow_drip_server_is_cut_off_at_the_deadline(http_base, path):
    import time
    start = time.perf_counter()
    with pytest.raises(OSError):   # TimeoutError is an OSError
        checks._request(http_base + path, 1.5, policy=LOCAL_ALLOWED)
    assert time.perf_counter() - start < 3.5


def test_invalid_port_in_a_redirect_is_a_refusal_not_a_crash():
    with pytest.raises(UnsafeTarget):
        checks._request("http://example.com:99999/", 2)


def test_cookies_are_not_copied_into_reports():
    assert checks._redact({"set-cookie": "session=secret", "a": "b"}) == {"set-cookie": "[hidden by SiteDoctor]", "a": "b"}


def test_markdown_image_and_heading_injection_is_neutralised():
    md = report.to_markdown("t", [Finding("disclosure", "warn", "a | b\n# H ![x](http://e.com/i.png)")], "now")
    assert "\n# H" not in md and "![x]" not in md and "\\| b" in md


def test_prometheus_line_injection_from_the_review():
    prom = report.to_prometheus('x"}\nfake_metric 1', [Finding("dns", "ok", "x")])
    assert not any(line.startswith("fake_metric") for line in prom.splitlines())


def test_missing_ssl_cert_file_is_ignored(monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", "/nonexistent/ca.pem")
    assert checks.trust_store() != "/nonexistent/ca.pem"
