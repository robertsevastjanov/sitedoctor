"""Exercise 3: mixed content. An HTTPS page that loads http:// scripts or styles is partly unprotected."""
from sitedoctor.headers import find_mixed_content  # you write this function


def test_finds_insecure_script_and_style():
    html = '<script src="http://cdn.example.com/a.js"></script><link rel="stylesheet" href="http://x.org/s.css">'
    assert sorted(find_mixed_content(html)) == ["http://cdn.example.com/a.js", "http://x.org/s.css"]


def test_ignores_https_and_relative_links():
    html = '<script src="https://cdn.example.com/a.js"></script><script src="/local.js"></script>'
    assert find_mixed_content(html) == []


def test_plain_anchor_links_are_not_mixed_content():
    assert find_mixed_content('<a href="http://example.com">link</a>') == []
