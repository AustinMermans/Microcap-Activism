---
name: leads-prioritize
description: Review already-qualified shareholder leads for contact value and separate company research signals. Use after live gates and strict qualification, before claiming a count of high-priority contacts.
---

# Prioritize qualified contacts

The hard gates and current-holder/independent-grievance rules in `../microcap-leads/references/requirements.md` are unchanged. Review only leads that already passed them. A qualified unhappy holder is a candidate; the client's contact priority is a separate judgment. Do not turn this review into an additional hard gate until blind labels establish a threshold.

Read each lead's full post once and compare posts at the same company for repeated arguments. Write `contact_review.json` as a top-level JSON array with one item per input lead:

`{"id":"...","contact_priority":"high|review|low","contact_reason":"...","contact_evidence":"literal excerpt from the post","company_followup":"research|no_signal","company_reason":"...","company_evidence":"literal excerpt or empty","same_company_thesis":"new|repeat|unclear"}`

- **High contact priority:** a credible current holder presents a company-specific, substantive argument or concrete board/management ask. The post demonstrates more than generic anger, a vote against a reverse split, a falling price, or financing complaints. Numbers, filings, product or operating details, transaction mechanics, and a workable proposal can support this, but their truth is not established merely by the post.
- Assess the incremental value of this person: what company-specific fact, causal explanation, original observation, or feasible ask could a conversation add? A large stated holding, first-person vote, long post, financial figures, or angry tone is insufficient by itself. A detailed post can still have low contact value; explain the limiting reason instead of upgrading it by length or apparent sophistication.
- Check same-site posts by this handle at this company for repeated theses. Keep one person/company record and select the best verifiable post as evidence. The number of posts is not the number of contacts.
- **Review:** a plausible engaged holder whose post has some useful specifics, but limited analysis, unclear accuracy, or a follow-up question that could reveal more. Do not inflate these into high contacts to meet a numeric target.
- **Low:** a qualified complaint that is thin, generic, repetitive, or mainly rhetorical. It remains in the qualified lead file; low here describes contact priority, not a failed qualification gate.
- **Company follow-up = research:** the post raises a concrete issuer-level question (for example a specific asset, transaction, operating issue, valuation discrepancy, or governance structure). This is a research queue, not a verified investment conclusion. A company can merit research even when this author's post is a weak contact, and a strong contact can point to an unattractive company.
- Keep issuer viability separate from the author decision. A specific product, cash/enterprise-value mismatch, or unusual financing can justify issuer research even when the post is weak. Conversely, a detailed author may still point to an issuer outside the U.S./cap rules or a situation that is not actionable. Record that distinction in `company_reason`; do not change hard eligibility gates from an impression.
- **Same-company thesis = repeat:** another lead at the same company already states substantially the same reasoning. It is still a different person when its same-site handle is different; this flag reports marginal information, not identity equivalence.

`contact_evidence` must be copied from the post. `company_evidence` must be copied when `company_followup` is `research`. Give short concrete reasons and mark uncertainty. Do not infer a handle's real identity, search personal biographies, join accounts across sites, or create off-platform contact details. The public handle and original-post link are the contact route.

Run `python scripts/prioritize.py --leads leads.json --review contact_review.json --out leads_contact_priority.json --report contact_priority_report.json`. It validates every ID and literal excerpt, then writes a shadow ranked view and a count by priority. Report the qualified count and high-contact count separately. The threshold and reviewer agreement must be tested on blind team labels before this stage changes the default delivery or stop logic.

Chris's notes on `Grok filter #1` informed these prompts, but they are not a binary training set: many say only “worthless” without distinguishing whether the person, post, or issuer failed. Do not use older team labels under prior definitions to calibrate or claim precision. Before priority changes search or delivery, obtain blind current-definition labels on qualification, contact value, and issuer research separately, including a sample of posts the ranker dropped.
