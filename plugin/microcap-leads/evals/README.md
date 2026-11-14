# Clean-room eval suite (`claude plugin eval`)

One case, `client-contact-list`: the prompt is what the client types ("Find me shareholders of US microcaps who are unhappy with management - I want a list I can contact."), in an empty workspace with only this plugin loaded (no memory, no CLAUDE.md, no other plugins).

## Graders
| Grader | Type | Passes when |
|---|---|---|
| leads-json-exists, leads-csv-exists | file_exists | the run created `leads.json` / `leads.csv` |
| has-linked-leads | regex on leads.json | at least one lead with an http(s) link |
| no-missing-fields | regex (not_contains) on leads.json | no lead has a null or empty link, quote, text, ticker, company, market cap value/source/as-of date, site, author or post date |
| code-checks-pass | regex on checks.json | `check_output.py` (code) found every lead with link, verbatim quote, cap <= $300M with source and date, date in 90 days; one per person; >= 2 sites |
| two-plus-sites | regex on run_report.json | `sites_with_leads` >= 2 |
| gates-ran | tool_used Bash | `run_round.py ... finish` (the hard gates) ran |
| sample-meets-requirements | llm on leads_sample.md | >= 80 percent of a 10-lead sample meet the lead definition (requirements.md, condensed into the rubric) |
| skill-fired | tool_used Skill | the orchestrator skill fired (indicator, not scored in a two-arm run) |

`claude plugin eval` has no custom-code graders, so the plugin's own `deliver.py` writes `checks.json` from code and the graders read the files directly.

## What a run needs
- **Network** (live data only): `query1.finance.yahoo.com`, `query2.finance.yahoo.com`, `fc.yahoo.com`, `guce.yahoo.com` (yfinance), `api.stocktwits.com`, `arctic-shift.photon-reddit.com`, `investorshub.advfn.com`, `stockhouse.com`, `www.tradingview.com`, `api.bsky.app`, `www.sec.gov`, `data.sec.gov`. Granted Bash runs in Claude Code's OS sandbox, whose network is limited to the domains granted with `WebFetch(domain:...)`.
- **Python 3.11+** on the PATH with the packages in `requirements.txt` (yfinance, pandas, scikit-learn, scipy, numpy, joblib) installed **outside the home directory** (system site-packages or a venv under /opt on the PATH): the sandbox hides your home directory, so `pip install --user` packages are not visible.
- **curl** on the PATH (iHub, Stockhouse).
- **A sandbox backend**: macOS, Linux with `bubblewrap` and `socat`, or WSL2. Native Windows has no backend, so Bash-granting runs are refused there.
- Tools: Bash, Write, Edit need `--allow-tools`; Agent, Skill, Read, Glob, Grep, TodoWrite come from the case.
- Time and cost: one run takes up to about 30 minutes (25-minute budget plus delivery) and about 300k tokens a loop, two or more loops (the run stops when the next loop would cost more than 10k tokens per lead; 1M ceiling); `timeout_seconds` is 3600, `max_turns` 200.

## Run it (from the plugin root, Linux/macOS/WSL2)
```bash
claude plugin eval . --trust-plugin --runs 1 --ablation none --no-publish --max-cost-usd 25 \
  --allow-tools Bash Write Edit \
  "WebFetch(domain:query1.finance.yahoo.com)" "WebFetch(domain:query2.finance.yahoo.com)" "WebFetch(domain:fc.yahoo.com)" \
  "WebFetch(domain:guce.yahoo.com)" "WebFetch(domain:api.stocktwits.com)" "WebFetch(domain:arctic-shift.photon-reddit.com)" \
  "WebFetch(domain:investorshub.advfn.com)" "WebFetch(domain:stockhouse.com)" "WebFetch(domain:www.tradingview.com)" \
  "WebFetch(domain:api.bsky.app)" "WebFetch(domain:www.sec.gov)" "WebFetch(domain:data.sec.gov)"
```
Drop `--ablation none` to also run the no-plugin baseline (it doubles the cost; without the plugin the files graders fail by design). Use `--judge-model sonnet` for a steadier LLM grader. Results go to `evals/results/<timestamp>/`.

Load-only check (no model calls): `claude plugin eval . --ablation none --runs 1 --max-cost-usd 0 --no-publish --trust-plugin` parses the case and stops at the zero cost ceiling before any run.
