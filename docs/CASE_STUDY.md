# SiteDoctor 0.2: case study

Updated for 0.2.1 (security hardening, 2026-12-16).

**Problem.** "The site is down" is not a diagnosis. A small web team or a support person needs to know *which
layer* failed (name, connection, certificate, server, protection, links, speed) and how to say it to a client.

**Target user.** A junior web developer or support specialist handling a client's site (a situation I know from
commercial web work), not a monitoring team.

**Requirements.** One input, one action; plain-language verdict; full technical evidence on demand; no account;
nothing leaves the machine except requests to the site being checked; works offline in tests.

**Architecture.** Python standard library only.
`checks.py` (DNS/TCP/TLS/HTTP/latency) → `headers.py`, `links.py` → `cli.iter_diagnose()` (a generator that yields
each finding as soon as it is known) → three outputs: CLI reports (Markdown/JSON/Prometheus), and `web.py`, a local
server that streams findings as JSON lines to a single HTML page (`static/index.html`, no framework, no build).

**Signature interaction.** The page draws the path of a request as seven stations. Each lights up when its real
check finishes (no artificial delay); the first problem opens automatically with a plain explanation and the raw
evidence behind a "technical evidence" toggle. Screenshots: `examples/screenshots/` (real, 2026-12-16).

**Decisions and alternatives.**
- Streaming JSON lines over `fetch` instead of Server-Sent Events: `fetch` can send the custom header that the
  CSRF protection needs; `EventSource` cannot.
- Root cause first: after an HTTP failure SiteDoctor stops (no header review of an error page, no timing).
  Chosen because the benchmark showed those extra warnings were 5 false alarms burying the real fault.
- External links are counted but never fetched: the tool contacts only the site the user typed.

**Security.** The web server binds to 127.0.0.1, refuses any other `Host` header (DNS rebinding), requires
`X-SiteDoctor: 1` and a same-origin `Origin` on the API, sends CSP, nosniff and no-referrer, and logs nothing.
In 0.2.1, after an independent review, it also refuses private and local addresses on every redirect hop,
pins the connection to the checked address, applies wall-clock deadlines and runs at most two diagnoses at a
time. See `docs/SECURITY.md`.

**Testing and measurement (2026-12-16, MacBook M4, Python 3.14).**
- 29 tests in 0.2.0, 75 in 0.2.1: checks, headers, links, report formats, web server security, network policy
  and slow servers, all against local servers with throw-away certificates.
- Fault benchmark, 11 scenarios / 15 planted faults:

| Version | Detected | False alarms | Fully correct scenarios |
|---|---|---|---|
| 0.1 (baseline) | 14/15 (93%) | 5 | 9/11 |
| 0.2 | 15/15 (100%) | 0 | 11/11 |

  The scenarios were written by the same person who wrote the checks, so 100% means "does what it was designed to
  do", not "finds every real-world fault".
- Real sites: bureaugame.netlify.app → works, 1 warning (no clickjacking protection); a non-existent domain →
  stops at Name with a plain explanation.

**Known limitations.** The whole-site check stops at a page limit and does not run JavaScript; latency from one machine; English UI only; no history, alerts
or multi-site view; header rules are recommendations, not a security audit; not tested on Windows or with a
screen reader.

**Personal contribution.** Author: Roberts Sevastjanovs. I chose the
scope, reviewed the code and ran the checks. My own verification is the exercises in `exercises/`; until I have
done them, I describe my level honestly as "can explain and modify", not "designed it alone".

**Next.** Latvian UI; mixed-content check (my exercise 3); multi-site batch report for one agency; the same
benchmark run against a competitor's free tier.
