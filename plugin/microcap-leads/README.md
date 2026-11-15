# microcap-leads plugin

Version 0.14.8 packages the state-graph workflow for Claude Code and Codex. It targets 100 **independently model-QA-accepted new people**, subject to a 25-minute default run budget. A shorter result is reported as a shortfall. Human Good/Bad and Contact Yes/No are separate labels and must not be inferred from model QA.

## Install

Claude Code (2.1.275 or later):

```text
/plugin install microcap-leads --marketplace AustinMermans/Microcap-Activism
```

Or add this repository as a marketplace, then install `microcap-leads@microcap-activism`. The plugin is also loadable from a checkout for one session with `claude --plugin-dir ./plugin/microcap-leads`.

Codex: add this repository as a plugin marketplace, then install `microcap-leads` from the `microcap-activism` source:

```text
codex plugin marketplace add AustinMermans/Microcap-Activism
```

The repo catalog is `.agents/plugins/marketplace.json`; the portable package is `plugin/microcap-leads/plugin.json` plus `skills/`. In a local checkout, the same skills can be used directly from `plugin/microcap-leads/skills/`.

## Run

Start in a writable work directory and invoke the `microcap-leads` skill (Claude: `/microcap-leads:microcap-leads`; Codex: select the installed skill). Use Python 3.11+, `curl`, network access, and `python -m pip install -r <plugin>/requirements.txt`. The skill creates `microcap-leads-run/`, `microcap-leads-history.jsonl`, and `microcap-leads-sources.json` in the current directory. Keep these files between runs for novelty and source-yield learning. The run writes `leads.json`, `run_report.json`, `run_metrics.json`, and `run_metrics.md` among its outputs.

The workflow uses delegated reviewers for collection, judging, and independent QA. Use models available in the host; log their actual names, effort, tokens, and seconds. The original calibration used Claude Haiku and Opus, so another model mix needs its own quality validation. If independent QA cannot be run, do not deliver leads or count the run as complete.

Each prefilter writes a lossless `person_packets.jsonl` shadow index of same-site handle/ticker groups; the index removes no posts. An optional `snowball.py run --company-first-pass-requests 40` scout cap gives more issuers an early turn and defers sibling communities to the rest pass. It is off by default because the frozen replay showed that it would delay a productive sibling community.

Stockhouse collection cools that venue for the loop after two blocked probes with no served page. The collector continues the other sites and records `venue_blocked`; a later loop already omits a venue with a high block rate. This prevents a challenged page from consuming the collection window through repeated requests.

An experimental `autocollect.py --reddit-scout` mode for a history-free first run spends about 90 seconds sampling the existing market-subreddit plan, then scouts checked company communities for seven issuers selected from distinct authors' current-run StockTwits posts. It resumes the market scan with any remaining time. This changes source order only; it does not qualify a post, hard-delete any candidate, or use prior person labels. The scout selection and request counts are logged in each loop. It is off by default: the first fresh-slice pivot yielded one independently QA-accepted Reddit person, while a second fresh-slice trial collected 94 community posts but yielded no judge keep from them. That is insufficient evidence to replace the normal source order.

This release passed synthetic stage, scheduler, and delivery-history tests. It has **not** had a matched live run proving its 100-person yield, speed, or human contact quality. The last completed run used an earlier build; its human contact labels remain pending.
