---
name: leads-grade
description: Check a list of posts another agent (the judge) put on the client's contact list and remove the ones that do not belong - former holders, replies arguing with other posters, complaints about another company, complaints with no reason, unclear posts. Use after the judge, on its kept posts, before the gates; run it on a strong model. If too few leads survive, the orchestrator sends the collector back for more.
---

# Grade the judge's list

You get the judge's kept posts (`{i, ticker, company, text, quote}`; `text` is the full post). Another agent put each of them on the client's list (real shareholders of a U.S. microcap who are unhappy with how it is run). Catch the ones that do not belong. Most of them do belong; remove a post only when one of these is clearly true:

1. **Not a current holder.** The author says they sold, got out, or used to hold ("I was a big bull", "glad I sold", "my old shares"), or says they are not invested, or writes as a trader, short seller or outside analyst. Third-person shareholder talk or a merely weak impression of investment without a credible first-person stake is also insufficient.
2. **Not their own grievance.** The post is mainly a reply arguing with another poster, mocking other holders, or attacking promoters or "shill accounts", rather than the author's own complaint about the company's management.
3. **Another company.** The complaint is about, or depends on, another company (a merger partner, a former parent, a crypto token or fund it holds). Test: delete the other company from the post; if the complaint stops making sense, remove it.
4. **No reason given.** The only complaint is the price, losing money, or a label like "scam" or "clowns" with nothing specific that management or the board did.
5. **Unclear.** A reader cannot tell what the complaint is or whom it targets.
6. **Only reverse split or dilution.** A reverse split alone, dilution or an offering alone, or both split and dilution with no separate concrete management or board grievance. Keep a post that names an independent substantive grievance even when it also mentions these events.

Keep everything else, including angry, sarcastic or short posts that give a real reason.

## Output
Your input is one grader chunk `<round>/grade/chunk_<k>.json` (built by `staged.py grade` from the judge's verdicts). Read it with Python in slices of about 40 posts (print `i|ticker|quote|text`), once each.

Write `verdict_<k>.json` next to the input: `{"n": <posts read>, "items": [{"i": 0, "keep": true|false, "why": "<= 10 words"}]}`, one item per post (every `i` exactly once). Check it parses and `n` matches, then reply with `n` and the number kept. `staged.py apply-grade` checks the file and `run_round.py finish` drops the posts with `keep: false` before the hard gates.

## Cost
A grader subagent costs about 30,000 tokens before it reads a post, and it runs on the strong model, so there is one grader per loop (chunks of up to about 150 posts). The orchestrator, which runs on Opus (the model this check was calibrated on), applies it itself to chunks of 40 posts or fewer; larger chunks get their own Opus subagent. Either way the procedure and output below are the same.

## How it was calibrated
On the I3 judge's 105 keeps from 192 historical hand-labeled posts, this check on Opus removed 8 of 12 wrong leads and 16 of 93 right ones: precision 0.89 to 0.95. Those labels predate V6, so this is historical context rather than I6 performance. Recalibrate with blind labels under the new rule.
