---
name: leads-review
description: Grade finished leads against the team's hand-labeled baseline, calibrate the reviewer, and compute the round metrics (tokens per lead, seconds per lead, quality, gate pass rate, stage survival, distinct people, leads per company). Use whenever a set of delivered leads needs a quality grade, when checking how well the reviewer agrees with the team's labels, or when a round's results need summarizing and comparing with earlier rounds.
---

# Review and measure

The team's hand labels inform quality, subject to the current requirements in `../microcap-leads/references/requirements.md`. Older labels predate V6 and do not override the split/dilution-only veto. For each new lead the reviewer sees similar labeled posts and judges by analogy, then applies V6 explicitly. The hard gates are separate (code, in `leads-verify`); the reviewer grades quality.

## Grade a set of leads
1. `python scripts/grade.py prep --leads leads.json --baseline ../../data/baseline_labels.jsonl --out review_in.json` builds, for each lead, 3 good and 2 bad nearest labeled posts (TF-IDF similarity).
2. Spawn one reviewer subagent (description starts with the round tag and ends `/review`). Tell it to read `review_in.json` in slices, and for each lead write `{"i", "pred": "good"|"bad", "why": "10 words"}` into `review_out.json` as `{"n": N, "labels": [...]}`. Predict bad for posts that fail V6, lack a current holder, concern another company, or otherwise clearly fail the lead definition. Do not let a similar historical good label override V6. Say the reason.
3. `python scripts/grade.py merge --leads leads.json --verdict review_out.json --out graded.json` prints the predicted quality (share good).

## Calibrate the reviewer
`python scripts/grade.py calibrate --baseline ... --out cal_in.json --key cal_key.json --n 60` builds leave-one-out cases from the labeled posts (the post itself removed from its neighbours). Have a reviewer predict them, then `python scripts/grade.py score --key cal_key.json --verdict cal_out.json` reports agreement and how many of the bad labels the reviewer caught. Report this next to any quality number so it is clear how far to trust it. Hand labels always override the reviewer.

## Measure the round
1. `python scripts/ledger.py --project-dir <claude projects dir> --session <session id> --prefix <round tag>/ --out agents.csv [--main-since ISO]` counts new tokens (uncached input, cache writes and output) and seconds for each agent of the round from the session transcripts. The per-agent figure printed in task notifications is the final context size, which is not consumption, so use the ledger.
2. `python scripts/metrics.py --round-dir <round> [--wall-seconds S]` writes `metrics.json`: tokens and seconds per lead, quality, hard-gate check over delivered leads, distinct people, leads per company, venues, verification routes, and the stage-survival table with drop reasons.

## Comparing rounds
Compare tokens per lead and quality against the previous round. Treat a change smaller than 5 percent on both, over two consecutive rounds, as a plateau.
