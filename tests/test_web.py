import http.client
import json
import re
import socket
import threading
import time
from http.server import ThreadingHTTPServer
from urllib.parse import quote

import pytest

import servers
from sitedoctor.checks import Finding
from sitedoctor.sample import NOTE, Sample
from sitedoctor.web import MAX_POST, STATIC, make_handler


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
    assert status == 200 and "<b>SiteDoctor</b>" in body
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


# --- the working screens: files, sample, path test, report, cancel ------------------------------------------------

def start(**how):
    server = ThreadingHTTPServer(("127.0.0.1", 0), None)
    server.daemon_threads = True
    port = server.server_address[1]
    server.RequestHandlerClass = make_handler(port, **how)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, port


@pytest.fixture()
def real():
    """SiteDoctor as a person starts it: the real check, the normal rules, its own sample shop."""
    shop = Sample()
    server, port = start(sample=shop)
    yield port, shop
    server.shutdown()
    shop.stop()


OURS = {"X-SiteDoctor": "1"}


def api(port, path):
    status, headers, body = get(port, path, headers=OURS)
    return status, headers, [json.loads(line) for line in body.splitlines()]


def post(port, body, headers=OURS, path="/api/report"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("POST", path, body=body if isinstance(body, (str, bytes)) else json.dumps(body),
              headers={"Host": f"127.0.0.1:{port}", **headers})
    r = c.getresponse()
    text = r.read().decode()
    return r.status, json.loads(text) if text.startswith("{") else text


def test_page_runs_only_its_own_files(web):
    _, headers, body = get(web, "/")
    policy = headers["Content-Security-Policy"]
    assert "script-src 'self'" in policy and "unsafe" not in policy and "http" not in policy
    assert "<style" not in body and " style=" not in body and " on" + "click" not in body
    assert not re.findall(r"<script(?! src=\"/(?:app|site|find).js\" defer></script>)", body)
    for path, kind in (("/app.js", "text/javascript"), ("/app.css", "text/css"), ("/icon.svg", "image/svg+xml"), ("/dots.svg", "image/svg+xml")):
        status, headers, _ = get(web, path)
        assert status == 200 and headers["Content-Type"].startswith(kind) and headers["X-Content-Type-Options"] == "nosniff"
    for path in ("/app.py", "/../web.py", "/static/app.js", "/api/other"):
        assert get(web, path, headers=OURS)[0] == 404


@pytest.mark.parametrize("name", ["app.js", "site.js", "find.js"])
def test_page_script_never_writes_markup(name):
    script = STATIC.joinpath(name).read_text()
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|eval\(|new Function", script)
    assert "https://" not in re.sub(r'"https://" \+', "", script)  # nothing is loaded from elsewhere


def test_sample_runs_without_an_address(real):
    port, shop = real
    status, headers, lines = api(port, "/api/sample?version=before")
    assert status == 200 and headers["X-SiteDoctor-Target"] == shop.url
    assert [x["check"] for x in lines][:2] == ["dns", "tcp"] and lines[-1]["check"] == "latency"
    _, view = post(port, {"report": {"target": shop.url, "findings": lines}, "sample": True})
    assert len(view["rows"]) == 17 and view["report"]["note"] == NOTE and NOTE.split(":")[0] in view["files"]["md"]
    assert api(port, "/api/sample?version=/etc")[0] == 400
    assert get(port, "/api/sample")[0] == 403  # another page cannot start it


@pytest.mark.parametrize("address", ["https://localhost:{port}/", "http://localhost:{port}/", "https://127.0.0.1:{port}/", "https://[::1]:{port}/",
                                     "192.168.1.1", "10.0.0.8", "http://169.254.169.254/latest/meta-data/", "http://0.0.0.0/", "http://[fd00::1]/"])
def test_typed_private_addresses_are_refused_also_while_the_sample_runs(real, address):
    port, shop = real
    api(port, "/api/sample?version=before")
    asked = shop.shop.requests
    address = address.format(port=shop.shop.server_address[1])
    _, _, lines = api(port, "/api/diagnose?url=" + quote(address, safe=""))
    assert lines[-1]["check"] == "target" and lines[-1]["status"] == "fail" and "private or local" in lines[-1]["summary"]
    _, _, lines = api(port, "/api/site?url=" + quote(address, safe=""))
    assert len(lines) == 1 and lines[0]["check"] == "input" and "does not open" in lines[0]["summary"]
    status, _, tested = api(port, f"/api/path?url={quote(address, safe='')}&path=/about")
    assert status == 200 and not tested[0]["ok"] and tested[0]["blocked"] and tested[0]["status"] is None
    assert shop.shop.requests == asked  # not one request reached the server


def test_path_in_the_sample(real):
    port, _ = real
    assert [api(port, "/api/path?sample=before&path=" + p)[2][0]["status"] for p in ("/offer", "/old-offer")] == [200, 404]
    for path in ("//example.com/", "https://example.com/", "offer", ""):
        status, _, answer = api(port, "/api/path?sample=before&path=" + quote(path, safe=""))
        assert status == 400 and "same site" in answer[0]["error"]
    assert get(port, "/api/path?sample=before&path=/offer")[0] == 403


def test_report_endpoint_compares_and_refuses_other_files(real):
    port, _ = real
    now = {"target": "https://site.lv/", "findings": [{"check": "dns", "status": "ok", "summary": "found", "data": {}}]}
    was = {**now, "checked": "2026-12-22 10:00 UTC", "findings": [{"check": "csp", "status": "warn", "summary": "missing", "data": {}}]}
    status, view = post(port, {"report": now, "earlier": was})
    assert status == 200 and [c["key"] for c in view["changes"]["fixed"]] == ["csp"] and view["counts"] == {"fail": 0, "warn": 0}
    status, answer = post(port, {"report": now, "earlier": {**was, "target": "https://other.lv/"}})
    assert status == 400 and "other.lv" in answer["error"]
    for body in ("", "{", "[]", "null", b"\xff", '{"report": 1}', '{"report": {"target": "http://[", "findings": [{"check": "dns", "status": "ok", "summary": ""}]}}', "[" * 50_000):
        assert post(port, body)[0] == 400
    changed = {**now, "findings": [{"check": "links", "status": "warn", "summary": "x", "data": {"broken": 5}}]}
    assert post(port, {"report": changed}) == (400, {"error": "this report has been changed and cannot be read"})
    assert post(port, now, headers={})[0] == 403


def test_report_that_is_too_large_is_not_read(real):
    c = http.client.HTTPConnection("127.0.0.1", real[0], timeout=5)
    c.putrequest("POST", "/api/report", skip_host=True)
    for name, value in {"Host": f"127.0.0.1:{real[0]}", "Content-Length": str(MAX_POST + 1), **OURS}.items():
        c.putheader(name, value)
    c.endheaders()
    assert c.getresponse().status == 413


def test_sample_reports_compare_after_a_restart(real):
    """The port of the shop changes when SiteDoctor starts again; it is still the same shop."""
    finding = [{"check": "csp", "status": "warn", "summary": "missing", "data": {}}]
    now, was = ({"target": f"https://localhost:{n}/", "findings": finding, "note": NOTE} for n in (5001, 5002))
    assert len(post(real[0], {"report": now, "earlier": was, "sample": True})[1]["changes"]["open"]) == 1


def test_cancel_stops_new_connections():
    """The browser goes away in the middle of a run: the site gets no further request."""
    asked, slow = [], servers.QuietServer(("127.0.0.1", 0), None)

    class Slow(servers.Handler):
        def do_GET(self):  # noqa: N802
            asked.append(self.path)
            time.sleep(0.15)
            super().do_GET()
    slow.RequestHandlerClass = Slow
    servers.serve(slow)
    server, port = start(allow_private=True)
    try:
        c = socket.create_connection(("127.0.0.1", port), timeout=5)
        target = quote(f"http://127.0.0.1:{slow.server_address[1]}/page-heavy", safe="")
        c.sendall(f"GET /api/diagnose?url={target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-SiteDoctor: 1\r\n\r\n".encode())
        while len(asked) < 2:  # the page, then the first of its five scripts
            time.sleep(0.01)
        c.close()
        time.sleep(0.3)
        seen = len(asked)
        time.sleep(0.8)
        assert seen <= 3 and len(asked) == seen  # without the rule: five scripts and seven measurements
    finally:
        server.shutdown()
        slow.shutdown()


def test_the_sample_site_is_read_and_answered(real):
    port, shop = real
    status, headers, lines = api(port, "/api/sample-site?version=before")
    assert status == 200 and headers["X-SiteDoctor-Target"] == shop.url and lines[0]["last"] is None and lines[1]["last"]["via"] == "start"
    status, v = post(port, {"site": lines[-1]["site"], "sample": True}, path="/api/site-report")
    assert status == 200 and len(v["pages"]) == 14 and v["note"] == NOTE and set(v["files"]) == {"md", "csv", "pages", "xml", "json"}
    _, _, lines = api(port, "/api/sample-site?version=after")
    assert post(port, {"site": lines[-1]["site"], "earlier": v["record"], "sample": True}, path="/api/site-report")[1]["changes"]["fixed"]
    assert api(port, "/api/sample-site?version=x")[0] == 400 and get(port, "/api/sample-site")[0] == 403 and get(port, "/api/site?url=x")[0] == 403
    assert post(port, {"site": {"format": 1}}, path="/api/site-report") == (400, {"error": "this is not a SiteDoctor site report"})
    assert post(port, {"site": v["record"]}, headers={}, path="/api/site-report")[0] == 403


def test_one_page_of_the_sample_alone(real):
    port, shop = real
    _, headers, lines = api(port, "/api/sample?version=before&path=/bread/rye")
    assert headers["X-SiteDoctor-Target"] == shop.url + "bread/rye" and lines[-1]["check"] == "latency"
    for path in ("//evil.example/", "/\\evil.example", "https://evil.example/", "bread", "/a%0d%0aHost:x"):
        assert api(port, "/api/sample?version=before&path=" + (path if "%" in path else quote(path, safe="")))[0] == 400


def test_cancel_stops_the_reading_of_a_site():
    asked = []

    class Endless(servers.Handler):
        def do_GET(self):  # noqa: N802
            asked.append(self.path)
            time.sleep(0.05)
            body = b"".join(b'<a href="%s/%d">x</a>' % (self.path.rstrip("/").encode(), i) for i in range(9))
            self.send_response(200)
            self.send_header("Content-Type", "text/html" if "." not in self.path else "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    slow = servers.QuietServer(("127.0.0.1", 0), Endless)
    servers.serve(slow)
    server, port = start(allow_private=True)
    try:
        c = socket.create_connection(("127.0.0.1", port), timeout=5)
        target = quote(f"http://127.0.0.1:{slow.server_address[1]}/", safe="")
        c.sendall(f"GET /api/site?url={target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-SiteDoctor: 1\r\n\r\n".encode())
        while len(asked) < 6:
            time.sleep(0.01)
        c.close()
        time.sleep(0.5)
        seen = len(asked)
        time.sleep(0.8)
        assert len(asked) == seen <= 9
    finally:
        server.shutdown()
        slow.shutdown()


def test_page_says_when_private_addresses_are_allowed():
    for allowed in (True, False):
        server, port = start(allow_private=allowed)
        assert ('data-private="yes"' in get(port, "/")[2]) is allowed
        server.shutdown()
