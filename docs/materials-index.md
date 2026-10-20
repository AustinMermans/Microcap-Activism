# Client materials index

Source: zip from the client, Oct 20 2026. Files live in `materials/` (gitignored: client-confidential, and the Mergermarket article is licensed content that may not be redistributed).

| File | What it is | Why it matters to us |
|---|---|---|
| `press/Mergermarket-TransAct-2026-09-02.pdf` | Mergermarket/ION article on the client's TransAct campaign | Only document where he states his own strategy, sourcing, and view of AI |
| `case-studies/Operational-Activism-track-record.pdf` | Outreach deck: before/after price charts for Opinion Research, Capital Senior Living, Envivio, PMFG, LoJack, with SC 13D dates | A small labeled set of past campaigns and the pitch format |
| `case-studies/D-BOX-Technologies.pdf` | Written case study of a 3-year small-cap campaign (TSX-V) | Shows what "success" and escalation look like; includes a timeline |
| `campaign-decks/Envivio-2015.pdf` | "Concerned Shareholders" investor presentation (60 slides) | The work product that was likely outsourced |
| `campaign-decks/TSYS-2015.pdf` | Same format, TeleCommunication Systems (53 slides) | Same |
| `campaign-decks/CSS-Industries-2019.pdf` | Same format (43 slides) | Same, plus nominee bios |

## What the client says about himself (Mergermarket, Sep 2026)

- Press piece (Sep 2026) said strategy targets **$200M or less**; the client later said the current strategy is **$300M**. Use $300M.
- Wants "lopsided" situations where **80-90% of shareholders** would vote for change.
- Targets: misaligned pay, weak governance, flawed business model, missed strategic opportunity.
- **Does not use AI to find targets.** Sourcing = **100+ inbound calls a year** from shareholders, many after seeing him speak and looking him up on EDGAR.
- Says AI cut proxy-contest costs ~90% (about $2M to $200K) by drafting initial campaign materials.
- Most campaigns never go public: he builds support for months while under 5% (no 13D), then offers a settlement, often board seats. Then pushes for an investment bank and a sale.
- Examples of exits: Points International, PMFG.

## The recurring structure of the three decks

Every deck is a numbered list of 7-8 "Reasons for change", then a plan. The reasons recur:

1. Stock underperformance vs index and a peer group
2. Deteriorating financials: revenue, margins, ROE/ROIC, cash burn, accumulated deficit
3. Cost bloat: SG&A or opex as % of revenue, versus peers
4. Dilution: share count growth
5. Value-destroying acquisitions: goodwill impairments, EV paid vs. EV now
6. Management credibility: missed guidance, repeated promises
7. Pay vs performance: salary raises while stock falls, bonuses despite missed targets, wrong peer group
8. Governance: staggered board, poison pill, dual-class, supermajority, CEO/chair combined, tenure, director ownership, no insider open-market buying
9. Related-party ties and interlocking directors
10. Valuation discount to peers (EV/revenue)
11. Management unresponsive to the activist's letters

The plan section is also standard: cut costs, repay debt, fix pay, fix governance, hire a bank for strategic alternatives or a sale, nominate operators to the board.

## Reasoning notes

- The deck rubric is a ready-made taxonomy for the agent's grievance tags and for the `quant/` feature list. Most of items 1-10 are computable from EDGAR/XBRL plus price data without any social media.
- Social posts mostly surface items 6-9 (pay, related parties, dilution, entrenchment). Items 1-5 and 10 are numbers, so a model can score them directly.
- The Operational Activism deck gives labeled campaigns with SC 13D dates (Opinion Research 2006, Capital Senior Living 2005-2011, Envivio 2015, PMFG 2014, LoJack 2015). TSYS (2014 13D), CSS (2019), D-BOX (2023-24), Points, TransAct (2026) are additional positives. Roughly 10 named positives total, which is too few to train on alone but fine as validation for a model trained on all 13D filings.
- Disclaimers in the decks (family office, "not a group", "not a solicitation") show the legal sensitivity of group formation under 13D rules. Anything that contacts shareholders or coordinates them needs legal review. Read-only research does not.
- Names in the decks are partly redacted; treat anonymized details as client-sensitive.
