import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from sitedoctor.checks import Finding
from sitedoctor.web import make_handler


def fake_diagnose(url, allow_private=False):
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


def test_foreign_origin_is_refused_even_with_header(web):
    assert get(web, "/api/diagnose?url=x", headers={"X-SiteDoctor": "1", "Origin": "https://evil.example"})[0] == 403


def test_own_origin_is_accepted(web):
    status, _, _ = get(web, "/api/diagnose?url=site.lv", headers={"X-SiteDoctor": "1", "Origin": f"http://127.0.0.1:{web}"})
    assert status == 200


def test_bad_input_returns_a_readable_line():
    import threading as th
    from http.server import ThreadingHTTPServer as S
    from sitedoctor.cli import iter_diagnose
    server = S(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = make_handler(port, diagnose=iter_diagnose)
    th.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, _, body = get(port, "/api/diagnose?url=ftp%3A%2F%2Fx", headers={"X-SiteDoctor": "1"})
        line = json.loads(body.splitlines()[0])
        assert status == 200 and line["check"] == "input" and "http" in line["summary"]
    finally:
        server.shutdown()


def test_parallel_limit_returns_429():
    import threading as th
    from http.server import ThreadingHTTPServer as S
    gate, started = th.Event(), th.Semaphore(0)

    def slow(url, allow_private=False):
        started.release()
        gate.wait(5)
        yield Finding("dns", "ok", "late")

    server = S(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = make_handler(port, diagnose=slow)
    th.Thread(target=server.serve_forever, daemon=True).start()
    hold = [th.Thread(target=get, args=(port, "/api/diagnose?url=a", None, {"X-SiteDoctor": "1"})) for _ in range(2)]
    try:
        for t in hold:
            t.start()
        assert started.acquire(timeout=5) and started.acquire(timeout=5)
        assert get(port, "/api/diagnose?url=b", headers={"X-SiteDoctor": "1"})[0] == 429
    finally:
        gate.set()
        for t in hold:
            t.join(5)
        server.shutdown()
