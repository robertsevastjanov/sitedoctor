# Security notes

SiteDoctor makes network requests on behalf of whoever uses it. This file describes what it protects against,
what an independent review found, and what is still open. It is not a certification.

## Threat model

| Who | What they could try | Protection |
|---|---|---|
| A website you visit in the same browser | Make your local SiteDoctor send requests (CSRF) | API needs `X-SiteDoctor: 1` and a same-origin `Origin`; `?url=` never starts a check |
| A website using DNS rebinding | Make its name point at 127.0.0.1 so the browser talks to SiteDoctor as that site | `Host` must be `127.0.0.1:port` or `localhost:port` |
| The site being checked | Redirect SiteDoctor into your LAN, router or cloud metadata (SSRF) | Every hop resolved and checked by `NetworkPolicy`; connection pinned to the checked address |
| The site being checked | Hold SiteDoctor forever with a slow answer | Wall-clock deadline per request, time budgets, at most 2 parallel diagnoses |
| The site being checked | Put HTML or Markdown into headers to inject into the page or reports | Text nodes only in `static/app.js` (`h()`), a page policy without inline script, `report._md()`, `report._label()`, `report._cell()` |

## Review of 0.2.0 (2026-12-16)

Reviewer: a separate AI agent with read-only access to tag `v0.2.0`, probing local test servers only. P marks a
finding confirmed by a probe, C one found by reading the code.

| # | Level | Finding | Fix in 0.2.1 | Regression test |
|---|---|---|---|---|
| 1 | medium | `?url=` started a check automatically, so another site could open the page and trigger requests into your LAN (C, P) | the link only fills in the field | manual browser check; `index.html` |
| 2 | medium | Redirects followed to any host, port or scheme, including private addresses (P) | policy check on every hop, http/https only | `test_redirects_into_private_network_or_other_schemes_are_blocked` |
| 3 | medium | Private targets accepted, including `2130706433` and `0x7f.1` (P) | refused unless `--allow-private` | `test_real_decimal_ip_is_refused_by_default`, `test_local_target_refused_by_default_and_stops_the_journey` |
| 4 | medium | Timeouts were per socket operation; a slow-drip server held one diagnosis for 241 s (P) | wall-clock deadline per request; the same server is now cut off after the 10 s HTTP limit | `test_slow_drip_server_is_cut_off_at_the_deadline` |
| 5 | low | No limit on parallel diagnoses (P) | at most 2, otherwise HTTP 429 | `test_parallel_limit_returns_429` |
| 6 | low | Malformed input crashed the CLI (P) | `normalise_url` validates first; CLI prints a message and exits 2 | `test_bad_input_is_refused_before_any_network` |
| 7 | low | Prometheus label injection (P) | escaping per the exposition format | `test_prometheus_line_injection_from_the_review` |
| 8 | low | Markdown table and image injection (P) | escaping of `| [ ] ! # * _` and backticks, `<` and `>` | `test_markdown_image_and_heading_injection_is_neutralised` |

The reviewer also confirmed that the Host check, the cross-origin checks, the 1 MB body cap and the escaping in
the page were working in 0.2.0.

## Still open

- `check_tls` and `check_http` open separate connections, so on a load-balanced site the certificate and the
  HTTP answer can come from different servers.
- DNS lookups use the operating system resolver, which has its own timeout that SiteDoctor does not control.
- The automated commit review of 0.2.1 did not run (the service returned HTTP 429). No second independent
  review of 0.2.1 has been done yet.

## 0.3 (2026-12-19): page checks

- Page checks read the HTML already downloaded (1 MB cap); they make no request of their own.
- Text taken from the page (image addresses, field names, the title) becomes text nodes in the web page (`h`), is
  escaped in Markdown (`_md`) and stays plain data in JSON. `tests/test_history.py` and `tests/e2e/workflow.cjs`
  check that no markup from the site is rendered.
- A self-review found that a page with tens of thousands of unclosed links would have made the link-text rule
  copy text into every open link (time growing with the square of the page size; found by reading the code,
  not measured). Fixed: an open `<a>` is closed when the next one starts, nesting is capped at 8 and only a
  yes/no "has text" is kept. Regression test: `test_hostile_page_stays_fast` (about 1 MB in 1.06 s on 2026-12-19).

## After 0.3.0 (2026-12-23): working screens, not released yet

Checked by the author's own tests only; there was no independent review of this part.

- The page is five files without inline script or style, so its policy is `script-src 'self'; style-src 'self'`.
- **Try sample** starts a shop on 127.0.0.1 and takes a version, never an address. Its rule (`sample.OneServer`) reaches
  that one port. For typed addresses nothing changed: `test_typed_private_addresses_are_refused_also_while_the_sample_runs`
  also types the address of the running sample and proves that not one request reaches it.
- **Test path** accepts a path that starts with one `/` and requests it on the checked site, under the same policy.
- A report opened from a file is untrusted input: only known fields are kept, at most 4 MB, and a CSV cell that starts
  like a formula is defused.
- **Site** opens addresses it finds on a site. Each one goes through the same policy as a typed address and must be on the
  same host and port; a redirect to another host is named, not followed. Limits: 50 pages, 200 requests, 90 s, 5,000
  addresses remembered, 5 variants after the question mark. A saved site record is untrusted input: 5,000 random changes
  were either refused with a sentence or read (`test_a_changed_file_is_refused_or_read_and_never_breaks`).
- Text of a site is printed in the terminal. Until 0.3.0 its control characters went through, so a title could change the
  window title or clear the screen. Now they become visible signs (`test_a_site_cannot_steer_the_terminal`).
- Links offered for copying are escaped, and a path such as `//other.example/x` is offered as `/.//other.example/x`, which
  stays on the site (`test_a_proposed_link_never_leads_to_another_site`). Both found by an automated review on 2026-12-23.
- **Cancel** or closing the tab stops new connections to the site (`test_cancel_stops_new_connections`,
  `test_cancel_stops_the_reading_of_a_site`). The one request
  that is already open ends by itself or at its deadline.
- The last result is kept in the session storage of the tab, so that a reload does not lose it. The browser removes it
  when the tab is closed.
