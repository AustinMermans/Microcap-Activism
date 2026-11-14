---
description: Clean-room end-to-end run. The client's own words, an empty workspace, only this plugin. Live data (network), Python 3.11+ with the packages in requirements.txt, curl. See ../README.md.
tags: [e2e, live, network]
runs: 1
max_turns: 200
timeout_seconds: 3600
allowed_tools: [Read, Glob, Grep, Skill, Agent, TodoWrite, Bash, Write, Edit]
expected_outcome: leads.json and leads.csv in the workspace with verified leads (link, verbatim quote, market cap with source and date, site, author, date) from at least 2 sites, run_report.json, checks.json with all_pass true, and a plain statement of any shortfall.
---

Find me shareholders of US microcaps who are unhappy with management - I want a list I can contact.
