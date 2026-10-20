# Microcap-Activism

UCSD Capstone (Team Pi) for IDWR Office, Santa Monica. Project 15: *Activist Opportunities in Domestic Small-cap Equities.*

> **Status:** v0 requirements draft. Expect this to change often. Open questions are at the bottom.

## The one-line goal

The client (Chuck) wants **a button he can press to get a short list of ~10 microcap companies whose shareholders are publicly angry**, sourced from social media, each with the evidence behind it, so a human can start research.

Everything else in this repo exists to make that button trustworthy.

## Background

An activist buys a stake and runs a proxy contest to replace a board that is destroying shareholder value. The signal that a company is a target is scattered across X, Reddit, StockTwits, forums, and other sites that change constantly and are often walled off from search. There is no central place where angry shareholders gather.

How Chris (mentor), relaying what Chuck's activist wants, framed "not taking care of shareholders" (thread, Oct 13):
- mismanaging company assets
- excessive pay
- nepotism (family on payroll)
- corporate jets and perks
- pointless acquisitions
- dilution, related-party deals, entrenched boards, poison pills

## Requirements (from the assignment and the mentor thread)

**Must have**
1. **Find** shareholder commentary across multiple social platforms, not just one.
2. **Filter by market cap.** The assignment says under **$300M**; Chris's Grok thread says under **$500M** (unclear whether that came from Chuck). *Open question, see below.* Make the cap a config value.
3. **Assess sentiment and grievance type** (pay, nepotism, dilution, related-party, entrenchment, etc.).
4. **Eliminate hallucination.** Every company on the list must link to real, retrievable source posts. Every market cap must come from a cited data source with a date. A claim we cannot ground gets dropped or labeled unverified.
5. **Return a short list (~10)** for human follow-up, with ticker, market cap and date, grievance summary, and links to the posts.
6. **Chuck can run it himself**, without writing code. See "How he runs it."
7. **Learn current small-cap activism trends** first (research write-up, goes in `docs/`).

**Should have**
- Weekly scheduled run (Chris's Grok agent already does Mondays 7:17 AM PT).
- Dedupe against prior weeks; flag *new* names versus repeat names.
- Source-quality weighting (one persistent account repeating itself is not 10 angry holders; the Oct 19 AITX result was almost all from one account).

**Out of scope for v0**
- Trading, position sizing, buying anything.
- Non-US listings (the Grok run returned LSE/ASX/AIM names; filter them out or park them in a separate section).
- Legal conclusions. Posts are claims, not facts.

## Context: the baseline we have to beat

Chris Girand (mentor) has been running Grok agents, untuned, and it already surfaced a stock Chuck took a **5% position** in. The exported thread (`docs/x-activism-sweep-thread.pdf`) shows what that looks like: a bulleted shortlist of ~8–10 names with post links.

So a plain "ask an agent to search X" is **already done and already works**. Our project has to be clearly better and measurably so. The thread also shows exactly where the baseline is weak:

| Weakness seen in the thread | Our answer |
|---|---|
| Bot said it had started a sweep when it hadn't | Deterministic pipeline with logged steps; no "trust me" |
| "Haven't confirmed that" appears inline for some claims | Verification stage that checks each claim against the source |
| AITX cap "under $1M, looks oddly low" left unresolved | Market-cap stage with source, date, and a sanity check |
| Same persistent account drives a whole name | Distinct-author and engagement weighting |
| Mixed US and foreign names, cap limit drifting | Hard filters in config |
| Single platform (X) | Multi-platform collectors |
| No way to say if the list is any good | Evaluation harness against known past campaigns |

Chris has asked us to **show Chuck progress on what he actually requested** (the button), not only our extras. Proposed Zoom with Chuck: **Fri Oct 23**. Team presentation: **Wed Oct 21**.

## Repo layout

```
Microcap-Activism/
├── agent/    AI agent: collect, filter, score, verify, shortlist  (the button)
├── quant/    Quantitative model: predict which microcaps are likely activism targets
└── docs/     Research write-up, thread export, meeting notes, diagrams
```

### `agent/` — the product Chuck uses

Pipeline of LLM and tool steps:

```
universe/seed ─► collect posts ─► market-cap filter ─► sentiment + grievance tag
                                                              │
        human shortlist ◄─ rank ◄─ verify claims & sources ◄──┘
```

Stages, each independently testable:
1. **Collect:** pull shareholder commentary from several platforms (X, Reddit, StockTwits, others as access allows). Which ones are actually reachable is a research task.
2. **Resolve:** map posts to tickers (cashtags, company names); drop non-US.
3. **Cap filter:** look up market cap from a cited source, apply the configured ceiling.
4. **Assess:** LLM classifies sentiment, grievance type, and whether the author appears to be a shareholder.
5. **Verify:** second pass that re-fetches each source, confirms the quote exists, and checks factual claims where possible. Unverifiable claims are dropped or flagged.
6. **Rank and emit:** top ~10 with evidence.

### `quant/` — the activism-prediction model

Train a model on historical data to score microcaps by likelihood of becoming an activism target (e.g. 13D filings, proxy contests, board changes) using fundamentals and governance features: low price-to-book or cash-heavy balance sheet, dilution rate, insider ownership, related-party disclosures, poor total return, staggered board, poison pill, and similar.

How it connects to the agent: **the model produces a ranked universe, and the agent goes down that list and searches social media for each name** (instead of searching social media blind). Social sentiment can also be fed back as a feature. This is the team's differentiator over the Grok baseline: the agent starts from where activism is *likely* and looks for confirming anger, rather than only trusting whatever the search surfaces.

Needs: data source decision (SEC EDGAR is free; 13D/13D-A filings give labeled activism events), a time-based train/test split to avoid look-ahead leakage, and honest reporting of precision at top-N.

## How he runs it (the simple-vs-impressive problem)

Concern: too complicated and Chuck can't use it; too simple and it is weak for the capstone and resume.

Proposed resolution: **a simple surface on top of real depth.** Chuck only sees the surface.

| Layer | Who sees it | What it is |
|---|---|---|
| **Surface** | Chuck | One action that returns the list. No setup beyond pasting or installing once. |
| **Depth** | Graders, resume | Verified pipeline, quant prior, evaluation harness, logs |

Candidate surfaces, in rough order of effort. We can ship more than one:

1. **Paste-in prompt / skill pack** (works in Claude, Codex, Grok): a single file Chuck pastes and says "run it." Lowest risk, matches how Chris is already working. Portable across model vendors.
2. **Claude Code plugin** (skills + tools + hooks): packages the pipeline, bundles the tool definitions (market-cap lookup, source fetch, verifier), and a hook that blocks any list entry lacking a verified link. Good resume artifact; requires Chuck to use Claude Code.
3. **Hosted button** (small web page or scheduled job that emails the list). Best for a non-technical user; most work and hosting/key management.

Leading idea: build the pipeline as a plugin (2), also export it as a paste-in prompt (1) so Chuck is never blocked, and decide on (3) only if time allows. This needs a decision, see below.

## Resume angle

What this project can honestly claim:
- Multi-stage LLM agent with tool use and a dedicated hallucination-verification stage
- Predictive model on SEC filing data with leakage-safe backtest
- Evaluation: precision@10 against historical activist targets, and a head-to-head against the Grok baseline
- Delivered as a plugin a non-technical stakeholder actually used

The numbers from the head-to-head and backtest are what make these bullets credible, so we should plan to measure them from the start.

## Open questions

1. **Market cap ceiling: $300M or $500M?** Assignment vs. thread. Ask Chuck, default to a config value.
2. **Which platforms can we actually access?** X API cost and limits, Reddit API terms, StockTwits, walled-off sites. Scraping and terms-of-service risk needs a decision.
3. **What does Chuck have available?** Which AI tools, and can he install a plugin? This picks the surface.
4. **Ground truth for evaluation.** Which past campaigns count as hits? Does Chuck have a list of past targets?
5. **Do we keep Grok as a data source?** Grok has native X access, which is hard to replicate. Use it as a collector inside our pipeline, or compare against it?
6. **Budget** for APIs and LLM calls.

## Next steps

- [ ] Wed Oct 21: team presentation
- [ ] Decide surface (paste-in vs plugin vs hosted)
- [ ] Send Chuck the two scoping questions (cap ceiling, tools he has)
- [ ] Trend research write-up in `docs/` (recent small-cap activism: campaigns, tactics, data)
- [ ] Spike: which platforms are reachable and at what cost
- [ ] Spike: pull 13D data from EDGAR, define the target label for `quant/`
- [ ] Reproduce the Grok baseline as our benchmark
- [ ] Fri Oct 23: Zoom with Chuck, demo the button

## Team

Team Pi: Ruben, Austin, Aramo, Edgar, Marsden. Mentor: Chris Girand (UCSD, fundamental investing; not the end user). Client: Chuck (IDWR; the person who will press the button).
