# Grok Bot setup: microcap shareholder leads

This is the ZIP workflow for Grok Bot. Claude Code and Codex use the plugin marketplace instructions in the repository README. This kit runs the public-source shareholder-leads workflow and records the actual result in the shared Google spreadsheet. The target is 100 **new, independently reviewed people** per run. A shortfall is a valid result and must be logged honestly. This release has not demonstrated 100 people in a 25-minute live run.

## What the human does

1. Open **Grok Bot** (the desktop product), complete its account sign-in flow, attach the ZIP, and paste this one line. If access comes through a Grok subscription, follow its account-linking prompt.

   > Unzip the attached ZIP into a persistent workspace folder, read SETUP.md, and follow it in order. Guide me through anything you cannot do yourself, connect only Google Drive/Sheets, verify independent qualification QA is available, then run the default search for 100 new people and log the actual result in the specified workbook without changing existing rows or inventing data. If the ZIP cannot be opened, guide me to upload the same file to Google Drive and import it from there.
2. When Grok Bot asks, connect **Google Drive and Google Sheets** using the Google account that has **Editor** access to [the shared workbook](https://docs.google.com/spreadsheets/d/1KXbhO6XB0Yu6eIqMZ48jS6v0Qn4ul7vyxiLSQ37TPlI/edit). If the account has only Viewer access, ask the workbook owner to grant Editor access. No GitHub account, X account, X API key, paid data feed, or additional service login is required for the default run. Do not turn on optional X collection.

If the ZIP attachment is visible in chat but cannot be read as a file, upload the **same ZIP** to the connected Google Drive account. Ask Grok Bot to bring that Drive file onto its computer and unzip it in `/workspace`. This uses the same Google sign-in. Do not copy source files by hand or use a different repository version.

## What Grok Bot does, in order

### 1. Unpack, verify, and install

- Locate the attached ZIP using your computer/filesystem tools. Extract it into persistent `/workspace/microcap-leads`, with `SETUP.md` directly in that folder. Use a similarly persistent workspace path if this Bot uses a different filesystem layout, and record the actual path.
- Run `python3 scripts/bootstrap.py` from the extracted folder. This checks the SHA-256 manifest, Python 3.11+, `curl`, creates `.venv`, and installs `plugin/microcap-leads/requirements.txt`. If `python3` is missing, install Python 3.11+ via the computer's ordinary package manager, then retry. Use the venv's `python` for every subsequent plugin command. A restored/reset computer may require rerunning bootstrap. No credentials belong in this folder.
- Keep `work/microcap-leads-history.jsonl`, `work/microcap-leads-sources.json`, and each `work/runs/<run-id>/` on persistent storage. Never delete or reset them between runs. Keep a backup of `work/` before any manual repair.
- Read `plugin/microcap-leads/skills/microcap-leads/SKILL.md`, its `references/requirements.md`, and the skills it names. These define the collector, judge, grader, gates, independent QA, and delivery. The Claude/Codex labels in the skill are role names; use your actual available models and record them. Do not assume the published timing/quality tests apply to Grok Bot.

### 2. Connect the destination and prepare a run

- Use the Google Drive/Sheets connection to open **exactly** spreadsheet ID `1KXbhO6XB0Yu6eIqMZ48jS6v0Qn4ul7vyxiLSQ37TPlI`, title `Disgruntled Shareholder Log (X sweeps)`. Confirm it is editable. Read `Agent Instructions` and the live header row of `Plugin Leads`, `Plugin Runs`, `Agent Ledger`, `Scrape Ledger`, and `Lead Review`. `plugin/microcap-leads/skills/microcap-leads/references/sheet_map.md` is the packaged mapping; if headers have changed, stop and resolve the mapping before writing.
- Never write to `Log` (the professor's work) or `Grok filter #1`. Do not overwrite, reorder, sort, or delete any existing sheet rows. Do not write human decisions in `Lead Review`.
- Choose the next unused run ID `YYYY-MM-DD-rNN` in the workbook's `Plugin Runs` column A, using **America/Los_Angeles** for the date. Check all five destination tabs for the ID. Store outputs under `work/runs/<run-id>/` and invoke the plugin from the `work/` directory so its history/source files persist there.
- Confirm a **fresh independent reviewer** is available for qualification QA. It must not be the same context/agent that judged or graded the candidates. If Grok Bot cannot dispatch a separate reviewer Bot/agent with the required artifacts, stop before accepting or delivering leads and report the limitation. Do not ask the user to stand in for the QA agent.
- Before collection, show the human the planned run ID, target of 100 new people, 90-day lookback, $300M cap, default 25-minute stop, Google workbook destination, actual model/effort if exposed, and whether independent QA is available. Then proceed without a second approval prompt.

### 3. Run the workflow

- Change the working directory to `work/`, then execute the state graph and commands in `plugin/microcap-leads/skills/microcap-leads/SKILL.md`, using the venv Python and `RUN=runs/<run-id>/engine`. Give the plugin's `deliver.py` the output directory `runs/<run-id>` so its files stay with this run. Record the actual model and effort if the Bot exposes them. Follow code-generated stop decisions; do not silently extend the same source mix until it reaches 100.
- Public pages only. Follow site access rules, backoff, and blocks. Use no login to source sites. The optional X API branch remains disabled.
- The definition of a lead is in `references/requirements.md`: current explicit or credible implied holder, separate concrete management/board grievance, and all live gates. Reverse split or dilution alone does not qualify. A generic call to vote does not prove ownership. One person per site/handle. Previously delivered people are excluded by the persistent history by default.
- Use the code for facts and files; do not compose a post, quote, cap, date, or source URL from memory. Use separate agent contexts for judge, grader, and independent QA as directed by the skill. Record actual per-agent model, effort, tokens and seconds when available; leave unknown values blank.
- Save `leads.json`, `leads.csv`, `run_report.json`, `run_metrics.json`, `run_metrics.md`, `checks.json`, and the run directory in `work/runs/<run-id>/`. The skill's `deliver.py` appends delivery history after checks pass. If spreadsheet upload fails afterward, **resume the sheet upload from these saved files**; do not rerun collection under the same ID or erase history.

### 4. Log the actual result

- Check `checks.json` reports `all_pass: true` and independent QA completed. Generate `run_metrics.json` using the skill's `run_metrics.py` command. From the extracted kit folder, run `python3 plugin/microcap-leads/skills/microcap-leads/scripts/prepare_sheet_rows.py --run-id <run-id> --run-date-pt <YYYY-MM-DD> --leads <saved-leads.json> --checks <saved-checks.json> --out <run-folder>/sheet_rows.json` to create header-keyed `Plugin Leads` and `Lead Review` rows. Read the packaged `sheet_map.md` and the live `Agent Instructions`; append rows by **header name**, then read them back to verify. For a partial or failed run, append a truthful `Plugin Runs` row and any actual ledger rows even if no leads were delivered. Do not mark a partial run as complete.
- `Plugin Leads`: only final `leads.json` entries, one row per independently QA-accepted new person. Preserve quote and full post text exactly. If `sheet_rows.json` lists `ownership_review_needed`, inspect that lead's independent QA verdict and fill `explicit` or `implicit` only when supported; otherwise stop that row and investigate. Do not fill missing model judgments with guesses. `Lead Review`: one matching row per delivered lead, with all human quality/contact decisions blank. `Agent Ledger`: one row per measured agent/session. `Scrape Ledger`: source/time segments from the run artifacts, with requests, raw items, post reads, shortlist, and coverage only when actually measured. `Plugin Runs`: one summary row with model/effort, counts, token and wall-time coverage, source coverage, QA counts, and an explicit shortfall/stop reason. Do not translate a missing value into zero.
- Check that the run ID was not already logged before each append. If an upload is interrupted, inspect the destination rows and append only missing rows. Re-read the exact written cells and compare key identifiers, counts, and URLs with the source files. Write a local `work/runs/<run-id>/sheet_upload_receipt.json` containing sheet names, row numbers, counts, and UTC write time; the receipt is a resume aid, not proof until readback succeeds.
- Tell the human: accepted new people versus target; distinct companies/sites; total raw source items and window coverage **when measured**; posts shortlisted/judged; independent QA outcomes; time, tokens, and their coverage; model/effort; blocked sources; where the files and sheet rows are; and every shortfall. Human Good/Bad and Contact Yes/No remain pending until reviewed.

## If something fails

| Symptom | Action |
| --- | --- |
| ZIP cannot be opened from the attachment | Upload the same ZIP to the connected Google Drive; ask Grok Bot to move it to `/workspace` and unzip it. Stop if the archive is still inaccessible. |
| Manifest mismatch | Reattach the original ZIP and extract into an empty kit folder. Do not execute a modified kit. |
| Python, `curl`, or package install missing | Install Python 3.11+ or `curl` with the normal package manager; rerun `python3 scripts/bootstrap.py`. If a site or package index is down, report the error and retry later. |
| Google file not found or view-only | Connect Drive/Sheets with the intended account; open the exact workbook link; ask the owner for Editor access if needed. Do not create a substitute workbook. |
| Independent QA cannot be dispatched | Stop before delivery. Keep collection artifacts and report the run incomplete. Do not relabel your own judgment as independent QA. |
| A source is blocked, rate limited, or incomplete | Honor the block/backoff; continue other permitted sources according to the skill and report source/window coverage. Do not bypass a challenge. |
| Fewer than 100 accepted new people | Log the actual number and stop reason. Do not fill with weak, repeated, unreviewed, or fabricated people. |
| Sheet upload fails after delivery | Keep history and saved output intact; reconnect Google and append only missing rows from the saved files. |
| Token or request counters unavailable | Leave the cells blank and set coverage to Partial/Unavailable; never estimate a precise count. |

## Version and limits

The included plugin is the published GitHub `main` snapshot named in `bundle_manifest.json`. The packaging test verifies file integrity and offline script checks; it does **not** prove Grok Bot attachment handling, its agent delegation, live source availability, or a 100-person result. If Grok Bot lacks an independent agent facility, this kit cannot complete the qualification gate on that host. Report that blocker instead of weakening the rule.
