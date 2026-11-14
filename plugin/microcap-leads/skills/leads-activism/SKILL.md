---
name: leads-activism
description: Build or refresh the activism exclusion list - U.S. microcaps that already have an activist (a Schedule 13D or 13D/A in the last 24 months whose Item 4 states activist plans, or a contested-proxy filing) - from SEC EDGAR, reading the ambiguous Item 4 texts yourself. Use before a lead search when the list is missing or older than 30 days, or whenever someone asks whether a company already has an activist. It is an exclusion list, never a lead source.
---

# Activism exclusion list (hard gate 5)

The client wants to be the first activist at a company, so leads at companies that already have one are dropped. Code reads EDGAR and sorts the clear cases; you read the ambiguous Item 4 texts and decide. Script: `scripts/activism.py` (Python, `PYTHONWARNINGS=ignore`, `PYTHONUTF8=1`). SEC fair access: at most 7 requests per second with a contact User-Agent, built in; a throttle answer is waited out, never bypassed.

## 1. Is the list fresh?
`python scripts/activism.py fresh --out <list> [--max-age-days 30]` prints `{exists, asof, age_days, fresh, activist}`. If `fresh` is true, stop: use the list as it is.

## 2. Scan
`python scripts/activism.py scan --universe <universe.json> --work <work dir> [--months 24]`
- The universe is any file with `{"rows": [{"ticker", "name"}, ...]}`: the full screener universe (`leads-universe/scripts/universe.py --out <file>`, about 2,000 names, about 15 minutes) or a smaller slice.
- For every ticker: EDGAR submissions (filings where the company is the subject), then:
  - a contested-proxy filing (PREC14A, DEFC14A) in the window marks the company activist at once;
  - otherwise each SC 13D, SC 13D/A, SCHEDULE 13D or SCHEDULE 13D/A in the window has its Item 4 (Purpose of Transaction) extracted and classified by keyword rules as activist, passive, or ambiguous. Amendments that do not restate Item 4 fall back to older 13Ds.
- Writes `<work>/activism_raw.json` and `<work>/ambiguous.json` (the Item 4 texts you must read). Raw responses are cached in `<work>/cache`.

## 3. Read the ambiguous filings and decide
Read `<work>/ambiguous.json` in slices with Python (ticker, accession, filer, tags and the Item 4 text; about 20 rows at a time). For each accession decide:
- **activist: true** when the filer states a specific intent or action to influence the company: board seats or nominations, a proxy contest, demands or letters to the board, pushing a sale, merger or strategic alternatives, management or governance changes, calling a special meeting, a cooperation or settlement agreement with the company, a working group set up after its pressure.
- **activist: false** when it is only "may" boilerplate with a generic reservation of rights, a founder, officer or director, a venture or financing holder whose board designees come with the financing, or a buyer under a merger or purchase agreement.
Write `<work>/decisions.json` as `{"<accession>": {"activist": true|false, "why": "under 15 words"}}`, covering every accession in `ambiguous.json`. If there are more than about 150, split them across subagents (description `<tag>/activism-<k>`), each writing its own part, and merge the parts into one file.

## 4. Write the list
`python scripts/activism.py decide --work <work dir> --decisions <work>/decisions.json --out <list>` refuses while any ambiguous filing is undecided. The list has one row per company with any 13D or contested proxy: `activist` true or false, filer, form, filing date, URL, an Item 4 excerpt and the reason.

## 4b. Recheck a few companies (no full rescan)
`python scripts/activism.py recheck --out <list> --tickers T1,T2 --work <work dir> [--decisions <file>]` re-scans only those companies and replaces their rows (a contested proxy, any of PREC14A, DEFC14A, DFAN14A, PRRN14A, PREC14C, DEFC14C, marks a company activist by itself; an ambiguous 13D needs a decision). Use it when a live gate-5 failure or the news shows the list missed a company (G1: BARK and CTNT were rechecked this way).

## Using the list
Pass the list path as `--activism <list>` to `search.py seed` and `search.py expand` (activist companies are not searched), to `run_round.py finish` (hard gate 5 drops their leads with the reason `activism: existing activist`), and to `final.py`. Refresh monthly or before a big run. Boilerplate "acquired for investment purposes" with only a generic reservation of rights is passive and never excludes a company.
