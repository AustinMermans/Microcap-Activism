# microcap-leads plugin

Version 0.14.21. Finds and checks public posts from current holders of U.S.-headquartered companies with market caps at or below $300M. A lead must include a separate, concrete management or board grievance. A reverse split or dilution alone does not qualify. The run excludes previously delivered site/handle identities by default and requires independent qualification QA before delivery.

## Install

- Claude Code 2.1.275+: `/plugin install microcap-leads --marketplace AustinMermans/Microcap-Activism`, or `claude --plugin-dir ./plugin/microcap-leads` from a checkout.
- Codex: `codex plugin marketplace add AustinMermans/Microcap-Activism`, then install `microcap-leads` from the `microcap-activism` marketplace in the Plugins Directory.
- Grok Bot and other agent hosts: open the [portable ZIP instructions](../../SETUP.md). The same instructions also work with file-capable Claude Code and Codex sessions.

## Run

Use the `skills/microcap-leads/SKILL.md` orchestrator. Read its `references/requirements.md` first. The host needs Python 3.11+, `curl`, network access, and the packages in `requirements.txt`. Run in a writable directory and retain `microcap-leads-history.jsonl` and `microcap-leads-sources.json` between runs. The code writes `leads.json`, `leads.csv`, `checks.json`, `run_report.json`, `run_metrics.json`, and `run_metrics.md`.

Set `MICROCAP_SEC_CONTACT` to an approved work email before live SEC requests. For Google Sheets, follow [the setup guide](../../SETUP.md) to create or connect the operator's workbook. Use [the sheet guide](skills/microcap-leads/references/sheet_map.md) and `scripts/prepare_sheet_rows.py` from the main skill to append by header name and read back the rows. The plugin can produce local files without a Sheets connection.

The default target is 100 independently QA-accepted **new** people within a 25-minute budget. The pipeline may stop below 100; report the actual number, source coverage, and stop reason. The independent QA reviewer must have a separate context from the judge and grader. If that reviewer is unavailable, do not deliver leads. Human Good/Bad and Contact Yes/No are separate decisions and remain blank until a person reviews them.

Optional X API collection is off by default and requires separately approved credentials and spending. The default public-source run needs no X login.

## Validation

The fresh 25-minute end-to-end pilot accepted 6 new people. The ranker and source-allocation improvements have replay and pilot checks, but have not demonstrated 100 new people or measured human contact quality in a matched live run.
