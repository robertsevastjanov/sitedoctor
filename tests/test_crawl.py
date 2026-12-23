"""The way through a site: what is asked for, in which order, and where it stops."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sitedoctor import crawl
from sitedoctor.crawl import _fits, allowed, iter_site, read_robots
from sitedoctor.safety import LOCAL_ALLOWED


def html(*links, title="A page", head="", more=""):
    return "text/html", (f"<html lang=en><head><title>{title}</title>{head}</head><body><h1>x</h1>{more}"
                         + "".join(f'<a href="{x}">to {x}</a>' for x in links) + "</body></html>").encode()


@pytest.fixture
def serve():
    running = []

    def start(answer):
        asked = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                asked.append(self.path)
                got = answer(self.path) if callable(answer) else answer.get(self.path)
                status, more = 200, {}
                if got is None:
                    status, got = 404, ("text/plain", b"no")
                elif len(got) == 3:
                    status, *got = got
                if status in (301, 302):
                    more, got = {"Location": got[0]}, ("text/plain", b"")
                self.send_response(status)
                for k, v in {"Content-Type": got[0], "Content-Length": str(len(got[1])), **more}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(got[1])

            def log_message(self, *a):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads, server.handle_error = True, lambda *a: None  # a file is left before its end on purpose
        threading.Thread(target=server.serve_forever, daemon=True).start()
        running.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}", asked

    yield start
    for s in running:
        s.shutdown()
        s.server_close()


def walk(url, **more):
    *lines, last = iter_site(url, policy=LOCAL_ALLOWED, **{"pause_s": 0, **more})
    return last["site"], lines


def paths(records):
    return [r["url"].split("/", 3)[3] for r in records]


def test_every_address_is_asked_for_once_in_the_order_of_the_links(serve):
    base, asked = serve({"/": html("/a", "/b", "/a#part"), "/a": html("/", "/c", "/b"), "/b": html("/c"), "/c": html("/")})
    site, lines = walk(base + "/")
    assert asked == ["/", "/robots.txt", "/sitemap.xml", "/", "/a", "/b", "/c"]  # the first page is opened once before, to see where the site is
    assert [r["depth"] for r in site["pages"]] == [0, 1, 1, 2] and site["left"]["why"] == ""
    assert site["into"][base + "/c"] == {"total": 2, "from": [{"url": base + "/a", "text": "to /c", "tag": "a"}, {"url": base + "/b", "text": "to /c", "tag": "a"}]}
    assert lines[-1]["waiting"] == 0


def test_one_page_has_one_spelling(serve):
    """Found on a real site on 2026-12-23: the front page was read twice, with and without the last slash."""
    base, _ = serve(lambda p: None if p.endswith((".txt", ".xml")) else html(base, base + "/", "/a", base.replace("http", "HTTP") + "/a#x"))
    site, _ = walk(base)
    assert [r["url"] for r in site["pages"]] == [base + "/", base + "/a"] and site["into"][base + "/a"]["total"] == 1
    assert crawl._join("https://A.example:443", "") == "https://a.example/" == crawl._join("https://a.example/x", "/#y")
    assert crawl._join("https://a.example:8443/x", "y") == "https://a.example:8443/y" and crawl._join("https://a.example/", "http://b:x/") == ""


def test_other_sites_are_counted_and_never_opened(serve):
    other, asked_other = serve({"/": html()})
    base, _ = serve({"/": html(other + "/", "/out", "http://user:pass@127.0.0.1/"), "/out": (302, other + "/x", b"")})
    site, _ = walk(base + "/")
    assert asked_other == [] and site["left"]["external"] >= 1
    assert site["others"][0]["to"] == other + "/x"  # named, not opened


def test_robots_txt_is_obeyed_for_pages_and_files(serve):
    base, asked = serve({"/": html("/shop", "/private/a", more='<img src="/private/x.png">'), "/shop": html(),
                         "/robots.txt": ("text/plain", b"User-agent: *\nDisallow: /private/\n")})
    site, _ = walk(base + "/")
    assert not [a for a in asked if a.startswith("/private")] and site["robots"]["closed"] == 2


def test_a_robots_file_that_fails_means_keep_out(serve):
    base, asked = serve(lambda p: (500, "text/plain", b"x") if p == "/robots.txt" else html("/a", "/b"))
    site, _ = walk(base + "/")
    assert "/a" not in asked and len(site["pages"]) == 1 and site["robots"]["closed"] == 2


def test_the_pause_of_robots_txt_is_kept(serve):
    base, _ = serve({"/": html("/a"), "/a": html(), "/robots.txt": ("text/plain", b"User-agent: *\nCrawl-delay: 0.2\nDisallow:\n")})
    began = time.monotonic()
    walk(base + "/")
    assert time.monotonic() - began >= 0.55  # the sitemap, the first page and /a each wait


def test_redirects_are_followed_one_by_one_and_a_circle_ends(serve):
    base, asked = serve({"/": html("/old", "/round"), "/old": (301, "/older", b""), "/older": (301, "/new", b""), "/new": html(),
                         "/round": (302, "/round2", b""), "/round2": (302, "/round", b"")})
    site, _ = walk(base + "/")
    assert sorted(paths(site["others"])) == ["old", "older", "round", "round2"] and paths(site["pages"]) == ["", "new"]
    assert asked.count("/round") == 1


def test_pages_only_the_sitemap_knows_are_read_last(serve):
    xml = b"<urlset><url><loc> %s/alone </loc></url><url><loc>https://other.example/x</loc></url></urlset>"
    pages = {"/": html("/a"), "/a": html(), "/alone": html()}
    base, asked = serve(lambda p: ("application/xml", xml % base.encode()) if p == "/sitemap.xml" else pages.get(p))
    site, _ = walk(base + "/")
    assert asked[-1] == "/alone" and site["pages"][-1]["via"] == "sitemap" and site["pages"][-1]["depth"] == -1
    assert site["sitemap"]["listed"] == [base + "/alone"] and site["sitemap"]["complete"]


def test_a_sitemap_of_sitemaps_is_read_and_one_that_names_itself_ends(serve):
    def answer(p):
        if p == "/sitemap.xml":
            return "application/xml", f"<sitemapindex><sitemap><loc>{base}/one.xml</loc></sitemap><sitemap><loc>{base}/sitemap.xml</loc></sitemap></sitemapindex>".encode()
        return ("application/xml", f"<urlset><url><loc>{base}/a?x=1&amp;y=2</loc></url></urlset>".encode()) if p == "/one.xml" else html()
    base, asked = serve(answer)
    site, _ = walk(base + "/")
    assert site["sitemap"]["listed"] == [base + "/a?x=1&y=2"] and asked.count("/sitemap.xml") + asked.count("/one.xml") <= crawl.MAX_SITEMAPS


def test_a_site_without_end_stops_at_the_limit_and_says_so(serve):
    base, asked = serve(lambda p: None if p.endswith((".txt", ".xml")) else html(*[f"{p.rstrip('/')}/{i}" for i in range(5)]))
    site, _ = walk(base + "/", pages=12)
    assert len(site["pages"]) == 12 and site["left"]["why"] == "pages" and site["left"]["pages"] > 20
    site, _ = walk(base + "/", requests=9)
    assert site["requests"] == 9 and site["left"]["why"] == "requests"
    site, _ = walk(base + "/", budget_s=0.0)
    assert site["left"]["why"] == "time"


def test_files_are_still_looked_at_when_the_pages_are_full(serve):
    base, asked = serve(lambda p: None if p.endswith((".txt", ".xml", ".png")) else html(*[f"/{i}" for i in range(9)], more='<img src="/gone.png">'))
    site, _ = walk(base + "/", pages=3)
    assert "/gone.png" in asked and site["left"]["why"] == "pages" and site["others"][0]["status"] == 404


def test_a_calendar_is_cut_after_a_few_variants(serve):
    base, _ = serve(lambda p: None if p.endswith((".txt", ".xml")) else html(*[f"/calendar?month={i}" for i in range(40)]))
    site, _ = walk(base + "/")
    assert len(site["pages"]) == 1 + crawl.MAX_VARIANTS and site["left"]["variants"] == 40 - crawl.MAX_VARIANTS


def test_a_page_with_a_hundred_thousand_links_does_not_fill_the_memory(serve):
    many = html(*[f"/p{i}" for i in range(60_000)])
    base, _ = serve(lambda p: many if p == "/" else None)
    began = time.monotonic()
    site, _ = walk(base + "/", requests=20)
    assert time.monotonic() - began < 15 and site["left"]["forgotten"] > 0 and len(site["into"]) <= 20


def test_a_dead_first_page_and_bad_input_are_sentences(serve):
    base, _ = serve({})
    with pytest.raises(ValueError, match="first page does not open"):
        walk(base + "/")
    with pytest.raises(ValueError):
        walk("ftp://example.com")
    with pytest.raises(ValueError, match="does not open"):  # the default rule refuses this computer
        list(iter_site(base + "/", pause_s=0))


def test_a_file_is_not_downloaded(serve):
    base, _ = serve({"/": html(more='<img src="/big.png">'), "/big.png": ("image/png", b"x" * 900_000)})
    site, _ = walk(base + "/")
    assert site["others"][0]["kind"] == "file" and "kb" not in site["others"][0]


@pytest.mark.parametrize("pattern, path, fits", [
    ("/a", "/abc", True), ("/a$", "/abc", False), ("/a$", "/a", True), ("/*.pdf$", "/x/y.pdf", True), ("/*.pdf$", "/x.pdf?1", False),
    ("/*/edit", "/post/7/edit/now", True), ("/*a*b*c", "/xxaxxbxx", False), ("*", "/", True), ("/ab*b$", "/ab", False)])
def test_robots_patterns(pattern, path, fits):
    assert _fits(pattern, path) is fits


def test_robots_groups_the_longest_rule_and_letters():
    text = ("User-agent: other\nDisallow: /\n\nUser-agent: a\nUser-agent: SiteDoctor\nDisallow: /shop\nAllow: /shop/bread # yes\n"
            "Crawl-delay: 3\nUser-agent: *\nDisallow: /all\nSitemap: https://x.example/s.xml")
    r = read_robots(text)
    assert r["pause"] == 3 and r["sitemaps"] == ["https://x.example/s.xml"]
    assert allowed(r["rules"], "/shop/bread/rye") and not allowed(r["rules"], "/shop/cake") and allowed(r["rules"], "/all")
    assert not allowed(read_robots("User-agent: *\nDisallow: /ē")["rules"], "/%C4%93x")
    assert read_robots("User-agent: *\nCrawl-delay: 99999")["pause"] == crawl.MAX_PAUSE_S
    assert read_robots("User-agent: *\nCrawl-delay: nan\nDisallow:")["pause"] == 0 and read_robots("\x00:::\nAllow: /")["rules"] == []


def test_robots_patterns_written_to_be_slow_are_quick():
    rules = read_robots("User-agent: *\n" + ("Disallow: /" + "*a" * 180 + "$\n") * 600)["rules"]
    began = time.monotonic()
    allowed(rules, "/" + "a" * 1900 + "b")
    assert len(rules) == crawl.MAX_ROBOT_RULES and time.monotonic() - began < 2
