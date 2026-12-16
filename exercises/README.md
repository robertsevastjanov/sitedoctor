# Exercises (without AI; time yourself)

| # | Task | Skill | Time |
|---|---|---|---|
| 1 | Without reading the code: run `python3 -m sitedoctor` on 3 sites and explain each line of one report aloud, as to a customer | support communication | 20 min |
| 2 | Find the same facts by hand: `dig`, `nc -vz host 443`, `openssl s_client -connect host:443 -servername host`, `curl -sI`. Write which command answers which row | Linux networking | 40 min |
| 3 | Make `exercises/test_ex03_mixed_content.py` pass: add a check that warns when an HTTPS page loads `http://` scripts or styles | HTTP, testing | 60 min |
| 4 | Add `--watch 60`: re-check every 60 s and print only when a status changes | monitoring | 45 min |
| 5 | Write a Dockerfile that runs the tests, and a `compose.yaml` that runs SiteDoctor against a local nginx container | Docker | 60 min |
| 6 | Interview drill: "a user says the site is down, what do you do?" Answer in 2 minutes, layer by layer | interview | 15 min |

Exercise 3: `.venv/bin/python -m pytest exercises/test_ex03_mixed_content.py`

## Exercises for 0.2 (journey UI, links, root-cause-first)

| # | Type | Task | Done when |
|---|---|---|---|
| 7 | Code reading | In `cli.py`, explain in 5 sentences why `_html` is removed **before** `yield http_f`, and what would leak to the browser otherwise | You can say it aloud without notes |
| 8 | Debugging | Delete the line `if http_f.status == "fail": return` in `iter_diagnose`, run `bench/benchmark.py --label exp`, and explain each new false alarm. Then restore it | Your explanation names the scenario and the 5 checks |
| 9 | Security | Using `curl`, show that `/api/diagnose` refuses a request without `X-SiteDoctor` and with `Host: evil.example`. Write why each rule exists | Two refused requests + 2 sentences |
| 10 | Implementation | Add `--max-links N` to the CLI (default 40). Write the test first in `tests/test_links.py` | New test fails before, passes after; all other tests still pass |
| 11 | Benchmark | Add a 12th scenario to `bench/benchmark.py`: a site that redirects HTTPS → HTTP. Decide what SiteDoctor *should* report, then check whether it does | Scenario added; result recorded honestly, even if it is a miss |

Interview questions for 0.2: Why stream findings instead of returning one JSON? · What is DNS rebinding and how does
the Host check stop it? · Why are external links not fetched? · What does "100% on your own benchmark" prove, and
what does it not prove?

## Exercises for 0.2.1 (security)

| # | Type | Task | Done when |
|---|---|---|---|
| 12 | Reproduce | Start `python3 -m sitedoctor serve`, then run `python3 -m sitedoctor http://127.0.0.1:8765/` and `python3 -m sitedoctor http://2130706433/`. Explain why both are refused and what `2130706433` is | You can convert the number to dotted form on paper |
| 13 | Debugging | In `safety.py`, make `is_public()` return `True` for everything. Run `pytest tests/test_safety.py`. List which tests fail and what attack each one stands for. Restore the line | A table: test name, attack, why it matters |
| 14 | Implementation | Add `--deadline SECONDS` to the CLI that replaces the 10 s HTTP limit. Test it with the `/drip-body` route in `tests/servers.py` | New test fails before and passes after |
| 15 | Explain | Draw on paper what happens when a public site answers `302 Location: http://169.254.169.254/` in 0.2.0 and in 0.2.1 | The drawing shows where 0.2.1 stops |
