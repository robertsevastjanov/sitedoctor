# SiteDoctor fault benchmark: after-links (2026-12-16)

Detected **15/15** planted faults (100%), **0** false alarms, 11/11 scenarios fully correct, median 11 ms.

| Scenario | Expected | Missed | False alarms | ms |
|---|---|---|---|---|
| healthy site | — | — | — | 30 |
| untrusted certificate | http, tls | — | — | 57 |
| certificate expires in 10 days | tls | — | — | 15 |
| page not found (404) | http | — | — | 7 |
| redirect loop | http | — | — | 18 |
| plain HTTP, no HTTPS redirect | http | — | — | 3 |
| server not listening | tcp | — | — | 0 |
| domain does not resolve | dns | — | — | 1 |
| no security headers | csp, framing, hsts, nosniff, referrer | — | — | 11 |
| stack disclosed in headers | disclosure | — | — | 11 |
| broken internal links | links | — | — | 16 |
