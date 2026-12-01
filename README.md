# Microcap shareholder leads

This repository contains the `microcap-leads` plugin. It finds recent public posts from current holders of U.S. microcap companies who make a concrete complaint about management or the board. It checks the source post, company, market cap, recency, and activist exclusions, then requires an independent qualification review. The default target is **100 new people**; the workflow logs a shortfall instead of filling the list with weak or repeated leads.

## Choose a host

| Host | Start here |
| --- | --- |
| Grok Bot | Send the clean ZIP below. Attach it in Grok Bot and paste the one-line instruction in [SETUP.md](SETUP.md). Grok follows the bundled runbook; it does not install a Claude or Codex marketplace plugin. |
| Claude Code | In a session, run `/plugin install microcap-leads --marketplace AustinMermans/Microcap-Activism` (Claude Code 2.1.275+), then invoke `/microcap-leads:microcap-leads`. |
| Codex | Run `codex plugin marketplace add AustinMermans/Microcap-Activism`, install `microcap-leads` from the `microcap-activism` source in the Plugins Directory, then invoke the `microcap-leads` skill. |

Claude and Codex can also load the skills from a checkout of `plugin/microcap-leads`. Their plugin entry point is [`skills/microcap-leads/SKILL.md`](plugin/microcap-leads/skills/microcap-leads/SKILL.md). The Grok setup adds the exact shared-workbook logging instructions. All three hosts need an independent qualification reviewer before delivery.

## Send the ZIP

Build the clean ZIP with `python scripts/build_zip.py`. Send the resulting `dist/microcap-leads-grokbot-v0.14.18.zip`; the recipient attaches it in Grok Bot and pastes the one-line instruction at the top of [SETUP.md](SETUP.md). The archive contains only setup, the sheet map, runtime scripts, plugin code, and required data. It contains no run history, research workspace, old hand labels, tests, or credentials.

The recipient needs Grok Bot access and Editor access to the specified Google workbook through Google Drive/Sheets. The default workflow requires no source-site login or X API key. The setup explains persistent run files, logging, recovery, and the independent QA requirement. The [sheet map](plugin/microcap-leads/skills/microcap-leads/references/sheet_map.md) and row-preparation script live inside the plugin so Claude and Codex can use the same logging structure.

Python 3.11+, `curl`, and the packages in [`requirements.txt`](plugin/microcap-leads/requirements.txt) are required. The qualification rule is [`references/requirements.md`](plugin/microcap-leads/skills/microcap-leads/references/requirements.md).

## Current validation limit

Version 0.14.18 has collection, ranking, and QA improvements, but its fresh 25-minute end-to-end pilot produced **6 independently accepted new people**, not 100. Human contact-quality labels for the latest run remain pending. Do not report the target or a model's QA decision as human-approved contacts.
