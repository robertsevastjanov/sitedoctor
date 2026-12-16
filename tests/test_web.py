import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from sitedoctor.checks import Finding
from sitedoctor.web import make_handler


def fake_diagnose(url):
    yield Finding("dns", "ok", f"resolved {url}")
    yield Finding("tcp", "fail", "closed")


@pytest.fixture()
def web():
    server = ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = make_handler(port, diagnose=fake_diagnose)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield port
    server.shutdown()


def get(port, path, host=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", path, headers={"Host": host or f"127.0.0.1:{port}", **(headers or {})})
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read().decode()


def test_page_is_served_with_security_headers(web):
    status, headers, body = get(web, "/")
    assert status == 200 and "SITEDOCTOR." in body
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]


def test_findings_stream_as_json_lines(web):
    status, _, body = get(web, "/api/diagnose?url=site.lv", headers={"X-SiteDoctor": "1"})
    lines = [json.loads(x) for x in body.splitlines()]
    assert status == 200 and [x["check"] for x in lines] == ["dns", "tcp"]
    assert lines[0]["summary"] == "resolved site.lv"


def test_cross_site_call_without_header_is_refused(web):
    assert get(web, "/api/diagnose?url=site.lv")[0] == 403


def test_dns_rebinding_host_is_refused(web):
    assert get(web, "/", host="evil.example:80")[0] == 403
    assert get(web, "/api/diagnose?url=x", host="evil.example", headers={"X-SiteDoctor": "1"})[0] == 403


def test_bad_input_rejected(web):
    assert get(web, "/api/diagnose?url=", headers={"X-SiteDoctor": "1"})[0] == 400
    assert get(web, "/api/diagnose?url=a%20b", headers={"X-SiteDoctor": "1"})[0] == 400
