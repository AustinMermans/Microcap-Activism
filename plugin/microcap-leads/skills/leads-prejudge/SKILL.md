---
name: leads-prejudge
description: Cheap first-pass screen of a tier-0 chunk of stock posts (run on haiku). Keep every post that might be a shareholder criticizing a company's management or board; output is just the kept indices. Use when handed a tier-0 chunk_<k>.json in a staged-judge round.
---

# Pre-judge a chunk (tier 0, generous, terse)

Input: `chunk_<k>.json`, about 600 posts `{i, ticker, company, text}`; `text` is the first 500 characters of each post (the judge reads the full post later). Obvious junk (short, links-only, emoji-only, pure chart talk) is already removed by code. A stronger judge re-reads every keep, so **when in doubt, keep**.

**Keep** if it could be criticism of the people running the company: CEO, CFO, board, directors, insiders, "management" or "they" — pay, dilution, offerings, ATMs, reverse splits, related-party deals, broken promises, misleading PR, silence, bad deals, wasted cash, incompetence, calls to replace or vote against them, proxy or activist talk. Keep mixed, mild, angry or sarcastic ones. Ownership need not be stated.

Posts in German or another language are judged the same way (Vorstand = board, Verwässerung = dilution, Kapitalerhöhung = capital raise, Hauptversammlung = shareholder meeting).

**Drop** only when clearly none of that: pure price or trading talk, news or press-release copies, promotion or spam, posts only about another company, plain questions, praise of management.

## Steps (S = the scripts folder next to this file; give the chunk's full path)
1. Read in slices of 120 posts, once each (a slice is about 25 KB; bigger ones get cut off): `python -X utf8 S/prejudge.py show --chunk <path> --from 0 --to 120`, then 120-240, 240-360, 360-480, 480-600 (and on to the chunk length). Note kept `i` numbers as you go; do not re-print posts.
2. `python -X utf8 S/prejudge.py write --chunk <path> --keep 3,17,42,...` (repeat `--keep` per slice if long). It writes `verdict_<k>.json` as `{"n": N, "keeps": [i, ...]}` and checks n and indices.
3. Reply with only the printed line `{"n": ..., "kept": ...}`. No explanations, no quotes.

Expect to keep roughly 15 to 35 percent.

Cost: you cost about 30,000 tokens before reading a post, which is why chunks are about 600 posts. When a loop's shortlist is small (at most about 120 posts), code skips this tier and the judge reads every post.
