# Microcap shareholder leads

This repository contains the `microcap-leads` plugin. It finds recent public posts from current holders of U.S. microcap companies who make a concrete complaint about management or the board. It checks the source post, company, market cap, recency, and activist exclusions, then requires an independent qualification review. The default target is **100 new people**; the workflow logs a shortfall instead of filling the list with weak or repeated leads.

## Send the ZIP

Build the clean ZIP with `python scripts/build_zip.py`. Send the resulting `dist/microcap-leads-grokbot-v0.14.18.zip`; the recipient attaches it in Grok Bot and pastes the one-line instruction at the top of [SETUP.md](SETUP.md). The archive contains only setup, the sheet map, runtime scripts, plugin code, and required data. It contains no run history, research workspace, old hand labels, tests, or credentials.

The recipient needs Grok Bot access and Editor access to the specified Google workbook through Google Drive/Sheets. The default workflow requires no source-site login or X API key. The setup explains persistent run files, logging, recovery, and the independent QA requirement.

## Claude Code and Codex

The plugin is in [`plugin/microcap-leads`](plugin/microcap-leads/README.md). Install it from this repository's marketplace or load the plugin directory directly. Its `skills/microcap-leads/SKILL.md` is the run procedure; `references/requirements.md` is the qualification rule. Python 3.11+, `curl`, and `plugin/microcap-leads/requirements.txt` are required.

## Current validation limit

Version 0.14.18 has collection, ranking, and QA improvements, but its fresh 25-minute end-to-end pilot produced **6 independently accepted new people**, not 100. Human contact-quality labels for the latest run remain pending. Do not report the target or a model's QA decision as human-approved contacts.
