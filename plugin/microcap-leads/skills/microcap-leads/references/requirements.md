# Requirements and rubric

This file is the source of truth for what a lead is. The plugin must work from a clean Claude Code install with nothing else present: no memory, no other plugins, no user instructions. So every rule the skills follow lives here or in the skill files, never outside the plugin.

## What the client wants
Real people who own a U.S. microcap and recently complained, concretely, about how it is run. The client wants to be the first activist at the company, so companies that already have one are excluded. The list must draw on several sites.

## 1. Hard gates (code; must pass for 100 percent of delivered leads)
1. **Market cap** at or under $300M, from the deterministic yfinance tool, with source and date.
2. **Window**: posted within the last 90 days, date taken from the live copy of the post.
3. **Quote** appears verbatim in the live copy of the post.
4. **Company**: the post is about the assigned company (cashtag, ticker, name, or a typo-tolerant name match), or the post is in that company's own subreddit, one that passed the plugin's subreddit check (its recent posts name the ticker or company). Branch G2, 2026-10-23, pending team confirmation.
5. **No existing activist**: the company has no Schedule 13D or 13D/A in the last 24 months whose Item 4 (Purpose of Transaction) states activist plans (board seats or nominations, proxy contest, demands or letters to the board, pushing a sale, merger or strategic alternatives, management or governance changes, calling a special meeting), and no contested-proxy filing (PREC14A, DEFC14A) in that window. Boilerplate "acquired for investment purposes" with only a generic reservation of rights is passive and does not exclude.

6. **U.S. company**: headquartered in the United States, per the business address in the company's SEC EDGAR record (when the record has no address: incorporated in a U.S. state and not a foreign private issuer). Foreign issuers listed on U.S. exchanges (for example Cayman- or BVI-incorporated companies run from China) are excluded. Confirmed by the team 2026-10-21.

## Collection conduct
- Public data only, honest User-Agent, no logins, no fake accounts, never work around blocks, captchas or Cloudflare challenges.
- No identity resolution: never link a handle to a real name, email, phone, address or accounts on other platforms. Contact happens on the platform where the person posted, or through details the person published themselves.
- Automated collection follows each site's robots.txt. Sites that disallow automated access entirely (for example forum.microcapclub.com) are listed in the run report as manual or permission sources and never fetched.
- **Recorded exception (team decision, 2026-10-22):** the StockTwits public API's symbol-stream paging and single-message lookups are used although its robots.txt disallows URLs with a query string for general bots. Use stays within the API's rate limits with an honest User-Agent; a licensed StockTwits data feed would remove the exception.

## 2. Vetoes (the judge decides, the reviewer re-checks; any one means not a lead)
- **V1 Not an owner.** The post lacks explicit or credible first-person implied evidence that the author currently holds the stock. Third-person shareholder talk or weak evidence alone is insufficient for delivery.
- **V2 Sold out.** The author says they sold all or most of their position and gives no sign of a current stake. A partial sale or trimming is not a veto (rank it lower).
- **V3 Another company.** The complaint is about, or depends on, another company. Test: delete the other company from the post; if the complaint stops making sense, veto. A passing mention is fine.
- **V4 Not sincere.** A joke, meme, sarcasm with no claim behind it, an absurd or conspiratorial claim, or promotion and spam. Hyperbole alone is not a veto: an angry, exaggerated post from a real holder still counts. Veto only when the post is clearly not a serious comment.
- **V5 Not about the people running the company.** Only price, trading or news.
- **V6 Split/dilution-only complaint.** A reverse split alone, dilution or an offering alone, or a combination of reverse split and dilution is insufficient. The author must give a separate, concrete grievance about management or board conduct, such as self-dealing, misleading statements, a broken promise, insider enrichment, excessive pay, governance abuse or a specific failure to execute. Merely calling a financing decision bad, without another independent grievance, does not qualify.

## 3. Graded fields
**Owner**: yes or no; if yes, the evidence, in order of preference:
- `explicit`: states a holding ("my shares", "I own 40k", "I'm long", "added more", "I voted my shares").
- `implied`: a first-person stake without saying so ("we shareholders", "diluted us", "our money"). First-person voting language can help only when the context makes the author's own shareholding clear; a generic call to vote is not ownership evidence.
- `weak`: speaks about shareholders in the third person or argues as if invested. This is diagnostic only; do not deliver a weak-ownership lead.

**Complaint strength** 1 to 3:
- `1` a vague grievance ("management is useless").
- `2` names a specific independent act: pay or perks, a related-party deal, a broken promise, a misleading statement, refusing to communicate, a bad acquisition or a specific failure to execute. A reverse split, dilution or offering does not supply this act on its own.
- `3` a specific act plus evidence or an ask: numbers, dates, a filing, or a call to vote, replace the board, contact management or organize holders.

**Sincerity**: `2` measured, `1` heated or hyperbolic but serious (`0` is veto V4).

## 4. Quality and ranking
- **Quality of a list = the share of its leads the team would call "fine to have on the client's list"** under the current qualification rule. Target: 100 percent. Measure it with new hand labels that apply V6; older labels may reflect the previous split/dilution policy. See the workspace's `calibration/SCORING.md` for the historical scoring process.
- **Contact priority is a second, separate judgment.** A qualified holder with a real complaint can still be a weak outreach prospect. Review the person's company-specific reasoning, operational or financial detail, concrete ask, and marginal information beyond other posts at the same company. Do not infer that an explicit stake or a vote against a split makes the person a high-priority contact. Record high / review / low with a literal excerpt and a reason. The experimental `leads-prioritize` stage keeps this judgment separate from the qualified lead count.
- **Company research is a third, separate judgment.** An interesting valuation or business observation may merit issuer research even when the post is a weak contact; a strong contact may concern an issuer the team would not pursue. Treat claims in posts as leads for independent verification, not verified company facts. The research queue is not a delivery gate.
- Chris's 2026-11-02 filter comments are a small, mixed feedback sample. “Worthless” can mean a weak person, weak post, or weak company, and descriptive comments are not binary approvals. Do not train a model or set an exclusion threshold from those notes alone. Keep their exact wording and source row for adjudication.
- What the team's labels reward most: a concrete reason why management or the board is doing a bad job, from someone who is (or reads as) a holder. Explicit ownership is a plus, not a requirement; evidence that the author is an outsider or has sold out removes the post. Complaints about price alone, insults without a reason, bullish posts with a gripe, and unclear posts are not on the list.
- Tiers rank leads within a list (explicit owner and strong case first); they are not the quality measure.

## 5. The delivered list
- One lead per person.
- **Never from one site only.** A list must contain leads from at least 2 sites. When one site dominates, the run widens other venues and the snowball before delivering, aiming for no site above 60 percent; it never deletes leads that passed the gates to meet a share. If only one site produced leads, say so and widen before delivering.
- Several leads at one company are welcome: one unhappy holder suggests others, so a company with a lead deserves a deeper search on every venue.
- Ranking: tier, then owner evidence, then complaint strength, then recency.
- Each lead carries: post text, quote, ticker, company, market cap with source and date, link to the post, site, author, post date, owner evidence, complaint strength, tier, and how it was verified.

## 6. Metrics
Tokens per lead, seconds per lead, quality (A+B share) and A share, gate pass rate (must be 100 percent), stage survival with drop reasons, distinct people, sites and their shares, companies with two or more leads.
For the experimental priority stage, also report qualified leads, high-priority contacts, review and low-priority counts, company research flags, and repeated company theses separately. Never present a qualified count as a high-priority contact count.

## Parked for later
- **Author history.** Use a lead's earlier posts on the same ticker: an earlier "bought more" upgrades owner evidence to explicit; an earlier "sold everything" with no later re-entry is a V2 veto, subject to a time limit. Run it on delivered leads only, to keep it cheap.
