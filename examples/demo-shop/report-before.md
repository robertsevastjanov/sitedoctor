# SiteDoctor report: https://localhost:59206/

Checked 2026-12-23 00:19 UTC. Overall: **FAIL**

Sample data: Demo Bakery, a fictional shop that SiteDoctor runs on this computer.

| Check | Result | Details |
|---|---|---|
| dns | OK | localhost → 127.0.0.1, ::1 |
| tcp | OK | connected to localhost:59206 in 0 ms |
| tls | OK | TLSv1.3, issuer Demo Bakery sample, expires in 199 days |
| http | OK | 200 |
| hsts | FAIL | Strict-Transport-Security missing: browsers may still try plain HTTP |
| csp | WARN | Content-Security-Policy missing: no second line of defence against XSS |
| nosniff | WARN | X-Content-Type-Options: nosniff missing |
| framing | WARN | no X-Frame-Options or CSP frame-ancestors: the page can be framed (clickjacking) |
| referrer | WARN | Referrer-Policy missing |
| disclosure | WARN | X-Powered-By reveals the stack: PHP/7.4.3 |
| disclosure | info | Server header shows a version: BaseHTTP/0.6 Python/3.14.0 |
| seo | WARN | no &lt;title&gt;: search results and browser tabs show only the address; no meta description: search engines choose a snippet themselves; 2 more |
| access | WARN | &lt;html&gt; has no lang: screen readers have to guess the language (WCAG 3.1.1); 3 image(s) without alt text (WCAG 1.1.1); 3 more |
| forms | WARN | a form with a password uses GET: the password ends up in the address and in server logs |
| weight | WARN | HTML 1 KB · 5 scripts · 0 stylesheets · 3 images; 5 script(s) in &lt;head&gt; without async or defer delay the first paint |
| links | WARN | 1 of 12 links broken: /old-offer (404) |
| latency | OK | median 13 ms over 3/3 runs (min 9, max 14) |

## Page details

- WARN no &lt;title&gt;: search results and browser tabs show only the address
- WARN no meta description: search engines choose a snippet themselves
- WARN robots meta says noindex: search engines are told not to list this page
- info 2 &lt;h1&gt; headings; one main heading is clearer
- WARN &lt;html&gt; has no lang: screen readers have to guess the language (WCAG 3.1.1)
- WARN 3 image(s) without alt text (WCAG 1.1.1) (for example: /img/logo.png, /img/rye.png, /img/croissant.png)
- WARN 4 form field(s) without a label (WCAG 1.3.1); a placeholder is not a label (for example: q, user, password, email)
- WARN 2 link(s) or button(s) without readable text (WCAG 2.4.4) (for example: /, /cart)
- WARN the viewport blocks zooming: people who need larger text cannot zoom (WCAG 1.4.4)
- WARN a form with a password uses GET: the password ends up in the address and in server logs (for example: /login)
- WARN 5 script(s) in &lt;head&gt; without async or defer delay the first paint (for example: /js/jquery.js, /js/slider.js, /js/cart.js, /js/analytics-placeholder.js, /js/chat.js)
