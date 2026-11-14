---
name: leads-universe
description: Build or check the list of U.S.-listed microcap companies (market cap from $5M to $300M) with market cap, source and date from yfinance. Use whenever a task needs the company universe, a slice of it for a parallel agent, or a deterministic market-cap check for a ticker, including checking that a company is under $300M. Market cap must always come from this tool, never from a post or a model.
---

# Universe and market cap (deterministic)

Two scripts, both pure code over yfinance. They exist so that market cap, the first hard gate, is never written by a model.

- `scripts/universe.py --out universe.json [--cap-min 5e6] [--cap-max 3e8] [--slice i/n] [--sectors "Healthcare,Technology"]`
  One paged query to Yahoo's screener returns every U.S.-listed equity (Nasdaq tiers, NYSE, NYSE American) in the band, about 2,000 names in about 10 calls and a few seconds. Each row has ticker, name, market cap, `market_cap_asof` date, source, sector and industry. The query is Ruben's from `src_capstone/universe.py`, made standalone. Free filters drop SPAC-style names and warrant, unit and rights tickers.
- `scripts/cap_check.py TICKER [TICKER ...] [--cap-max 3e8]` prints one JSON line per ticker with the market cap, whether it is in band, the source and a timestamp. `leads-verify` calls it for every candidate company before a lead is delivered.

## Slicing for parallel agents
`--slice i/n` keeps every n-th ticker (alphabetical) starting at i. Agents given different values of i get disjoint companies, so they never collect or deliver the same lead.

## Known gaps
Foreign issuers listed in the U.S. and some shells can remain; the screener has no country field. If a lead is about a foreign company the team will say so in a label, and the filter can be tightened here.
