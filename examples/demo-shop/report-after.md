# SiteDoctor report: https://localhost:59206/

Checked 2026-12-23 00:19 UTC. Overall: **WARN**

Sample data: Demo Bakery, a fictional shop that SiteDoctor runs on this computer.

| Check | Result | Details |
|---|---|---|
| dns | OK | localhost → 127.0.0.1, ::1 |
| tcp | OK | connected to localhost:59206 in 1 ms |
| tls | OK | TLSv1.3, issuer Demo Bakery sample, expires in 199 days |
| http | OK | 200 |
| hsts | OK | Strict-Transport-Security present |
| csp | OK | Content-Security-Policy present |
| nosniff | OK | X-Content-Type-Options: nosniff |
| framing | OK | clickjacking protection present |
| referrer | OK | Referrer-Policy present |
| disclosure | info | Server header shows a version: BaseHTTP/0.6 Python/3.14.0 |
| seo | OK | title, description and one main heading present |
| access | WARN | 1 image(s) without alt text (WCAG 1.1.1) |
| forms | OK | 3 form(s), no password problems found |
| weight | OK | HTML 2 KB · 5 scripts · 0 stylesheets · 3 images |
| links | OK | all 11 same-site links work |
| latency | OK | median 9 ms over 3/3 runs (min 8, max 19) |

## Page details

- WARN 1 image(s) without alt text (WCAG 1.1.1) (for example: /img/croissant.png)

## Changes since 2026-12-23 00:19 UTC

**Fixed: 16**
- FAIL Strict-Transport-Security missing: browsers may still try plain HTTP
- WARN 4 form field(s) without a label (WCAG 1.3.1); a placeholder is not a label
- WARN &lt;html&gt; has no lang: screen readers have to guess the language (WCAG 3.1.1)
- WARN 2 link(s) or button(s) without readable text (WCAG 2.4.4)
- WARN the viewport blocks zooming: people who need larger text cannot zoom (WCAG 1.4.4)
- WARN Content-Security-Policy missing: no second line of defence against XSS
- WARN X-Powered-By reveals the stack: PHP/7.4.3
- WARN a form with a password uses GET: the password ends up in the address and in server logs
- WARN no X-Frame-Options or CSP frame-ancestors: the page can be framed (clickjacking)
- WARN 1 of 12 links broken: /old-offer (404)
- WARN X-Content-Type-Options: nosniff missing
- WARN Referrer-Policy missing
- WARN no meta description: search engines choose a snippet themselves
- WARN robots meta says noindex: search engines are told not to list this page
- WARN no &lt;title&gt;: search results and browser tabs show only the address
- WARN 5 script(s) in &lt;head&gt; without async or defer delay the first paint

**New: 0**

**Still open: 1**
- WARN 1 image(s) without alt text (WCAG 1.1.1)
