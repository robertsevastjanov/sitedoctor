# Competitors and donors (researched 2026-12-16)

Feature claims below come from vendor pages and search snippets on 2026-12-16. **Not tested by me.** Prices
on third-party pages contradicted each other; confirm on the vendor's own page before quoting any of them.

| Product | What it is | Overlap with SiteDoctor | Source |
|---|---|---|---|
| Oh Dear | Hosted monitoring "for web agencies": uptime, SSL, DNS, broken links, per-client alerts, monthly client reports | **Large**: it already does the agency multi-site workflow | https://ohdear.app/for/web-agencies |
| UptimeRobot | Hosted uptime monitor; free plan 50 monitors / 5 min; SSL-expiry alerts reported as paid-only | Uptime + certificate | https://uptimerobot.com/pricing/ |
| Checkly | Synthetic + API monitoring (Playwright-based); free Hobby tier; paid tiers (prices inconsistent across sources) | Scripted browser checks | https://checklyhq.com/pricing |
| Canary Warden, UppSite, SiteBrief, Grevlo | Smaller agency-focused tools (SSL, DNS, broken links, PDF/branded reports) | Medium | alternativeto.net / producthunt listings |
| Uptime Kuma (MIT, self-hosted) | Open-source uptime dashboard | Uptime, self-hosting | https://github.com/louislam/uptime-kuma |
| MDN HTTP Observatory (MPL-2.0) | Security-header grading | Header rules (used as reference) | https://github.com/mdn/mdn-http-observatory |

## What this means (honest)
- "Monitoring for agencies" is **already served** (Oh Dear and others). Competing there as a SaaS is not realistic now.
- The narrow gap SiteDoctor targets is different: a **one-shot diagnosis that explains which layer failed, in plain
  words, during a support conversation**, running locally with no account and contacting only the site entered.
  That is closer to what a junior support/web person does when a client says "the site is down".
- Commercial hypothesis (unvalidated): free open-source tool + paid "site health check" service for small Latvian
  businesses (one report, fixed price). No customers, no price tested.

## Benchmark criteria SiteDoctor measures itself on
Detection rate on planted faults, false alarms, scenarios fully correct, time per diagnosis
(`bench/benchmark.py`). The same benchmark has **not** been run against competitors.
