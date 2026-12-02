# Attach the [ZIP](https://github.com/AustinMermans/Microcap-Activism/releases/download/v0.14.23/microcap-leads-v0.14.23.zip) and give your agent this line

> Open this kit, follow SETUP.md, set up my Google Sheet, and run the weekly shareholder search.

## Which instructions should the agent open?

| If you are the agent and you need to… | Open this |
| --- | --- |
| Start from the ZIP or set up a new work folder | [Setup guide](SETUP.md). Start here for Grok Bot or any agent that can open the files. |
| Install the plugin in Claude Code or Codex | [Install guide](plugin/microcap-leads/README.md#install). Then follow the setup guide to connect the spreadsheet. |
| Run the search | [Search instructions](plugin/microcap-leads/skills/microcap-leads/SKILL.md). Use the [lead rules](plugin/microcap-leads/skills/microcap-leads/references/requirements.md) to decide who counts. |
| Save the results | Follow the [sheet guide](plugin/microcap-leads/skills/microcap-leads/references/sheet_map.md) to set up the tabs and save results. |

## What the agent does, in order

1. **Get ready.** Check the tools and ask for a work email for SEC requests.
2. **Set up your spreadsheet.** Use one you give the agent or make a new one in your Google account. Save the link for next week.
3. **Check earlier runs.** Reuse the same work folder and read your delivery history.
4. **Choose companies.** Look for U.S.-based public companies worth up to $300 million. Check recent filings and skip companies that already have an activist.
5. **Find public posts.** Look back 90 days for shareholders who describe a specific problem with management or the board.
6. **Check the evidence.** Read the post, match the quote, and check the company, date, and evidence that the author still owns shares.
7. **Get a second opinion.** A fresh agent reviews each candidate. Only approved, new accounts go on the list.
8. **Save and report.** Add the accounts to **Plugin Leads** and the run summary to **Plugin Runs**. Read the rows back and tell you how many were found, where they are, and why the search stopped.

The search runs until it finds the requested number of qualified new accounts (100 by default) or the host runs out of weekly model quota. If quota runs out first, the agent saves its work and reports the shortfall. You record your contact decisions in **Lead Review**.
