# microcap-leads plugin

Version 0.14.18 packages the state-graph workflow for Claude Code and Codex. It targets 100 **independently model-QA-accepted new people**, subject to a 25-minute default run budget. A shorter result is reported as a shortfall. Human Good/Bad and Contact Yes/No are separate labels and must not be inferred from model QA.

Generic market-subreddit scans begin with 20 exploratory archive pages per loop and expand only if they produce independently accepted leads. Company-community scans retain their separate budget. The source allocator honors its page cap, and run status reports token cost as unavailable when no agent token usage was recorded.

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

When collection and judging can overlap, the main skill now starts a bounded early judge preview about three minutes into a loop. `early_review.py prepare` snapshots complete collector lines, applies the ordinary free screen, and selects at most 75 ranked and 75 other-source posts. After collection, the normal full shortlist remains authoritative; `early_review.py reconcile` reuses an early verdict only for an exact unchanged source post and sends every other final post to the judge. The final grader, live gates and independent QA are unchanged. A saved-pilot replay reused 794 of 860 early reads across seven loops, with 66 extra reads; the two-loop integration replay preserved all 15 original judge keeps. Live wall-time and token savings, and the 100-person target, remain unproven. `run_metrics.json` reports the extra preview reads separately.

Optional X search is experimental and off by default. With an approved X developer app, set `X_BEARER_TOKEN` locally and approve a total API spend. After `state.py pick`, `skills/leads-collect/scripts/x_search.py` can write `LOOP/cand_x.jsonl` from that loop's screened issuer plan and universe with an explicit `--max-usd` search cap; `--execute` is required for any API request. `run_round.py finish --x-lookup-max-usd LOOKUP_CAP` provides a separate cap for original Post-ID re-fetches. The two caps must fit the approved total. With no token or lookup cap, X candidates fail closed at the live gate. No live X yield or contact-quality gain has been measured; the public-source workflow remains the default.

Each prefilter writes a lossless `person_packets.jsonl` shadow index of same-site handle/ticker groups; the index removes no posts. An optional `snowball.py run --company-first-pass-requests 40` scout cap gives more issuers an early turn and defers sibling communities to the rest pass. It is off by default because the frozen replay showed that it would delay a productive sibling community.

Stockhouse collection cools that venue for the loop after two blocked probes with no served page. The collector continues the other sites and records `venue_blocked`; a later loop already omits a venue with a high block rate. This prevents a challenged page from consuming the collection window through repeated requests.

The first StockTwits loop now scans one public page for up to 250 eligible issuers, then reads two deeper pages for up to 50 issuers chosen from those first-page posts. This uses current-run data only and consumes at most 350 of the run's 600 StockTwits collection requests. The original three-pages-per-issuer plan is available with `state.py pick --no-stocktwits-scout`. In a fresh 245-issuer pilot, StockTwits finished in 163.5 seconds with 322 requests; six people passed independent QA, including three from issuers beyond position 100 in the plan. A separate fresh 140-issuer pilot accepted four people, all within the first 100. These are different universe slices, not a matched yield comparison; human contact value is unreviewed.

Arctic Shift HTTP 422 responses now retry the identical public request within the existing retry count and deadline. In a pilot before this fix, 18 of 77 broad-Reddit requests returned 422 and were incorrectly treated as empty pages. Repeating one affected query returned a normal page. The fix has a regression test; its effect on accepted Reddit people has not yet been measured.

If an archive request still fails after retries, the collector records the failed subreddit page instead of treating it as an empty page. Market-subreddit scans keep their previous oldest-page cursor. Full company-subreddit scans persist their depth cursor and leave the issuer unfinished until its streams complete, so the next pull can resume. This prevents a failed first page from silently closing a potentially productive source. The effect on independently accepted people remains unmeasured.

The company-subreddit collision check requires stock context for a bare uppercase ticker, including in an exact-name subreddit. Cashtags and full company names still count. Accepted collision checks from older versions are rechecked before reuse. In a fresh pilot, `r/ciso` matched the CISO ticker but discussed the security profession; it consumed 19 requests and yielded 1,465 irrelevant candidates. A live check with the revised rule rejected that community after two probes while accepting `r/DVLT` and `r/CHRS`. An earlier probe also found a place-name collision at `r/Maia_City`. The normal background snowball queues companies found by current-run judging after the first loop; a broad default company scout remains unproven.

The ranker now mixes a small current-rule holder and management-grievance cue into its older model score. A blind sample of 50 posts below the pilot's ranker cutoff found two people who passed live gates and independent model QA. A fixed 0.4 cue weight would have put both into the same 300-post first-loop review budget without dropping any of that pilot's six known acceptances. A corrected replay also retained all 42 known acceptances from the earlier large run and all 18 across three smaller fresh pilots. These checks establish recovery of the observed misses, not future precision or a 100-person result.

An experimental `autocollect.py --reddit-scout` mode for a history-free first run spends about 90 seconds sampling the existing market-subreddit plan, then scouts checked company communities for seven issuers selected from distinct authors' current-run StockTwits posts. It resumes the market scan with any remaining time. This changes source order only; it does not qualify a post, hard-delete any candidate, or use prior person labels. The scout selection and request counts are logged in each loop. It is off by default: the first fresh-slice pivot yielded one independently QA-accepted Reddit person, while a second fresh-slice trial collected 94 community posts but yielded no judge keep from them. That is insufficient evidence to replace the normal source order.

The fresh 25-minute end-to-end pilot accepted 6 new people and fell 94 short of the target. The two ranker-tail acceptances were found after its deadline and are not included in that result. This release has not had a matched live run proving its 100-person yield or human contact quality. The last official run used an earlier build; its human contact labels remain pending.
