---
name: leads-collect
description: Collect shareholder posts about U.S. microcaps from public venues (StockTwits, Reddit through public archives, InvestorsHub, Stockhouse, TradingView, Bluesky) into one record format, and screen them for free before any model reads them. Use whenever a task needs posts gathered for a set of companies, a venue pulled or checked, or a candidate list shortlisted for judging.
---

# Collect and prefilter

O2: the company order inside each site's plan puts companies with fresh SEC events first (`microcap-leads/scripts/events.py`, the EVENTS step); the collectors themselves are unchanged and never read filings.

In a state-graph run (V1) the collectors are `leads-collect-agent` subagents that drive thin per-venue tool scripts (`../leads-collect-agent/scripts/<venue>.py`) built on these modules; `search.py seed/expand` is the batch path.

Bulk gathering is code, not a model. Run the scripts; do not browse venues by hand or paste posts into the conversation. Normally the orchestrator calls `microcap-leads/scripts/search.py`, which runs every venue at once (one thread each) and then the free screen; the scripts here are its building blocks.

## Venues
The default venues are public and require no login; use an honest User-Agent. A block (HTTP 403, a Cloudflare challenge, a captcha) is counted as `blocked` and skipped, never bypassed. Optional X search uses the official paid API and a bearer token.

| Venue (record `venue`) | Route | Seed search | Snowball |
|---|---|---|---|
| `stocktwits` | public API per ticker, newest first, paged back | 3 pages | paged back to the window start, inside a request budget (about 800 requests an hour, then HTTP 429 and a wait) |
| `reddit_archive` (collector `reddit_archive`) | Arctic Shift: whole market subreddits by date, matched to the universe locally by cashtag and full name; O0: the subreddits and their pages come from the source register (`microcap-leads-sources.json`, Thompson sampling with about 20 percent exploration; plan `pages_by_sub`), and each subreddit gets a share of the venue's time in proportion to its pages | yes | yes, deeper: resumes below where the seed search stopped |
| `reddit_archive` (collector `company_subs`) | company subreddits (r/TICKER, r/TICKERstock, r/Name) through Arctic Shift | - | yes |
| `ihub` | InvestorsHub board per ticker (board name must match the company), 50 posts a page, older pages by `nextStart` | 3 pages | back to the window start |
| `stockhouse` | Stockhouse bullboard per U.S. ticker; only the first page (about 10 newest posts) is public, older pages need a login and are not fetched | yes | yes |
| `tradingview` | TradingView minds feed per symbol, cursor to older | 3 pages | back to the window start |
| `bluesky` | public AppView cashtag search, newest 100 in the window (cursor paging needs a login; not worked around) | - | yes (mostly noise, so snowball only) |
| `substack` (I2, collector `substack`) | `substack.com/api/v1/top/search` for `$TICKER` and the company name (cashtag or name required in the text, dates filtered locally); posts via `<pub>.substack.com/api/v1/posts/<slug>`, comment trees via `/api/v1/post/<id>/comments`; comment permalinks recorded, never fetched (robots) | - | background snowball (`snowball_venues.py`) |
| `changeorg` (I2) | petition pages `/p/<slug>` only (inline JSON: petition and supporter comments); discovery: `/topic/wallstreet-en-us` and the orchestrator's web search | - | background snowball |
| `wallstreet_online` (I2) | wallstreet-online.de company thread (stock page `/aktien/<name>-aktie` must show the ticker), newest page + 500-post pages back to the window start; German complaint keywords as the cheap filter | - | background snowball |
| `bluesky` (I2, collector `bluesky_filtered`) | the same search for `$TICKER` and the name, kept only with `$TICKER` in the text; authors with 4+ hits across tickers dropped | - | background snowball |
| `x` (opt-in, experimental) | official X API search over screened issuer cashtags and exact multiword names; only after a local bearer token and an explicit search spend cap are supplied | optional recent 7-day search | optional full archive with eligible access |

Probed and not usable: Yahoo Finance conversations (403), Investing.com (Cloudflare challenge), Seeking Alpha comments (403). PullPush (cross-subreddit Reddit search) was removed in C1: slow and rate limited; Arctic Shift full-text search needs a subreddit and answered 500/422 when probed.

## Time budgets and back-off (C1, `scripts/budget.py`)
- Every collector runs against a deadline: `search.py seed` gives each venue 6 minutes and the whole seed search 12 minutes; `search.py expand` gives 8 minutes. At the deadline the venue stops, what it wrote is kept, and its stats say `stopped_at_deadline`.
- HTTP 429: wait at most 20 s, at most 3 tries per request, then give up on that request; counted as `rate_limited` and `rate_limit_gave_up`.
- Six requests in a row that fail after their retries (5xx, network) stop the venue early (`venue_down`), so a down API does not eat the budget.

Scripts:
- `scripts/collect.py --venue stocktwits|reddit_archive|company_subs --universe u.json --out candidates.jsonl --cache DIR [--pages N]` appends records and prints a stats line.
- `scripts/x_search.py --plan LOOP/plan.json --universe RUN/universe.json --out LOOP/cand_x.jsonl --stats-out LOOP/collect_stats/x.json --max-usd SEARCH_CAP --execute` is optional. Dry-run by omitting `--execute`. Set `X_BEARER_TOKEN` locally; never put it in a command argument, file, or chat. Choose a search cap that leaves a separate approved allowance for post-ID lookups at the verification gate. The script does not qualify or deliver people. No live X yield has been measured yet.
- `scripts/snowvenues.py` (I2): Substack, change.org, wallstreet-online.de and filtered Bluesky collectors plus `live_copy(rec)` for the first three; every request checks the host's robots.txt first (`scripts/robots.py`, RFC 9309; a disallowed URL is never requested and is counted `robots_disallowed`).
- `scripts/robots.py` (I3, as O6/E3): `collect.get_json` (StockTwits, Arctic Shift) and `boards.fetch` (iHub, Stockhouse, TradingView, Bluesky) check robots.txt before every request in every collection process (`robots.enforce(RUN)`: collector tools, autocollect, batch search, the background snowball and sweep); a disallowed URL is never requested (`robots_disallowed`). `TEAM_EXCEPTIONS` covers only the StockTwits API's public symbol streams and single messages. iHub's board search (`/*?searchstr=`) is disallowed, so boards come from `ihub.py --board URL`.
- Arctic Shift pacing (I3, `collect.as_pace`): one machine-wide stream at 1.5 s (`MICROCAP_AS_GAP` raises it), doubled for every process after HTTP 429 or the API's timeout answer, recovered after 20 quiet seconds (`as_feedback`; stats `as_slowdowns`, `as_gap_max`).
- `scripts/boards.py`: `COLLECT[venue](rows, write, cutoff, pages, stats)` for ihub, tradingview, bluesky, stockhouse, and `live_copy(rec)`, which `leads-verify` uses so the collector and the gate extract text the same way and verbatim quotes survive. iHub and Stockhouse are fetched with the `curl` binary (Python's TLS client is challenged on every request; curl is served normally about half the time on iHub).

Record (one JSON per line): id (`<venue>:<post id>`; Reddit submissions are `reddit:t3_<id>`), venue, url, text, author, date (ISO UTC), followers, ticker_hint, name_hint, fetched_at, and `collector` (the thread that found it).

## Free screen (in search.py, before any model)
1. **activism and U.S. headquarters**: companies marked activist=true in the activism list (leads-activism) and companies in the non-U.S. list (`data/non_us.json` by default; hard gate 6) are not searched.
2. **window**: records older than the lookback are not written.
3. **company evidence**: the post must name its company (cashtag, ticker, name, or a typo-tolerant name), the same matcher as hard gate 4; board posts often do not, and the gate would drop them after a judge had paid to read them.
4. **prefilter** (`scripts/prefilter.py --no-keywords --no-ranker`): length at least 70 characters, followers under 10,000 (news and promotion accounts), novelty (`--exclude-authors`, `--exclude-ids`), at most 2 posts per author. There is no keyword gate: it dropped good leads, and the cheap prejudge model screens instead. Each record carries `kw` (would the old keyword gate have passed it) so its recall can still be measured.
5. **cheap filter** (`scripts/cheapfilter.py`, run by `search.py`, M5): before tier 0, drops obvious non-candidates by rule: `emoji_only`, `links_only` (a link plus under 4 words), `short` (under 12 words of the author's own; links, cashtags, mentions and numbers do not count), `price_chart` (two or more price/chart/trading terms and no word about people, conduct or governance). Any management, conduct or "they/company" word keeps the post. Every drop is logged in `<round>/cheap_filter_dropped.jsonl` with its reason; counts in `<round>/stages/cheap_filter.json`. On the 100 labeled baseline posts it drops none. `--no-cheap-filter` turns it off.
Each stage's counts go to `<round>/stages/` (`collect_<venue>.json`, `company_evidence.json`, `prefilter.json`).
