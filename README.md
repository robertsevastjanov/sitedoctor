# SiteDoctor

"The site is down" is not a diagnosis. SiteDoctor checks a website layer by layer and says **which layer** is
broken: DNS → TCP → TLS certificate → HTTP status and redirects → security headers → latency.

    python3 -m sitedoctor serve                 # local web page: http://127.0.0.1:8765
    python3 -m sitedoctor https://example.com
    python3 -m sitedoctor example.com --runs 7 --md report.md --json report.json --prom report.prom

- Python standard library only; nothing to install to run it.
- Exit code 0 = fine, 1 = warnings, 2 = failure, so it can run from cron, CI or a monitoring job.
- `--prom` writes Prometheus text format (for node_exporter's textfile collector → Grafana).
- A broken site is a result, never a crash: every check returns a finding.

## Tests

    python3 -m venv .venv && .venv/bin/pip install pytest
    .venv/bin/python -m pytest        # 29 tests, no internet needed

The tests start local HTTP and HTTPS servers with throw-away certificates (made with `openssl`), so they cover a
trusted certificate, an untrusted one, one that expires in 10 days, redirects, a redirect loop, a 404, a closed
port and a DNS failure.

## 0.2 (2026-12-16): journey UI, broken links, root cause first

- Web page: one address field; the request's path (Name → Connection → Certificate → Server → Protection → Links →
  Speed) lights up as each real check finishes; the first problem opens with a plain explanation and the raw
  evidence. Screenshots in `examples/screenshots/`. Case study: `docs/CASE_STUDY.md`. Competitors: `docs/COMPETITORS.md`.
- Fault benchmark `bench/benchmark.py` (11 local scenarios, 15 planted faults): 0.1 found 14/15 with 5 false
  alarms; 0.2 finds 15/15 with 0 (`bench/results/`).

## Verified on 2026-12-15

- 17/17 tests passed on macOS (Python 3.14) and in a Linux container (`python:3.14-slim` under Colima).
- Real runs on two of my own sites, reports in `examples/`:
  - reconcilegarage.netlify.app: all checks OK, TLS 1.3, certificate valid 94 more days, median 336 ms.
  - bureaugame.netlify.app: WARN, no `frame-ancestors` / `X-Frame-Options`, so the page can be framed.
- The first real run reported every HTTPS site as broken: the python.org build of Python on macOS has no CA
  bundle. The tool now finds a trust store (`SSL_CERT_FILE`, Python default, certifi, `/etc/ssl/cert.pem`) and a
  test guards it. The bug was in the tool, not the sites: a monitoring tool has to be checked for false alarms.

## Limits (honest)

- Latency is measured from this machine only; it is not a global uptime monitor.
- The header review follows public recommendations; it is not a security audit or a penetration test.
- No scheduling, alerting or history yet (see exercises).

## References

Rules follow the recommendations of the [MDN HTTP Observatory](https://github.com/mdn/mdn-http-observatory)
(MPL-2.0) and the [OWASP Secure Headers Project](https://github.com/OWASP/secure-headers-project) (Apache-2.0).
No code was copied from either. Built with AI assistance (Claude); design, review and verification are mine.
