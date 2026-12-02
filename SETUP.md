# Set up microcap shareholder leads

## Start here

Attach the release ZIP to your agent, or extract it in a persistent folder the agent can access. In Grok Bot, Claude Code, Codex or another tool-enabled host, paste this:

> Read SETUP.md in this ZIP. Check what your host can do, help me connect the shared workbook, and keep the same work folder every week. Run the default search only when you can verify sources and dispatch a fresh independent reviewer. Log the actual outcome and any shortfall.

### 1. Check the host and prepare the files

- Identify the actual host and model. Confirm you can read the ZIP or extracted files, execute Python and curl, reach the public sources, and write to a persistent folder. If the attachment is inaccessible, ask the user to extract it into a shared workspace or import the same ZIP through their connected Google Drive. A text-only session can guide the user to a host with these capabilities.
- From the extracted folder run `python3 scripts/bootstrap.py` (Windows: `py -3 scripts/bootstrap.py`). Python 3.11+ and curl must be on PATH. The installer checks the manifest, installs dependencies, scores a sample with both packaged models, and prints the exact virtual-environment Python path. Use that interpreter for every plugin command.
- For an upgrade, extract the new kit in a separate folder and reuse the previous persistent work directory. For a first install, use the kit's `work/` folder. Keep the shared history, source register, and dated run directories together. With the documented layout, initialization imports previously delivered people from older per-run histories and seeds an absent shared source register from the most recently modified legacy register. Older source totals remain in their original run folders.
- Read `plugin/microcap-leads/skills/microcap-leads/SKILL.md` and its qualification rules. Record the actual models used. Verify that the host can dispatch separate judge, grader, and independent reviewer contexts with access to the artifacts. If a capability is unavailable, identify it before collection and show how to resume on a capable host.
- The shared-workbook workflow needs Google Drive/Sheets with Editor access to the workbook below. The default source collection uses public data without source-site credentials. Optional paid X collection stays disabled.

### 2. Connect the destination and prepare a run

- Use the Google Drive/Sheets connection to open **exactly** spreadsheet ID `1KXbhO6XB0Yu6eIqMZ48jS6v0Qn4ul7vyxiLSQ37TPlI`, title `Disgruntled Shareholder Log (X sweeps)`. Confirm it is editable. Read `Agent Instructions` and the live header row of `Plugin Leads`, `Plugin Runs`, `Agent Ledger`, `Scrape Ledger`, and `Lead Review`. `plugin/microcap-leads/skills/microcap-leads/references/sheet_map.md` is the packaged mapping; if headers have changed, stop and resolve the mapping before writing.
- Never write to `Log` (the professor's work) or `Grok filter #1`. Do not overwrite, reorder, sort, or delete any existing sheet rows. Do not write human decisions in `Lead Review`.
- Choose the next unused run ID `YYYY-MM-DD-rNN` in the workbook's `Plugin Runs` column A, using **America/Los_Angeles** for the date. Check all five destination tabs for the ID. Store outputs under `work/runs/<run-id>/` and invoke the plugin from the `work/` directory so its history/source files persist there.
- Confirm a **fresh independent reviewer** is available for qualification QA. It must not be the same context/agent that judged or graded the candidates. If the host cannot dispatch the reviewer, report the missing capability before starting collection. Do not ask the user to stand in for the QA agent.
- Before collection, show the human the planned run ID, target of 100 new people, 90-day lookback, $300M cap, default 25-minute stop, Google workbook destination, actual model/effort if exposed, and whether independent QA is available. Before starting, check prior delivered workbook rows by venue and public handle and by post ID, including prior dated tabs when a different workspace was used. Reconcile verified historical deliveries with the persistent history before selecting new people. Run one workbook delivery at a time.

### 3. Run the workflow

- Change the working directory to `work/`, then execute the state graph and commands in `plugin/microcap-leads/skills/microcap-leads/SKILL.md`, using the venv Python and `RUN=runs/<run-id>/engine`. Call the skill scripts by their absolute paths under the extracted kit. From the persistent work directory initialize with `<venv-python> <absolute-path-to-state.py> init --run runs/<run-id>/engine --history microcap-leads-history.jsonl --sources microcap-leads-sources.json`. Confirm the printed history and source paths both point to the shared work directory. Give the plugin's `deliver.py` the output directory `runs/<run-id>` so its files stay with this run. Record the actual model and effort if the Bot exposes them. Follow code-generated stop decisions; do not silently extend the same source mix until it reaches 100.
- Public pages only. Follow site access rules, backoff, and blocks. Use no login to source sites. The optional X API branch remains disabled.
- The definition of a lead is in `references/requirements.md`: current explicit or credible implied holder, separate concrete management/board grievance, and all live gates. Reverse split or dilution alone does not qualify. A generic call to vote does not prove ownership. One person per site/handle. Previously delivered people are excluded by the persistent history by default.
- Use the code for facts and files; do not compose a post, quote, cap, date, or source URL from memory. Use separate agent contexts for judge, grader, and independent QA as directed by the skill. Record actual per-agent model, effort, tokens and seconds when available; leave unknown values blank.
- Save `leads.json`, `leads.csv`, `run_report.json`, `run_metrics.json`, `run_metrics.md`, `checks.json`, and the run directory in `work/runs/<run-id>/`. The skill's `deliver.py` appends delivery history after checks pass. If spreadsheet upload fails afterward, **resume the sheet upload from these saved files**; do not rerun collection under the same ID or erase history.

### 4. Log the actual result

- Check `checks.json` reports `all_pass: true` and independent QA completed. Generate `run_metrics.json` using the skill's `run_metrics.py` command. From the extracted kit folder, use the venv interpreter to run `<venv-python> plugin/microcap-leads/skills/microcap-leads/scripts/prepare_sheet_rows.py --run-id <run-id> --run-date-pt <YYYY-MM-DD> --leads <saved-leads.json> --checks <saved-checks.json> --out <run-folder>/sheet_rows.json` to create header-keyed `Plugin Leads` and `Lead Review` rows. Read the packaged `sheet_map.md` and the live `Agent Instructions`; append rows by **header name**, then read them back to verify. For a partial or failed run, append a truthful `Plugin Runs` row and any actual ledger rows even if no leads were delivered. Do not mark a partial run as complete.
- `Plugin Leads`: only final `leads.json` entries, one row per independently QA-accepted new person. Preserve quote and full post text exactly. If `sheet_rows.json` lists `ownership_review_needed`, inspect that lead's independent QA verdict and fill `explicit` or `implicit` only when supported; otherwise stop that row and investigate. Do not fill missing model judgments with guesses. `Lead Review`: one matching row per delivered lead, with all human quality/contact decisions blank. `Agent Ledger`: one row per measured agent/session. `Scrape Ledger`: source/time segments from the run artifacts, with requests, raw items, post reads, shortlist, and coverage only when actually measured. `Plugin Runs`: one summary row with model/effort, counts, token and wall-time coverage, source coverage, QA counts, and an explicit shortfall/stop reason. Do not translate a missing value into zero.
- Check that the run ID was not already logged before each append. If an upload is interrupted, inspect the destination rows and append only missing rows. Re-read the exact written cells and compare key identifiers, counts, and URLs with the source files. Write a local `work/runs/<run-id>/sheet_upload_receipt.json` containing sheet names, row numbers, counts, and UTC write time; the receipt is a resume aid, not proof until readback succeeds.
- Tell the human: accepted new people versus target; distinct companies/sites; total raw source items and window coverage **when measured**; posts shortlisted/judged; independent QA outcomes; time, tokens, and their coverage; model/effort; blocked sources; where the files and sheet rows are; and every shortfall. Human Good/Bad and Contact Yes/No remain pending until reviewed.

## If something fails

| Symptom | Action |
| --- | --- |
| ZIP cannot be opened from the attachment | Upload the same ZIP to the connected Google Drive; ask the host to move it to its persistent workspace and unzip it. Stop if the archive is still inaccessible. |
| Manifest mismatch | Reattach the original ZIP and extract into an empty kit folder. Do not execute a modified kit. |
| Python, `curl`, or package install missing | Install Python 3.11+ or `curl` with the normal package manager; rerun `python3 scripts/bootstrap.py`. If a site or package index is down, report the error and retry later. |
| Google file not found or view-only | Connect Drive/Sheets with the intended account; open the exact workbook link; ask the owner for Editor access if needed. Do not create a substitute workbook. |
| Independent QA cannot be dispatched | Stop before delivery. Keep collection artifacts and report the run incomplete. Do not relabel your own judgment as independent QA. |
| A source is blocked, rate limited, or incomplete | Honor the block/backoff; continue other permitted sources according to the skill and report source/window coverage. Do not bypass a challenge. |
| Fewer than 100 accepted new people | Log the actual number and stop reason. Do not fill with weak, repeated, unreviewed, or fabricated people. |
| Sheet upload fails after delivery | Keep history and saved output intact; reconnect Google and append only missing rows from the saved files. |
| Token or request counters unavailable | Leave the cells blank and set coverage to Partial/Unavailable; never estimate a precise count. |

## Version and limits

The manifest identifies the Git commit used to build the archive. Host access to attachments, public websites, independent review and the workbook is checked in each installation. The fresh 25-minute development pilot accepted six new people against the target of 100.
