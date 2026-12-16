from sitedoctor import cli
from sitedoctor.links import extract_links


def test_extract_keeps_same_site_and_skips_the_rest():
    html = ('<a href="/a">1</a><a href="/a#x">dup</a><a href="https://other.org/">ext</a>'
            '<a href="#top">anchor</a><a href="mailto:x@y.z">m</a><img src="img.png"><script src="/s.js"></script>')
    links, external = extract_links(html, "https://site.lv/dir/page")
    assert links == ["https://site.lv/a", "https://site.lv/dir/img.png", "https://site.lv/s.js"]
    assert external == 1


def test_broken_links_found(http_base):
    f = {x.check: x for x in cli.diagnose(http_base + "/site-broken-links", runs=0, allow_private=True)}["links"]
    assert f.status == "warn"
    assert sorted(b["url"].rsplit("/", 1)[1] for b in f.data["broken"]) == ["gone", "old.css"]
    assert f.data["external_skipped"] == 1   # example.invalid is never contacted


def test_working_links_ok(http_base):
    f = {x.check: x for x in cli.diagnose(http_base + "/site-ok", runs=0, allow_private=True)}["links"]
    assert f.status == "ok" and f.data["checked"] == 3


def test_page_body_is_not_in_the_report(http_base):
    http_f = next(x for x in cli.diagnose(http_base + "/site-ok", runs=0, allow_private=True) if x.check == "http")
    assert "_html" not in http_f.data


def test_error_page_headers_are_not_reviewed(http_base):
    checks_run = [f.check for f in cli.diagnose(http_base + "/missing", runs=0, allow_private=True)]
    assert checks_run[-1] == "http" and "csp" not in checks_run
