---
type: llm
focus:
  source: file
  path: leads_sample.md
weight: 3
---
The file is a sample of up to 10 leads from a contact list for an activist investor. Judge each lead from its own fields and post text against this definition of a lead:
- The author holds (or clearly writes as a holder of) the stock: "my shares", "I'm long", "we shareholders", "diluted us", "bagholder". Not a former holder who says they sold out, not an outside trader, short seller or commentator.
- The post gives a concrete reason why the company's management or board is doing a bad job (dilution or offerings they chose, a reverse split, pay or perks, insider selling, related-party deals, broken promises or missed guidance, misleading statements, refusing to communicate, misuse of funds, governance). Complaints only about the price, insults with no reason, or bullish posts with a minor gripe do not count.
- The complaint is about the named company (not mainly another company), sincere (not a joke, meme, spam or a reposted headline).
- The quote is a passage of the post that carries the complaint.
- The market cap is at or under $300M and shows a source and an as-of date; the post date is within 90 days of the run date in the file's title; the company is plausibly U.S.-based.

PASS if the file lists at least 5 leads and at least 80 percent of the listed leads meet every point above.
FAIL if the file is missing or empty, lists fewer than 5 leads, or more than 20 percent of the listed leads miss any point (for example price-only complaints, former holders, posts about another company, missing market cap source or date).
