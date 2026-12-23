import pytest

from sitedoctor import cli
from sitedoctor.links import closest, extract_links, page_links, try_path
from sitedoctor.safety import LOCAL_ALLOWED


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


def test_links_keep_their_text_and_address_as_written():
    html = ('<a href="offer/?a=1&amp;b=2"> Christmas\n <b>offer</b></a><a href="/cart"><img src="/c.png" alt="Your cart"></a>'
            '<a href="/x"></a><img src="/logo.png" alt="Logo">')
    links, _, _ = page_links(html, "https://site.lv/")
    assert [(x["tag"], x["ref"], x["text"]) for x in links] == [
        ("a", "offer/?a=1&b=2", "Christmas offer"), ("a", "/cart", "Your cart"), ("img", "/c.png", ""), ("a", "/x", ""),
        ("img", "/logo.png", "")]


def test_an_address_that_cannot_be_read_is_counted_and_the_rest_is_checked():
    links, external, unreadable = page_links('<a href="http://[">odd</a><a href="/ok">ok</a>', "https://site.lv/")
    assert [x["url"] for x in links] == ["https://site.lv/ok"] and (external, unreadable) == (0, 1)


def test_proposal_is_the_most_similar_working_link_or_nothing():
    working = [{"tag": "a", "url": "https://site.lv/about", "text": "About"}, {"tag": "a", "url": "https://site.lv/offer", "text": "Offers"}]
    broken = {"tag": "a", "url": "https://site.lv/old-offer"}
    assert closest(broken, working)["path"] == "/offer" and closest(broken, working)["text"] == "Offers"
    assert closest({**broken, "url": "https://site.lv/catalogue-2019.html"}, working) is None
    assert closest({**broken, "tag": "img"}, working) is None and closest(broken, []) is None


def test_path_is_really_requested(http_base):
    good = try_path(http_base + "/site-ok", "/about", policy=LOCAL_ALLOWED)
    assert good["ok"] and good["status"] == 200 and good["url"] == http_base + "/about"
    moved = try_path(http_base + "/", "/old", policy=LOCAL_ALLOWED)
    assert moved["ok"] and moved["redirects"] == 1
    gone = try_path(http_base + "/", "/nothing", policy=LOCAL_ALLOWED)
    assert not gone["ok"] and gone["status"] == 404


@pytest.mark.parametrize("path", ["", "about", "//example.com/", "/\\example.com/", "https://example.com/", "/a\r\nHost: x", "/" + "a" * 5000])
def test_path_must_stay_on_the_site(http_base, path):
    with pytest.raises(ValueError):
        try_path(http_base + "/", path, policy=LOCAL_ALLOWED)


def test_path_test_refuses_private_addresses(http_base):
    result = try_path(http_base + "/", "/about")  # the normal rules: public addresses only
    assert not result["ok"] and result["status"] is None and result["blocked"]
    metadata = try_path(http_base + "/", "/to-metadata", policy=LOCAL_ALLOWED.__class__())  # and the default of the class
    assert not metadata["ok"] and metadata["blocked"]


def test_addresses_written_to_be_slow_do_not_hold_the_check():
    import time
    from sitedoctor.links import page_links
    from sitedoctor.safety import MAX_URL
    assert page_links(f'<a href="/{"a" * (MAX_URL + 1)}">x</a>', "https://site.lv/") == ([], 0, 1)
    working = [{"tag": "a", "url": "https://site.lv/" + "ab" * 900 + str(i), "text": ""} for i in range(40)]
    began = time.perf_counter()
    for i in range(40):
        closest({"tag": "a", "url": "https://site.lv/" + "ba" * 900 + str(i)}, working)
    assert time.perf_counter() - began < 10
