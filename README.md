# Attach the [ZIP](https://github.com/AustinMermans/Microcap-Activism/releases/download/v0.14.20/microcap-leads-v0.14.20.zip) and give your agent this line

> Open this kit, follow SETUP.md, run the weekly shareholder search, and show me the results in our shared spreadsheet.

## Which instructions should the agent open?

| If you are the agent and you need to… | Open this |
| --- | --- |
| Start from the ZIP or set up a new work folder | [Setup guide](SETUP.md). Start here for Grok Bot or any agent that can open the files. |
| Install the plugin in Claude Code or Codex | [Install guide](plugin/microcap-leads/README.md#install). Then follow the setup guide to connect the spreadsheet. |
| Run the search | [Search instructions](plugin/microcap-leads/skills/microcap-leads/SKILL.md). Use the [lead rules](plugin/microcap-leads/skills/microcap-leads/references/requirements.md) to decide who counts. |
| Save the results | Read the **Agent Instructions** tab in the [shared spreadsheet](https://docs.google.com/spreadsheets/d/1KXbhO6XB0Yu6eIqMZ48jS6v0Qn4ul7vyxiLSQ37TPlI/edit), then use the [sheet guide](plugin/microcap-leads/skills/microcap-leads/references/sheet_map.md) to find the right columns. |

## What the agent does, in order

1. **Get ready.** Open the kit, check the tools, and make sure a second agent can review the results independently.
2. **Open the shared spreadsheet.** Ask you to sign in if needed. Check that the agent can add rows.
3. **Check earlier runs.** Reuse the same work folder and read the list of accounts the team has already received.
4. **Choose companies.** Look for U.S.-based public companies worth up to $300 million. Check recent filings and skip companies that already have an activist.
5. **Find public posts.** Look back 90 days for shareholders who describe a specific problem with management or the board.
6. **Check the evidence.** Read the post, match the quote, and check the company, date, and evidence that the author still owns shares.
7. **Get a second opinion.** A fresh agent reviews each candidate. Only approved, new accounts go on the list.
8. **Save and report.** Add the accounts to **Plugin Leads** and the run summary to **Plugin Runs**. Read the rows back and tell you how many were found, where they are, and why the search stopped.

The default search aims for 100 new accounts in 25 minutes. If it finds six, it reports six. The team records its own contact decisions in **Lead Review**.
