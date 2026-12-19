# SiteDoctor

A local website diagnostic tool. You give it an address; it follows the request the way a browser would
(name lookup, connection, certificate, server answer, security headers, the page itself, speed) and tells you
where it fails, why that matters, and what to fix. It runs on your own computer and contacts only the site you
enter. Two runs can be compared, so a repair shows up as a list of fixed problems.

![Result for a working site with one warning](examples/screenshots/2026-12-16-desktop-warning.jpg)

## Quick start

Python 3.11 or newer. No packages are needed to run it.

    git clone https://github.com/robertsevastjanov/sitedoctor.git
    cd sitedoctor
    python3 -m sitedoctor serve              # open http://127.0.0.1:8765
    python3 -m sitedoctor example.com        # the same checks in the terminal

Command line options:

    python3 -m sitedoctor example.com --runs 7 --md report.md --json report.json --prom report.prom
    python3 -m sitedoctor http://192.168.1.10 --allow-private    # a server on your own network

Exit code 0 means no problems, 1 warnings, 2 a failure, so the command can run from cron or CI.
`--prom` writes the Prometheus text format for node_exporter's textfile collector.

## What it checks

| Step | Check | Stops the journey on failure |
|---|---|---|
| Name | DNS A and AAAA records | yes |
| Target | refuses private, loopback and link-local addresses unless `--allow-private` | yes |
| Connection | TCP connect to port 443 or 80 | yes |
| Certificate | TLS handshake, issuer, days until expiry | yes |
| Server | HTTP status, redirect chain, HTTP to HTTPS redirect | yes |
| Protection | HSTS, CSP, nosniff, framing, referrer policy, version disclosure | no |
| Page: search | `<title>`, meta description, one `<h1>`, `noindex` left over from staging | no |
| Page: accessibility | `lang`, image `alt`, form field labels, links and buttons with text, viewport and zoom | no |
| Page: forms | password field on a plain HTTP page (failure), password form sent with GET | no |
| Page: weight | HTML size, scripts in `<head>` without `async` or `defer` | no |
| Page: links | same-site links on the page (up to 40); external links are counted, not fetched | no |
| Speed | median of N requests | no |

When a step fails, later steps are skipped. A missing header on a 404 page is not a useful finding, and in the
benchmark below those extra warnings were all false alarms.

### Page checks: what they do and do not tell you (0.3)

They read the HTML that was already downloaded for the Server step; no extra request is made. They are static
checks of one page. A page can pass all of them and still be hard to use with a screen reader, slow on a phone or
rank badly: they are not a WCAG audit, not a Lighthouse score and not an SEO ranking. Each accessibility rule
names the WCAG 2.2 success criterion it relates to. The limits are my own choices: title 10 to 70 characters,
description 50 to 160 (both only `info`), HTML over 500 KB, four or more blocking scripts (one to three is `info`).
`alt=""` is accepted, because it is the correct way to mark a decorative image; a `placeholder` is not accepted
as a label.

### Compare two runs

    python3 -m sitedoctor yoursite.lv --json before.json
    # ... repair the site ...
    python3 -m sitedoctor yoursite.lv --compare before.json --md after.md

The report gets a "Changes since" section: fixed, new and still open. Problems are matched by a stable key (the
check name, or an issue code such as `seo.noindex`), not by text, so "3 of 10 links broken" and "1 of 10 links
broken" are the same open problem. A report for another address is refused.

### Demo: a fictional shop, before and after

    .venv/bin/python bench/demo_before_after.py

serves [examples/demo-shop/before](examples/demo-shop/before/index.html) and
[after](examples/demo-shop/after/index.html) on the same local HTTPS address, runs the real checks on both and
writes [report-before.md](examples/demo-shop/report-before.md) and
[report-after.md](examples/demo-shop/report-after.md). Result on 2026-12-19: 17 problems before, 16 fixed, 0 new,
1 still open (one image was left without alt text on purpose, so the "still open" list is not empty).
The shop is invented; it is not a real business.

![Page step on the demo shop over plain HTTP](examples/screenshots/2026-12-19-desktop-page-details.png)

## How it works

```mermaid
flowchart LR
    U[address] --> V[safety.normalise_url]
    V --> D[DNS]
    D --> P{NetworkPolicy<br>public address?}
    P -- no --> R[refused: not contacted]
    P -- yes --> T[TCP] --> S[TLS] --> H[HTTP + redirects]
    H --> HD[headers.py] --> L[links.py] --> LT[latency]
    subgraph cli.iter_diagnose
      D
      P
      T
      S
      H
      HD
      L
      LT
    end
    LT --> O1[CLI: Markdown, JSON, Prometheus]
    LT --> O2[web.py: JSON lines to the browser page]
```

- `sitedoctor/cli.py` `iter_diagnose()` is a generator. It yields each finding as soon as it is known, so the
  web page can light up each step as the real check finishes.
- `sitedoctor/checks.py` DNS, TCP, TLS, HTTP and latency checks. Every check returns a `Finding`
  (check, status, summary, data) instead of raising.
- `sitedoctor/safety.py` URL validation and the network policy (which addresses may be contacted).
- `sitedoctor/headers.py` header rules, based on the MDN HTTP Observatory and OWASP Secure Headers guidance.
- `sitedoctor/links.py` parses the page with `html.parser` and checks same-site links within a time budget.
- `sitedoctor/page.py` page checks in one `html.parser` pass over the downloaded HTML (0.3).
- `sitedoctor/history.py` compares two JSON reports by stable keys (0.3).
- `sitedoctor/report.py` Markdown, JSON and Prometheus output with escaping of site-controlled text.
- `sitedoctor/web.py` and `static/index.html` the local web page: one input, the request path drawn as seven
  steps, plain explanation first and raw evidence behind a toggle. No framework and no build step.

## Security model

SiteDoctor sends requests on your behalf, so the main risks are being used to reach things you did not mean
to reach, and showing untrusted text from a website.

- The web server listens on 127.0.0.1 only and refuses requests whose `Host` is not `127.0.0.1:port` or
  `localhost:port` (DNS rebinding).
- The API needs an `X-SiteDoctor: 1` header and a same-origin `Origin`; a page on another site cannot send it
  without a CORS preflight, which is never approved. A link with `?url=` only fills in the field.
- Private, loopback, link-local, CGNAT and multicast addresses are refused by default, on the first request and
  on every redirect. The connection goes to the address that was checked, so a second DNS answer cannot
  switch it. Numeric forms such as `2130706433` are resolved and refused the same way.
- Only `http` and `https`, no user names in URLs, no control characters, at most 2000 characters.
- Each request has a wall-clock deadline (a server that sends one byte every few seconds is cut off), the
  body read is capped at 1 MB, links and latency have time budgets, and the web page runs at most two
  diagnoses at a time.
- Text from the site is escaped in the page, in Markdown tables and in Prometheus labels. `Set-Cookie` values
  are not copied into reports. Nothing is logged.

An independent review of version 0.2.0 on 2026-12-16 found eight issues (four medium, four low); all were
fixed in 0.2.1 and each has a regression test in `tests/test_safety.py` or `tests/test_web.py`. That is a
review, not a certification. Details and remaining limits: [docs/SECURITY.md](docs/SECURITY.md).

## Tests

    python3 -m venv .venv
    .venv/bin/pip install -r requirements-dev.txt
    .venv/bin/python -m pytest

94 tests, no internet needed. They start local HTTP and HTTPS servers with throw-away certificates made by
`openssl`, so `openssl` must be on the PATH. They cover trusted, untrusted and expiring certificates,
redirects and loops, 404, closed ports, DNS failure, broken links, private-address refusal, redirects into
the private network, slow servers, hostile header values, origin checks, the concurrency limit, each page rule
(including the cases that must not be reported) and the comparison of two runs.

A browser check of the Page step at 1280 and 390 px (needs the two local servers named at the top of the file):

    PLAYWRIGHT=/path/to/node_modules/playwright node tests/e2e/page_checks.cjs examples/screenshots

## Benchmark

`bench/benchmark.py` runs the tool against 17 local scenarios with 22 faults planted on purpose (expired
certificate, missing headers, broken link, redirect loop, missing title, image without alt text, password form
over plain HTTP and so on) and counts what it found, what it missed and what it reported that was not planted.
In 0.3 the test pages of the older scenarios were made complete (title, lang, description, heading), so that
the new page checks have nothing to report there; each new scenario plants exactly one kind of page fault.

| Version | Found | False alarms | Scenarios fully correct |
|---|---|---|---|
| 0.1 | 14/15 | 5 | 9/11 |
| 0.2.0 | 15/15 | 0 | 11/11 |
| 0.2.1 | 15/15 | 0 | 11/11 |
| 0.3.0 | 22/22 | 0 | 17/17 |

    .venv/bin/python bench/benchmark.py --label my-run

Read this carefully: the scenarios were written by the same people who wrote the checks, so 22/22 means the
tool does what it was designed to do. It does not mean it finds every real-world fault. Timings in
`bench/results/` depend on machine load. Independent and harder scenarios are on the roadmap.

## Limits

- Checks one page, not a whole site. Page checks read the HTML only: content built later by JavaScript is
  not seen.
- Latency is measured from your machine only. It is not an uptime monitor.
- Header rules are common recommendations, not a security audit.
- English interface only. Not yet tested on Windows or with a screen reader.

## Roadmap

1. Root cause: one sentence that names the most likely cause when several steps fail.
2. Fix guide: concrete configuration examples for nginx, Apache and Netlify for each finding.
3. Evidence mode: a report you can hand to a client or a hosting provider.
4. Harder benchmark scenarios written by someone other than the author.
5. Page checks on real sites, with every warning sorted into true and false alarm (exercise 17).

Done in 0.3: compare two runs (was "time machine").

## Dependencies

Runtime: Python standard library. Development: pytest (see `requirements-dev.txt`) and the `openssl` command.

## Licence and provenance

MIT, see [LICENSE](LICENSE). Header rules follow the
[MDN HTTP Observatory](https://github.com/mdn/mdn-http-observatory) and the
[OWASP Secure Headers Project](https://github.com/OWASP/secure-headers-project); no code was copied from either.
Written with the help of an AI coding assistant (Claude); I specified, reviewed and tested it.
