# Targets, metrics and round layout

## Targets
- 100 leads per full run.
- A minimum number of distinct people (one lead per person).
- Concentration: leads per company (mean and max); more per company is better for the client, who wants situations where many holders are unhappy.
- A dollar and time budget per run (the round config states it).

## Hard gates (must pass for 100 percent of delivered leads)
1. Market cap at or under $300M, from the deterministic yfinance tool, with source and date.
2. Post inside the 90-day window (date from the live copy).
3. Quote verbatim in the live copy of the post.
4. The right ticker and company (cashtag, ticker, name or typo-tolerant name evidence).
5. No existing activist at the company (Schedule 13D Item 4 or contested proxy in 24 months; leads-activism list, default snapshot `data/activism.json`).
6. U.S. headquarters per the SEC EDGAR business address (`data/non_us.json`, live EDGAR lookup for companies the list does not cover).

## Quality rule
See `requirements.md`: hard gates (including no existing activist and U.S. headquarters), the quality measure (share "fine to list"), graded owner evidence and complaint strength, tiers A/B/C, and the site-diversity rule (at least 2 sites; widen, never delete for a share).

## Event pivot metrics (O2)
run_report.json `events`: companies_scanned, companies_with_events (and share of the universe), by_type, sec_requests, seconds, event companies
planned per loop and gated leads at event companies per loop, leads_from_event_companies, share_of_leads_from_event_companies, leads_by_event_type.
Each lead at an event company carries event_type, event_label, event_form, event_date, event_url, event_score, event_types.

## Metrics per round
tokens per lead, seconds per lead, independently QA-accepted leads, current-rule human Good/Bad and Contact Yes/No decisions when available, gate pass rate, stage survival with drop reasons, distinct people, leads per company. Missing human labels remain unmeasured.

## Run directory (V1/V2 state graph, `state.py`)
```
RUN/
  run.json          start time, target (50), time budget (1500 s), tokens-per-lead stop (40k), token ceiling (1.3M backstop), lists, StockTwits requests used
  universe.json     live yfinance universe minus activist and non-U.S. companies
  companies.json    per company: stage unseen/probed/active/done/parked, hits (judge keeps), leads, posts, searches and pages per site
  sites.json        per site: searches, posts, keeps, leads, yield, state candidate/trial/active/cooling/retired, history per loop
  agents.jsonl      subagent usage noted from task notifications (state.py note), with the loop
  cursors/<site>.json   resume points (StockTwits max id, iHub page, TradingView cursor, subreddit oldest), dead boards
  history_persons.txt   O0: people (site:author) in the delivery history at init; excluded unless --include-history-repeats
  loop_<n>/history_excluded.jsonl, loop_<n>/stages/history_exclusion.json   O0: posts dropped because their author was delivered before
  events.json       O2: SEC EDGAR events of the last 30 days per universe company (events.py scan, the EVENTS step before loop 1): window,
                    requests, by_type, order (by score), events{TICKER: {score, types, top{type,label,form,date,url}, events[]}}
  events_cache/     O2: the SEC daily form indexes and full-text search pages read by this run (kept for this run only)
  (beside RUN) microcap-leads-history.jsonl, microcap-leads-sources.json   O0: delivery history and source register, kept across runs
  loop_<n>/         plan.json (batch, pages, request budget, deadlines), cand_<site>.jsonl, searched_<site>.jsonl, collect_stats/<site>.json,
                    then the round layout below (candidates.jsonl, shortlist_preranked.jsonl, ranker_dropped.jsonl, chunks_t0/, chunks/, grade/, judged.jsonl,
                    leads.json, stages/ incl. ranker.json and state_update.json with block rates)
  delivered.json    final.py over every loop; stages/final.json, status.json
OUT (current directory): leads.json  leads.csv  label/index.html  run_report.json  leads_sample.md  checks.json
```
Stop rule (V2): >= 50 delivered leads with >= 2 sites and >= 20 percent from sites other than StockTwits; or 25 minutes (no room for a loop);
or at least 2 loops ran and the next loop's projected tokens per lead exceed 40k (last loop's noted tokens + 40k orchestrator share, over the
leads it added). Loop 2 is the snowball. Delivered leads are ranked by the judge's crit_score, then owner_score (1-5 each).

## Round directory
```
<round>/
  universe.json  candidates.jsonl  candidates_evidence.jsonl  shortlist.jsonl  shortlist_t1.jsonl  judged.jsonl
  cheap_filter_dropped.jsonl   posts the cheap code filter dropped before tier 0, with reason
  chunks_t0/     tier-0 chunks and prejudge verdicts      chunks/   tier-1 chunks and judge verdicts
  grade/         tier-2 grader chunks (judge keeps + quotes), grader verdicts, removed.json
  judged_pregrade.jsonl   the judge's keeps before the grader's removals (judged.jsonl is after)
  stages/        collect_<venue>.json  company_evidence.json  prefilter.json  cheap_filter.json  tier0.json  judge.json  grade.json  verify_stats.json  final.json
  leads.json     gate_results.jsonl  metrics.json
  expand/        the snowball round, same layout (plus exclude_ids.txt, exclude_authors.txt)
  delivered.json the final list (both rounds, one per person; site shares and needs_widening in stages/final.json)
  cache/         collector caches for this round only
```
