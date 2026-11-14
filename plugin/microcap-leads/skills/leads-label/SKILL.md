---
name: leads-label
description: Build the hand-labeling page for new leads (Good and Bad buttons, filters, CSV export) and fold the team's labels back into the baseline. Use whenever new leads need human labels, when the team has exported ratings from the labeling page, or when the baseline of labeled examples needs updating or its digest regenerated.
---

# Label and update the baseline

Hand labels are what the plugin is optimized against, so the loop only improves if labels flow back in.

For labels made after this version, apply V6 in `../microcap-leads/references/requirements.md`: reverse split and/or dilution alone do not qualify. Historical labels may reflect the older policy; retain their dates and do not silently treat them as current-policy examples when evaluating precision.

## Build the page
`python scripts/build_page.py --out <round>/page --leads <round tag>=<round>/graded.json [--leads other=...] --baseline ../../data/baseline_labels.jsonl`
One self-contained HTML file. Existing labels are pre-filled, so only new leads need a decision. Each card shows the post, ticker, company, market cap, the link to the post, flags (two companies, sold), and the reviewer's prediction in the why line. Ratings are kept in the browser; the Export button gives a CSV.

## Ingest labels
`python scripts/ingest_labels.py --csv lead-ratings.csv --leads <round>/page/leads.json --baseline ../../data/baseline_labels.jsonl --round <name> [--reason-file reasons.json]`
Adds or updates labels by lead id. Then regenerate the judge's digest: `python ../leads-judge/scripts/make_digest.py --baseline ../../data/baseline_labels.jsonl --out ../leads-judge/references/baseline_digest.md`.

When a new bad label has no obvious reason, ask the team why before adding a rule: with a dozen bad labels, rules read from a few cases overfit easily.
