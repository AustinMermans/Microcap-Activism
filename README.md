# Microcap-Activism

## Install the lead-finding plugin

The maintained plugin package is [`plugin/microcap-leads`](plugin/microcap-leads/README.md), version 0.14.6. For Claude Code 2.1.275 or later, run `/plugin install microcap-leads --marketplace AustinMermans/Microcap-Activism`. For Codex, run `codex plugin marketplace add AustinMermans/Microcap-Activism`, then install `microcap-leads` from the `microcap-activism` marketplace. See the plugin README for prerequisites, run outputs, and validation limits.

The earlier requirements draft below is historical context. The plugin's current qualification rule requires a separate concrete management or board grievance; reverse split and dilution alone do not qualify. The latest release has synthetic checks but no matched live performance validation yet.

Capstone project: find angry shareholders of U.S. microcap companies so an activist investor can reach out to them.

> **Status:** v0 requirements draft. Expect this to change often. Open questions are at the bottom.

## The one-line goal

The client runs shareholder-activism campaigns and wants **a button that returns a list of about 100 real people online who are shareholders of microcap companies and are recently expressing dissatisfaction with management over concrete, activism-worthy problems**, concentrated in as few companies as possible, with the post, the site it is on, and a link to the author's public profile, so he can contact them and persuade them to vote with him.

The deliverable is a **list of people and evidence**, not a list of companies.

## What counts as a good lead

A good lead is a shareholder speaking as an owner about specific management behavior, for example:

- "I own this stock and the CEO flies a private jet constantly while the stock collapses."
- "Pay is far too high for results."
- "The share count keeps ballooning; they dilute us every quarter."
- Related-party deals, family on the payroll, pointless acquisitions, a board that ignores holders, poison pills.

A bad lead is generic: "this company sucks because the stock is down", price chatter, pumpers, or bashers who do not own shares.

Each lead should carry:

| Field | Notes |
|---|---|
| Person | Public handle or display name on the platform, link to the public profile |
| Platform | Which site, and the direct URL of the post |
| Company | Ticker, U.S. listing, market cap with source and date |
| Grievance tags | Pay, perks, dilution, related-party, nepotism, bad acquisitions, entrenchment, etc. |
| Evidence | Short verbatim quote(s), post date, link |
| Shareholder signal | Does the author say they own shares? How strongly? (Cannot be verified, so score it) |
| Reach and credibility | Account age, post history, followers, whether the account only talks about this one company |
| Verification status | Quote re-fetched and confirmed, market cap confirmed |

## Background

An activist buys a stake and, if management is poor, builds shareholder support to change the board or force strategic change, often by negotiated settlement before any proxy fight. Target discovery in microcaps is hard: complaints are scattered across many sites that change constantly and are sometimes walled off from search.

## Requirements

**Must have**
1. **Find** shareholder commentary across multiple platforms, not one.
2. **Filter by market cap: under $300M** (config value). U.S. listed only for v0.
3. **Each lead must meet three tests:** (a) the author is a likely shareholder, (b) the post is recent (config window, default 90 days), (c) it criticizes management or the board over concrete conduct, not just the stock price.
4. **No hallucination.** Every lead links to a retrievable post, quotes are verbatim and re-checked against the source, market caps cite a source and date. Anything ungrounded is dropped or flagged.
5. **Return a ranked list of ~100 people**, grouped by company, favoring companies with many distinct leads (concentration matters more than breadth).
6. **A non-technical user can run it.** See "How he runs it."
7. **Trend research**: a short write-up of current small-cap activism (in `docs/`).

**Should have**
- Weekly scheduled run; show new leads versus repeats.
- Quality weighting: one persistent account posting 30 times is one person, not a movement.
- Per-company view: how many distinct angry holders exist (the client wants situations where a large majority would support change).

**Out of scope for v0**
- Sending messages, scraping private profiles, or finding non-public contact information. (Open question below.)
- Trading or position sizing.
- Non-U.S. listings.
- Legal conclusions. Posts are claims, not facts.

## Context: baseline we have to beat

The mentor has been running an untuned Grok agent weekly. It returns a list of **companies** with post links, and it already surfaced a name the client holds. Its weaknesses, from the exported thread:

| Weakness | Our answer |
|---|---|
| Output is companies, not people to contact | Person-level lead cards |
| Said it started a sweep before it had | Logged, deterministic pipeline |
| Some claims left "unconfirmed" inline | Dedicated verification stage |
| An implausible market cap left unresolved | Cap lookup with source, date, sanity check |
| One persistent account drove a whole name | Distinct-author weighting |
| Mixed U.S. and foreign names, shifting cap limit | Hard filters in config |
| Single platform (X) | Multi-platform collectors |
| No measure of quality | Evaluation harness |

Caveat: the one name credited as a hit was already a disclosed position, and the thread rated its complaints as the mildest on the list. A plain "ask an agent to search X" is already done and works; the project must be clearly and measurably better at *finding the people*.

## Repo layout

```
Microcap-Activism/
├── agent/    AI agent: collect, filter, verify, score, shortlist people
├── quant/    Quantitative model: predict which microcaps are likely activism targets
└── docs/     Research, notes, diagrams
```

`materials/` (gitignored) holds client documents and is never committed.

### `agent/` pipeline

```
quant universe ─► collect posts per company ─► resolve person + company
                                                       │
  ranked lead list ◄─ score & dedupe ◄─ verify quote + cap ◄─ classify grievance + shareholder signal
```

1. **Collect**: for each company in the universe, search platforms for shareholder commentary. Which platforms are reachable is a research task.
2. **Resolve**: link posts to a ticker and an author; drop non-U.S. and over-cap names.
3. **Classify**: LLM tags concrete grievances and whether the author speaks as an owner.
4. **Verify**: re-fetch each source, confirm the quote exists verbatim, confirm market cap and listing.
5. **Score and dedupe**: rank people by specificity, ownership signal, credibility, and recency; one lead per person.
6. **Emit**: ~100 lead cards grouped by company, with a per-company count of distinct, recent, owner-voice leads.

### `quant/` universe model

Scores microcaps by likelihood of becoming an activism target using filing and market data (underperformance, dilution rate, insider ownership, pay versus performance, impairments, governance defenses, related-party disclosures). Labels come from historical SC 13D filings plus a small set of known past campaigns. It produces the ranked universe the agent searches, so the agent looks where activism is likely instead of searching blind. Needs a time-based train/test split and honest precision-at-N reporting.

## Running the agent

The pipeline lives in `src_capstone/` (see `src_capstone/graph.py` for the stage order). From the repo root:

```powershell
.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env               # optional: SEC_USER_AGENT, Reddit app creds
streamlit run streamlit_app.py
```

Enter your Anthropic and xAI keys in the sidebar. They are held in memory for the session only, and never written to the environment, disk or logs. Run the tests with `pytest` and lint with `ruff check .`.

## How he runs it

Concern: too complicated and the client cannot use it; too simple and it is weak for a capstone.

Proposed resolution: **a simple surface on top of real depth.** The client sees one action that returns the list.

| Layer | Who sees it | What it is |
|---|---|---|
| Surface | Client | One action, list of people with evidence |
| Depth | Graders, resume | Quant universe, verification stage, evaluation, logs |

Candidate surfaces (we do not yet know which AI tools the client uses):
1. **Paste-in prompt / skill pack** that works in Claude, Codex, or Grok. Lowest risk and portable.
2. **Claude Code plugin** (skills, tools, hooks), where a hook rejects any lead lacking a verified link.
3. **Hosted button / scheduled email** if time allows.

## Open questions

1. **Outreach rules and legality.** The client will contact shareholders to persuade them to vote with him. Soliciting votes and coordinating holders can trigger proxy-solicitation and group-ownership disclosure rules, and platform terms limit scraping and unsolicited messages. The client's counsel should say what the tool may collect and how leads may be contacted. Until then v0 outputs only public handles and post links.
2. **Platform access.** Cost and terms for X, Reddit, StockTwits, forums, investor message boards. Which are reachable at all?
3. **Contact depth.** Public handle and post link only, or should leads also be matched to other public profiles? Recommendation: handle and link only.
4. **Shareholder verification.** Ownership claims are unverifiable; how strict should the "likely owner" bar be?
5. **Surface.** Which AI tools does the client already use?
6. **Ground truth.** Which past campaigns and which past leads count as hits, for evaluation?
7. **Budget** for APIs and model calls.

## Next steps

- [ ] Decide surface and confirm the contact-depth and legal boundaries with the client
- [ ] Trend research write-up in `docs/`
- [ ] Spike: which platforms are reachable, at what cost, under what terms
- [ ] Spike: pull SC 13D data from EDGAR and define the target label for `quant/`
- [ ] Reproduce the baseline agent as our benchmark
- [ ] Prototype one lead card end to end for one real company
