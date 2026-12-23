"""From the record of a site to problems, files and a comparison."""
import copy
import csv
import io
import json
import random
import subprocess
import sys

import pytest

from sitedoctor import site
from sitedoctor.crawl import iter_site
from sitedoctor.links import closest, link_to, own_path
from sitedoctor.sample import NOTE, Sample
from sitedoctor.web import site_answer


@pytest.fixture(scope="module")
def records():
    shop, out = Sample(), {}
    for version in ("before", "after"):
        with shop.serving(version) as s:
            *_, last = iter_site(s.url, context=s.context, policy=s.policy, pause_s=0)
        out[version] = {**last["site"], "checked": "2026-12-23 10:00 UTC", "note": NOTE}
    shop.stop()
    return out


def places(v):
    return {g["key"]: [(i["path"], i["evidence"]) for i in g["items"]] for g in v["groups"]}


def test_every_planted_problem_of_the_sample_is_named_at_its_place(records):
    v = site.view(records["before"])
    got = places(v)
    assert got["site.broken"] == [("/old-offer", "404 Not Found"), ("/offer/2025", "404 Not Found"), ("/bread/rye-old", "404 Not Found")]
    assert got["site.server"] == [("/news", "500 Internal Server Error")]
    assert got["site.loop"] == [("/map", "302 → /map/city → /map")]  # told once, where the link leads
    assert got["site.chain"] == [("/catalog", "301 → /products → /bread")]
    assert got["site.mixed"] == [("/bread/sourdough", "<script> http://widgets.example/reviews.js")]
    assert [p for p, _ in got["site.title_same"]] == ["/bread/rye", "/bread", "/bread/croissant", "/bread/sourdough"]
    assert got["site.orphan"] == [("/delivery", "Only in the sitemap")]
    assert got["site.sitemap_bad"] == [("/", "noindex: the page asks not to be listed"), ("/gift-cards", "404 Not Found")]
    assert [p for p, _ in got["site.deep"]] == ["/recipes/starter", "/recipes/starter/feeding"]
    assert [p for p, _ in got["site.sitemap_left"]] == ["/cart"]
    assert [p for p, _ in got["access.img_alt"]] == ["/", "/bread/croissant"]
    assert "/checkout" in v["not_read"][0] and v["whole"]
    assert [g["status"] for g in v["groups"]] == sorted((g["status"] for g in v["groups"]), key=["fail", "warn", "note"].index)


def test_a_broken_link_names_the_page_the_words_and_the_closest_page(records):
    broken = site.view(records["before"])["groups"][0]["items"]
    assert broken[0]["from"][0]["path"] == "/" and broken[0]["from"][0]["text"] == "Christmas offer" and broken[0]["proposal"]["path"] == "/offer"
    assert broken[2]["proposal"]["path"] == "/bread/rye"


def test_the_repaired_shop_is_compared_with_the_first(records):
    v = site.view(records["after"], records["before"])
    assert {g["title"] for g in v["changes"]["fixed"]} >= {"Broken links", "Redirects that never arrive", "Pages no link leads to"}
    assert [(g["key"], g["before"], len(g["items"])) for g in v["groups"]][:2] == [("access.img_alt", 2, 1), ("seo.description_missing", 2, 1)]
    assert v["clean"] == 14 and len(v["pages"]) == 16


def test_a_way_that_was_cut_short_claims_no_orphans(records):
    cut = copy.deepcopy(records["before"])
    cut["left"] |= {"why": "pages", "pages": 7}
    v = site.view(cut)
    assert "site.orphan" not in places(v) and not v["whole"] and v["not_read"][0].startswith("7 addresses met but not opened")


def test_an_answer_only_to_programs_is_not_called_broken(records):
    r = copy.deepcopy(records["before"])
    for o in r["others"]:
        if o["url"].endswith("/old-offer"):
            o["status"] = 403
    v = site.view(r)
    assert "/old-offer" not in [p for p, _ in places(v)["site.broken"]] and any("401, 403 or 429" in t for t in v["not_read"])


def test_a_site_without_a_sitemap_gets_one(records):
    r = copy.deepcopy(records["after"])
    r["sitemap"] |= {"status": 404, "listed": [], "complete": True}
    item = next(g for g in site.view(r)["groups"] if g["key"] == "site.sitemap_none")["items"][0]
    assert item["after"].count("<loc>") == 16 and "&" not in item["after"].replace("&amp;", "")


def test_the_files(records):
    v = site.view(records["before"])
    rows = list(csv.reader(io.StringIO(v["files"]["csv"])))
    assert len(rows) - 1 == sum(len(g["items"]) for g in v["groups"]) and len({len(r) for r in rows}) == 1
    pages = list(csv.reader(io.StringIO(v["files"]["pages"])))
    assert len(pages) == 15 and pages[1][3] == "0" and pages[-1][3] == ""  # no clicks lead to the page only the sitemap knows
    assert site.read_site(json.loads(v["files"]["json"])) == site.read_site(records["before"])
    assert "noindex" not in v["files"]["xml"] and v["files"]["xml"].count("<loc>") == 13  # the front page asks not to be listed


def test_texts_of_the_site_cannot_become_formulas_or_markup(records):
    r = copy.deepcopy(records["before"])
    r["pages"][1] |= {"title": '=HYPERLINK("http://x")', "description": "x"}
    r["pages"][2] |= {"title": '=HYPERLINK("http://x")'}
    url = r["others"][0]["url"]
    r["into"][url]["from"][0]["text"] = "<img src=x onerror=alert(1)> | [a](b)"
    v = site.view(r)
    assert "'=HYPERLINK" in v["files"]["pages"] and ",=HYPERLINK" not in v["files"]["csv"].replace('"', "")
    assert "<img src=x" not in v["files"]["md"] and "\\| \\[a\\]" in v["files"]["md"]


def test_a_proposed_link_never_leads_to_another_site(records):
    """https://shop/ //evil.example/x is a page of the shop; as a link it would open evil.example."""
    page = "https://shop.example/a"
    assert link_to("https://shop.example//evil.example/x?a=1", page) == "/.//evil.example/x?a=1"
    assert link_to("https://shop.example/\\\\evil.example/x", page) == "/%5Cevil.example/x".replace("%5C", "%5C%5C")
    assert link_to("https://shop.example/bread", page) == "/bread" and link_to("https://other.example/x", page) == "https://other.example/x"
    for path in ("//evil.example/old-offer", "/\\evil.example/old-offer"):
        near = closest({"url": page[:-2] + "/evil.example/old-ofer", "tag": "a"}, [{"url": page[:-2] + path, "text": ""}])
        assert near and not near["path"].startswith(("//", "/\\")) and own_path(near["path"])
    r = copy.deepcopy(records["before"])
    moved = next(o for o in r["others"] if o["url"].endswith("/products"))
    moved["to"] = r["target"].rstrip("/") + "//evil.example/x"
    item = places_of(site.view(r), "site.chain") + places_of(site.view(r), "site.moved")
    assert "/.//evil.example/x" in [i["after"] for i in item]


def places_of(v, key):
    return next((g["items"] for g in v["groups"] if g["key"] == key), [])


def test_a_changed_file_is_refused_or_read_and_never_breaks(records):
    """5,000 random changes: each is refused with the one sentence, or gives a view."""
    rng, good, seen = random.Random(2050), json.dumps(records["before"]), {"refused": 0, "read": 0}
    values = [None, "", -5, 1e400, float("nan"), True, [], {}, "x" * 9000, "http://[", "javascript:alert(1)", ["a"], 10**30]
    for _ in range(5000):
        data = json.loads(good)
        at = data
        while True:
            key = rng.choice(list(at) if isinstance(at, dict) else range(len(at)))
            if isinstance(at[key], (dict, list)) and at[key] and rng.random() < 0.8:
                at = at[key]
                continue
            break
        if rng.random() < 0.2 and isinstance(at, dict):
            del at[key]
        else:
            at[key] = rng.choice(values)
        try:
            site.view(site.read_site(data))
            seen["read"] += 1
        except ValueError as exc:
            assert "SiteDoctor" in str(exc) or "changed" in str(exc)
            seen["refused"] += 1
    assert seen["refused"] > 1000 and seen["read"] > 500


@pytest.mark.parametrize("bad", [None, [], {}, {"format": 2}, {"format": 1}, "x", {"format": 1, "target": "file:///etc/passwd"}])
def test_other_files_are_refused_with_a_sentence(bad):
    with pytest.raises(ValueError, match="not a SiteDoctor site report"):
        site_answer({"site": bad})


def test_the_terminal_command_writes_every_file(tmp_path, records):
    names = {"--md": "r.md", "--json": "r.json", "--csv": "p.csv", "--pages-csv": "a.csv", "--sitemap": "s.xml"}
    old = tmp_path / "old.json"
    old.write_text(json.dumps(records["before"]))
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = b"<html lang=en><title>One page only</title><h1>x</h1></html>" if self.path == "/" else b""
            self.send_response(200 if self.path == "/" else 404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        args = [x for k, n in names.items() for x in (k, str(tmp_path / n))]
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        run = subprocess.run([sys.executable, "-m", "sitedoctor", "site", url, "--allow-private", "--compare", str(old), *args], capture_output=True, text=True, timeout=60)
        assert run.returncode == 1 and "1 pages read" not in run.stdout and "Fixed: Broken links" in run.stdout, run.stderr
        assert all((tmp_path / n).stat().st_size > 50 for n in names.values())
        refused = subprocess.run([sys.executable, "-m", "sitedoctor", "site", url], capture_output=True, text=True, timeout=60)
        assert refused.returncode == 2 and "does not open" in refused.stderr
    finally:
        server.shutdown()
        server.server_close()
