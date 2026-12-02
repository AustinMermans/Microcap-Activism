# Microcap shareholder leads

This repository contains the `microcap-leads` plugin. It finds recent public posts from current holders of U.S. microcap companies who make a concrete complaint about management or the board. It checks the source post, company, market cap, recency, and activist exclusions, then requires an independent qualification review. The default target is **100 new people**; the workflow logs a shortfall instead of filling the list with weak or repeated leads.

## Set up the agent

Download the [v0.14.19 release ZIP](https://github.com/AustinMermans/Microcap-Activism/releases/download/v0.14.19/microcap-leads-v0.14.19.zip), attach it to your agent and paste the prompt in [SETUP.md](SETUP.md). The same kit works as a runbook on hosts with a persistent filesystem, Python 3.11+, curl, public network access and independent agent contexts. The wizard checks these prerequisites and guides the Google Sheets connection. A person with Editor access connects the shared workbook.

Claude Code and Codex also support native installation from this repository:

- **Claude Code:** run `/plugin install microcap-leads --marketplace AustinMermans/Microcap-Activism`, then invoke `/microcap-leads:microcap-leads`.
- **Codex:** run `codex plugin marketplace add AustinMermans/Microcap-Activism`, then `codex plugin add microcap-leads@microcap-activism` and invoke the `microcap-leads` skill.

For recurring runs, retain the same work directory. Each run has its own evidence folder and shares the account history and source register with later runs. The [qualification rules](plugin/microcap-leads/skills/microcap-leads/references/requirements.md) and [workbook map](plugin/microcap-leads/skills/microcap-leads/references/sheet_map.md) ship inside the kit. Public-source collection needs no source-site sign-in.

To reproduce the archive from a checkout, run `python scripts/build_zip.py`. The builder uses the committed files at HEAD and records the commit and SHA-256 checksums. The release asset excludes research history and credentials.

## What has been measured

The 25-minute v0.14.18 development pilot delivered six independently accepted new accounts against a target of 100. Human contact-quality labels for that pilot remain pending. Version 0.14.19 updates setup, packaging and repeat-run handling.
