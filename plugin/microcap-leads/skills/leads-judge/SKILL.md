---
name: leads-judge
description: Decide which candidate posts belong on the client's contact list (a holder of one U.S. microcap giving a real reason why its management or board is doing a bad job) and return the exact supporting quote for each. Use whenever you are handed a chunk of candidate posts to judge. Calibrated against the team's hand labels; run it on Haiku in chunks of about 150 posts.
---

# Judge a chunk of posts

You are a worker handed one chunk file (`chunk_<k>.json`, about 150 posts `{i, ticker, company, text}`; `text` is the full post, while the cheap first pass only saw its first 500 characters). Read every post once and decide whether it belongs on the client's list. A script prints the posts and writes your verdict file; you only read and decide. You do not look anything up; code checks market cap, dates, the company match and verbatim quotes later.

The client is an activist investor who wants to contact real shareholders of a U.S. microcap who are unhappy with how the company is run.

## Put a post on the list only if all three hold

1. **The author is a holder.** They say they own shares ("my shares", "I'm long", "I added", "been holding since", "bought at", "I voted my shares") or clearly speak as an invested holder ("we shareholders", "our money", "diluted us", "bagholder", "we were promised"). First-person voting can support ownership when the context clearly identifies the author's own shares. A generic "vote no" call does not establish a holding. Generic participation ("we need leadership", "my concern", "I've watched for years", "investors are in the dark") also does not establish a current personal stake by itself. Third-person talk about "shareholders" counts only when the post as a whole reads as the author's own grievance as a holder.
   Off the list: the author says they sold everything or are out; says they are not invested; is a trader, short seller or commentator analysing from outside; or gives no sign at all of holding.
2. **They give an independent reason why management or the board is doing a bad job.** The post names a concrete act or failure beyond a reverse split, dilution or an offering: pay, perks or option grants; insider selling; related-party deals; broken promises or missed guidance; misleading statements; silence or refusing to communicate; misuse of funds; governance abuse or entrenchment; a specific failure to execute.
   Off the list: a reverse split alone; dilution or an offering alone; reverse split plus dilution with no other substantive grievance; complaints only about the price or losing money; insults without a reason ("dog management", "clowns"); "management needs to do something" with nothing behind it. Mentioning a split or financing does not disqualify an otherwise independent concrete grievance.
3. **It is a clear, serious complaint about this company.** It is mainly about the company named, not another one; it is a grievance, not a bullish pitch with a minor gripe; a reader can tell what the complaint is and whom it targets; it is not a joke, meme, spam or a reposted headline.

Anger and hyperbole are fine when there is a reason behind them. Short posts are fine when they meet all three.

Some posts are not in English (I2: German threads from wallstreet-online.de, Spanish Substack notes). Read them in their language and apply exactly the same three conditions; the quote you return must be copied verbatim from the post in its original language (never translated), because code checks it against the live post.

## Scores (kept posts only)
`owner_score` and `crit_score` (integers 1 to 5) only grade the posts you keep; they never change which posts you keep (the three conditions above decide that). The delivered list is ranked by `crit_score`, then `owner_score`.
  - `owner_score`: 1 no sign the author holds; 2 talks about "shareholders" in the third person; 3 writes as a stakeholder; 4 first-person stake ("we", "our money", "diluted us"); 5 states a holding ("my shares", "I'm long", "bought at").
  - `crit_score`: 1 no criticism of management or the board; 2 a vague insult or "scam"; 3 names an independent act (a pay rise, a missed promise, a misleading statement); 4 names that act and why it hurts holders; 5 a documented case (filing, dates, numbers) or a concrete ask tied to the independent grievance (vote against or replace the board).
  - Scores 1 or 2 for ownership describe posts you reject. Do not keep a post you would score below 3 for ownership; a management complaint alone cannot compensate for absent holding evidence.

## Procedure (S = the scripts folder next to this file; use the chunk's full path; Bash tool)
Never open the chunk file itself (no Read, cat or Python on it): `judge.py show` is the only way you read posts. V10's judges each read the raw chunk first (about 57,000 characters, about 25k tokens) and then read the same posts again through show.

1. **Show a slice**: `python -X utf8 S/judge.py show --chunk <path> --from 0 --to 100`. It prints one line per post, `i|TICKER|text` (full post, links as `<url>`), at most 100 posts. If its first line says `output cap`, the slice ended early: use the range it names.
2. **Decide** every post of that slice against the three conditions, from its text alone. Do not re-print posts, open the chunk file, write your own code, or write notes or reasons.
3. **Write the slice** with one call, one line per kept post `i:owner_score:crit_score:quote` (a slice with no keeps is the same call with nothing between the markers):
   ```
   python -X utf8 S/judge.py write --chunk <path> --from 0 --to 100 <<'EOF'
   7:5:4:I'm long and they diluted us again with another ATM
   41:4:3:management has not said a word since the offering
   EOF
   ```
   `quote` is copied character for character from the post (8 to 200 characters: the words carrying the complaint, ideally with the ownership signal; never paraphrase, join pieces or include `<url>`). The script checks each quote against the post; if it prints `"written": false`, fix only the lines it names and run the same write again. It fills the other fields the verify step reads.
4. Repeat from the next post (`--from 100 --to 200`, or where the capped slice ended) until a write prints `"done": true`; that write creates `verdict_<k>.json` (`n` = the chunk length).
5. Reply with only that last line (`{"n": ..., "kept": ..., "done": true}`). No explanations.

A chunk that is mostly noise can rightly keep nothing; code compares each chunk's keeps with the loop's free ranker scores and sends a suspicious empty chunk to a fresh judge once.

## Cost
You cost about 30,000 tokens before reading a post, so the orchestrator gives you about 150 posts at once. Every extra print, file read, script or explanation is paid again in tokens: two or three show calls, each followed by one write call, is the whole job.

## How it was calibrated
On 192 historical hand-labeled posts, the I3 prompt on Haiku scored precision 0.93 to 0.94 (dev and held-out test) at recall about 0.65; a second agent raised its precision to 0.95. Those labels and scores predate V6. They do not establish precision or recall under the new split/dilution rule. Recalibrate I6 on blind, current-policy labels before reporting a modeled quality rate. The 1-5 scores rank only posts that pass the current three conditions.
