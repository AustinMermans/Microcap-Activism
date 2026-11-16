---
name: leads-verify
description: Apply the hard gates to judged leads and write the verified list - market cap at or under $300M from yfinance with source and date, post inside the 90-day window, quote verbatim in the live copy of the post, the right company (typo tolerant), no existing activist at the company, and a U.S. headquarters per SEC EDGAR - then compute each lead's tier. Use whenever judged candidates need verifying before delivery, or when someone asks whether a lead is real, current, under the cap, about the right company or at a company that already has an activist.
---

# Verify (hard gates)

Nothing is delivered that has not passed here. The gates are code so they pass or fail the same way every time, and no model can talk its way past them.

`python scripts/verify_leads.py --judged judged.jsonl --universe universe.json --out-dir <round> [--max-leads 100] [--days 90] [--cap-max 3e8] [--activism <list>] [--non-us <list>]`
(`run_round.py finish` calls it; pass the lists there. Defaults: the snapshots `data/activism.json` and `data/non_us.json` in the plugin.)

For each judged post it:
1. checks the ticker is in this run's universe;
2. **activism**: drops the lead if the company is activist=true in the activism list (built by `leads-activism`: Schedule 13D Item 4 or contested proxy in the last 24 months); the gate cannot be skipped: a missing list or `--activism none` stops the run (fails closed); G1: a company the list does not exclude is also checked live on SEC EDGAR (`scripts/edgar_live.py`, cached per run in `RUN/edgar_gate5_cache`): a contested-proxy filing (PREC14A, DEFC14A, DFAN14A, PRRN14A, PREC14C, DEFC14C) in the last 24 months fails, a Schedule 13D/13D/A filed after the list's asof date (any 13D in the window for a company the list does not hold) whose Item 4 reads activist or ambiguous by leads-activism's rules fails, and an unreadable EDGAR fails closed; `verify_stats.json` reports `gate5_live`;
2b. **U.S. headquarters** (gate 6, cannot be skipped): a company in the non-U.S. list fails (its SEC business address is outside the U.S.); a company in the list's `us_tickers` passes; any other company is looked up live in SEC EDGAR (`scripts/us_companies.py`: business address in a U.S. state, DC or PR; with no address, U.S. incorporation and not a foreign private issuer). No SEC record, or SEC unreachable, fails the lead ("cannot confirm"). The evidence goes into the lead as `us_hq`;
3. **cap**: yfinance (`leads-universe/scripts/cap_check.py`) must return a market cap inside the band, recorded with source and timestamp;
4. re-fetches the post from its source: StockTwits API; the Arctic Shift archive for Reddit comments and submissions (Reddit pages cannot be fetched from here, so this route is labeled `archive`); iHub message page, TradingView minds API, Bluesky getPosts and the Stockhouse post page through `leads-collect/scripts/boards.py`; opt-in X candidates by original Post ID through the official API, with `X_BEARER_TOKEN` and an additional explicit `--x-lookup-max-usd` cap (default zero fails closed);
5. **window**: the date from that live copy must be inside the window;
6. **quote**: the judge's quote must appear verbatim in the live text (only whitespace, curly-quote and dash differences are tolerated);
7. **company**: evidence of the assigned company: cashtag, ticker, name, or a typo-tolerant name match (`scripts/match_company.py`). Other cashtags in the post are recorded.

Rubric v1: the lead keeps the judge's `owner_evidence`, `strength` and `sincerity`; the `tier` is recomputed by rule (A: explicit owner and strength 2+; B: implied owner and strength 2+, or explicit owner and strength 1; C: the rest), with the judge's own tier kept as `judge_tier`. The older `ownership` and `complaint` fields are filled too, for tools that still read them.

It keeps one lead per person (site and author), ranked by tier, owner evidence, strength, unflagged, recency, up to `--max-leads`, and writes `leads.json`, `gate_results.jsonl` (each failure with its reason) and `verify_stats.json` (gate failures by type, routes, distinct people, companies, tiers, sites).

## Using the result
- Failures are final. Do not edit a quote, a date or a market cap to rescue a lead; go back to collecting or judging instead.
- If a gate fails often, fix the cause upstream: quote failures mean the judge is paraphrasing, live-fetch failures mean a venue is rate limiting or blocking.
- `scripts/gates.py` holds the pure gate functions.
- Refresh the U.S. list: after `leads-activism` scans the full universe, `python scripts/us_companies.py --universe <work>/universe_full.json --cache <work>/cache --fetch-missing` (writes `data/non_us.json`; same format as the workspace list, plus `asof` and `us_tickers`).
