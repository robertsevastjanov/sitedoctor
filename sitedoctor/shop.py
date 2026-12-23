"""The pages of Demo Bakery behind its front page: a small fictional shop with planted problems, before and after the repair.

Only the sample uses it (`sample.py`). The front page itself is a file in examples/demo-shop. What is planted here is what
only a check of the whole site can find; the table in the README names each one.
"""
from __future__ import annotations

from html import escape


def page(title: str, text: str, links: list[tuple[str, str]] = (), about: str = "", h1: str | None = None, more: str = "", head: str = "") -> bytes:
    way = "".join(f'<li><a href="{escape(to)}">{escape(name)}</a></li>' for to, name in links)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{escape(title)}</title>'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            + (f'<meta name="description" content="{escape(about)}">' if about else "") + head
            + f'</head><body><h1>{escape(title if h1 is None else h1)}</h1><p>{escape(text)}</p>{more}<ul>{way}</ul></body></html>').encode()


def _bread(after: bool) -> dict[str, bytes]:
    name = lambda own: own + ", Demo Bakery" if after else "Bread, Demo Bakery"  # noqa: E731
    return {
        "/bread": page(name("All our bread"), "Four loaves, baked every night.",
                       [("/bread/rye", "Rye bread"), ("/bread/croissant", "Croissant"), ("/bread/sourdough", "Sourdough")],
                       "The four loaves of Demo Bakery: rye, sourdough, seeded and croissants, baked every night."),
        "/bread/rye": page(name("Rye bread"), "Dark, dense, with caraway.", [("/bread", "All bread"), ("/recipes", "Bake it yourself")],
                           "Dark rye bread with caraway, baked overnight on stone in our fictional oven."),
        "/bread/croissant": page(name("Croissant"), "Butter and patience.", [("/bread", "All bread")],
                                 "Croissants folded by hand with butter, ready at seven in the morning.",
                                 more='<img src="/img/croissant.png"' + (' alt="A croissant on a plate">' if after else ">")),
        "/bread/sourdough": page(name("Sourdough"), "Our starter is twelve years old.",
                                 [("/bread/rye" if after else "/bread/rye-old", "Rye bread"), ("/bread", "All bread")],
                                 "Sourdough from a starter that is twelve years old and has a name.",
                                 head="" if after else '<script src="http://widgets.example/reviews.js" async></script>'),
    }


def pages(version: str, origin: str) -> dict[str, tuple[int, str, bytes]]:
    """path -> (status, content type or the address of a redirect, body)."""
    after = version == "after"
    html = {
        "/about": page("About Demo Bakery", "A fictional bakery.", [("/team", "The people"), ("/contact", "Contact"), ("/bread", "Our bread")],
                       "Who bakes at Demo Bakery, a fictional shop that shows how SiteDoctor works."),
        "/cart": page("Shopping cart", "The cart is empty.", [("/bread", "Choose some bread"), ("/checkout", "Go to the checkout")]),
        "/offer": page("Christmas offer, Demo Bakery", "Rye bread and croissants for the holidays.",
                       [("/bread/rye", "Rye bread"), ("/gifts" if after else "/offer/2025", "Gift boxes"), ("/bread" if after else "/catalog", "The whole catalogue")],
                       "Rye bread and croissants for the holidays, packed as a gift by our fictional elves."),
        "/team": page("The people of Demo Bakery", "Three bakers and a cat.", [("/news", "Our news"), ("/about", "About us")],
                      "Three bakers and a cat: the people who do not exist and still bake every night."),
        "/contact": page("Contact Demo Bakery", "Write to us.", [("/bread" if after else "/map", "Our bread" if after else "How to find us"), ("/delivery", "Delivery")] if after
                         else [("/map", "How to find us")], "How to reach Demo Bakery, a shop that exists only on this computer.",
                         more='<form action="/contact">' + ('<label for="m">Your message</label>' if after else "") + '<input id="m" name="message"><button>Send</button></form>'),
        "/recipes": page("Recipes, Demo Bakery", "Bake it at home.", [("/recipes/starter", "A rye starter")] + ([("/recipes/starter/feeding", "Feeding the starter")] if after else []),
                         "Recipes for the breads of Demo Bakery, to try in your own kitchen."),
        "/recipes/starter": page("A rye starter in five days", "Flour, water, time.", [("/recipes/starter/feeding", "Feeding the starter")],
                                 "How to make a rye starter in five days with flour, water and time."),
        "/recipes/starter/feeding": page("Feeding the starter", "Once a week is enough.", [("/recipes", "All recipes")],
                                         "Feed the starter once a week with equal parts of flour and water."),
        "/delivery": page("Delivery, Demo Bakery", "By bicycle.", [("/bread", "Our bread")], "We deliver by bicycle inside a city that is not on any map."),
        **_bread(after),
    }
    if after:
        html |= {"/gifts": page("Gift boxes, Demo Bakery", "Packed in paper.", [("/offer", "The Christmas offer")], "Gift boxes with bread for people who already have everything else."),
                 "/news": page("News from Demo Bakery", "The cat has a new basket.", [("/team", "The people")], "What happened at Demo Bakery this week, mostly about the cat.")}
    listed = ["/about", "/bread", "/bread/rye", "/bread/croissant", "/bread/sourdough", "/offer", "/team", "/contact", "/delivery", "/recipes",
              "/recipes/starter", "/recipes/starter/feeding"] + (["/gifts", "/news", "/cart"] if after else ["/", "/gift-cards"])
    out = {path: (200, "text/html; charset=utf-8", body) for path, body in html.items()}
    out["/robots.txt"] = 200, "text/plain", f"User-agent: *\nDisallow: /checkout\nSitemap: {origin}/sitemap.xml\n".encode()
    out["/sitemap.xml"] = 200, "application/xml", ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                                   + "".join(f"<url><loc>{origin}{p}</loc></url>" for p in listed) + "</urlset>").encode()
    out["/checkout"] = 200, "text/html; charset=utf-8", page("Checkout", "Nothing to pay.")
    if not after:
        out |= {"/catalog": (301, "/products", b""), "/products": (301, "/bread", b""), "/map": (302, "/map/city", b""), "/map/city": (302, "/map", b""),
                "/news": (500, "text/plain", b"internal error")}
    return out
