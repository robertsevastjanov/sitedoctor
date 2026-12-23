"""Page checks: each rule on a minimal page, plus the cases that should not be reported."""
from sitedoctor import cli
from sitedoctor.page import analyse_page
from servers import page


def by_check(html, url="https://shop.example/"):
    return {f.check: f for f in analyse_page(html, url)}


def codes(finding):
    return [i["code"] for i in finding.data.get("issues", [])]


def test_complete_page_has_no_problems():
    found = by_check(page('<img src="/a.png" alt="a"><a href="/x">x</a>').decode())
    assert {c: f.status for c, f in found.items()} == {"seo": "ok", "access": "ok", "forms": "info", "weight": "ok"}


def test_missing_title_description_and_heading():
    f = by_check("<html lang='en'><head></head><body><p>hi</p></body></html>")["seo"]
    assert f.status == "warn"
    assert codes(f) == ["seo.title_missing", "seo.description_missing", "seo.h1_missing"]


def test_svg_title_is_not_the_page_title():
    f = by_check('<html><body><svg><title>icon</title></svg></body></html>')["seo"]
    assert "seo.title_missing" in codes(f)


def test_noindex_and_two_h1_headings():
    html = page("<h1>second</h1>", head='<meta name="robots" content="noindex">').decode()
    f = by_check(html)["seo"]
    assert f.status == "warn" and set(codes(f)) == {"seo.noindex", "seo.h1_many"}


def test_alt_rules():
    html = page('<img src="/no-alt.png"><img src="/decor.png" alt=""><img src="/hidden.png" aria-hidden="true">').decode()
    f = by_check(html)["access"]
    assert codes(f) == ["access.img_alt"]
    assert f.data["issues"][0]["examples"] == ["/no-alt.png"]  # alt="" marks a decorative image: valid


def test_field_labels():
    html = page('<label for="e">E-mail</label><input id="e" name="email">'
                '<label>Name <input name="name"></label><input name="phone" aria-label="Phone">'
                '<input type="hidden" name="token"><input type="submit" value="Send">'
                '<input name="q" placeholder="Search">').decode()
    issue = by_check(html)["access"].data["issues"][0]
    assert issue["code"] == "access.field_label" and issue["examples"] == ["q"]
    assert "placeholder is not a label" in issue["text"]


def test_links_and_buttons_need_readable_text():
    html = page('<a href="/cart"><svg aria-hidden="true"></svg></a><a href="/a" aria-label="Account"></a>'
                '<a href="/logo"><img src="/l.png" alt="Home"></a><button></button><a name="anchor"></a>').decode()
    issue = by_check(html)["access"].data["issues"][0]
    assert issue["code"] == "access.unnamed_control" and issue["examples"] == ["/cart", "button"]


def test_viewport_missing_and_zoom_blocked():
    assert "access.viewport_missing" in codes(by_check('<html lang="lv"><body></body></html>')["access"])
    for vp in ("width=device-width, user-scalable=no", "width=device-width, maximum-scale=1"):
        html = f'<html lang="lv"><head><meta name="viewport" content="{vp}"></head></html>'
        assert codes(by_check(html)["access"]) == ["access.zoom_blocked"], vp


def test_password_over_plain_http_fails_and_get_warns():
    login = page('<form method="get"><label>P <input type="password" name="p"></label></form>').decode()
    assert codes(by_check(login, "http://shop.example/")["forms"]) == ["forms.password_http", "forms.password_get"]
    assert by_check(login, "http://shop.example/")["forms"].status == "fail"
    post = login.replace('method="get"', 'method="post"')
    assert by_check(post)["forms"].status == "ok"
    no_method = login.replace(' method="get"', "")  # the HTML default is GET
    assert codes(by_check(no_method)["forms"]) == ["forms.password_get"]


def test_blocking_scripts_only_in_head_without_async_or_defer():
    head = ('<script src="/a.js"></script><script src="/b.js" defer></script>'
            '<script src="/c.js" async></script><script type="module" src="/d.js"></script>')
    f = by_check(page('<script src="/late.js"></script>', head=head).decode())["weight"]
    issue = f.data["issues"][0]
    assert issue["examples"] == ["/a.js"] and issue["status"] == "info" and f.status == "info"
    assert f.data["scripts"] == 5


def test_large_html_warns():
    f = by_check(page("<p>" + "x" * 600_000 + "</p>").decode())["weight"]
    assert codes(f) == ["weight.html_large"] and f.summary.startswith("HTML 6")


def test_broken_html_does_not_crash_and_examples_are_capped():
    html = "<html><a href='/x'>" + "<img src='/i.png'>" * 50 + "<form><input name='a'"
    found = by_check(html)
    issue = next(i for i in found["access"].data["issues"] if i["code"] == "access.img_alt")
    assert issue["text"].startswith("50 image(s)") and len(issue["examples"]) == 5


def test_hostile_page_stays_fast():
    import time
    start = time.perf_counter()
    found = by_check("<a href='/x'>t" * 60_000 + "<button>b" * 20_000)  # about 1 MB, nothing closed
    assert time.perf_counter() - start < 5  # 1.06 s here on 2026-12-19; CI runners are slower
    assert found["access"].status == "warn"  # no lang, no viewport; the links have text


def test_page_checks_run_on_the_final_page_only(http_base):
    checks_run = [f.check for f in cli.diagnose(http_base + "/page-search", runs=0, allow_private=True)]
    assert checks_run[-5:] == ["seo", "access", "forms", "weight", "links"]
    not_html = [f.check for f in cli.diagnose(http_base + "/", runs=0, allow_private=True)]
    assert "seo" not in not_html  # a text/plain answer is not a web page


def test_facts_for_the_correction_screen():
    many = "".join(f'<img src="/{i}.png">' for i in range(8))
    f = by_check('<html><head><meta name="viewport" content="width=600, user-scalable=no"></head><body>'
                 '<h1>Demo <em>Bakery</em></h1>' + many + '<form action="/login"><input type="password" aria-label="p"></form></body></html>')
    assert f["seo"].data["h1_text"] == "Demo Bakery"
    assert f["access"].data["viewport"] == "width=600, user-scalable=no"
    images = next(i for i in f["access"].data["issues"] if i["code"] == "access.img_alt")
    assert len(images["examples"]) == 5 and images["more"] == 3
    assert next(i for i in f["forms"].data["issues"] if i["code"] == "forms.password_get")["examples"] == ["/login"]
