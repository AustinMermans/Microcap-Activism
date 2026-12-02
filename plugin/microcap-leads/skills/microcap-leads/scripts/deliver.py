"""Deliver a run (V1): the final list and run files, all written by code from leads that passed the gates.

  python deliver.py --run RUN [--out-dir .] [--target N]

1. final.py over every loop (one lead per person, ranked, site shares, needs_widening); never deletes a lead for a share
2. OUT/leads.json   one object per lead: rank, ticker, company, market cap (USD, source, as-of date), site, author, post date, link,
                    quote, post text, crit_score and owner_score (judge, 1-5; the ranking), tier, owner evidence, complaint strength, how verified
3. OUT/leads.csv    the same columns
4. OUT/label/index.html   blind labeling page (leads-label build_page.py; the judge's reasons are hidden so labels are independent)
5. OUT/run_report.json    leads, unavailable good-lead estimate until current-policy human labels, tokens (as noted from subagent notifications; approximate), seconds, sites and
                    shares, companies, loops, funnel per loop, gate failures, venues stopped or blocked, shortfalls
6. OUT/leads_sample.md    10 leads spread over the ranking, for a quick read (and the eval's LLM grader)
7. OUT/checks.json        code checks over OUT/leads.json (check_output.py): every lead has a link, a quote found in its text, a market
                    cap <= $300M with source and date, a post date inside the window; one lead per person; >= 2 sites
8. (O0) delivery history: the newly delivered people are appended to the run's history file (run.json history; default
   ./microcap-leads-history.jsonl), so the next run excludes them. run_report.json adds new_people, repeat_people_excluded,
   new_good_lead_estimate (null until current-policy human labels), tokens_per_new_good_lead and per-sub-site yield (sub_sites; leads per 100 requests).
9. (O2) event pivot: leads.json/csv carry the company's top SEC event (event_type, event_label, event_form, event_date, event_url,
   event_score, event_types; blank when the company had none); leads_sample.md shows it; run_report.json adds "events" (companies
   scanned, companies with events, by type, SEC requests and seconds, event companies searched per loop, leads from event companies
   and their share, leads by event type); checks.json adds event_attached (every lead's event matches RUN/events.json).
10. (G1) run_report.json adds company_subs_snowball {companies, subs_read, subs_rejected_collision, posts, keeps, leads}
   (H1: + companies_from_history, subs_reused_from_register, per_subreddit posts/keeps/leads, background = snowball.py summary),
   pennystocks_sweep {items, matches, per-subreddit pages and coverage, handed_to_loops, judge_keeps, gated_leads, leads} and
   gate5_live {checked, failed_contest, failed_new_13d, edgar_errors, failed_tickers}.
11. (I2) run_report.json adds snowball_venues: per new venue (substack, changeorg, wallstreet_online, bluesky_filtered) requests,
   posts collected, posts handed to loops, judge keeps, leads, companies read, blocked, robots_disallowed; background = the
   snowball_venues.py summary (budget, seconds, pending, change.org petitions and web-search queries).
Prints a one-line summary.
"""
import argparse, csv, glob, json, os, subprocess, sys, time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import state  # noqa: E402
import registry  # noqa: E402

SITE_NAME = {"stocktwits": "StockTwits", "reddit_archive": "Reddit", "ihub": "InvestorsHub (iHub)", "stockhouse": "Stockhouse",
             "tradingview": "TradingView", "bluesky": "Bluesky", "substack": "Substack", "changeorg": "change.org",
             "wallstreet_online": "wallstreet-online.de"}
COLS = ["rank", "ticker", "company", "market_cap_usd", "market_cap_source", "market_cap_asof", "site", "venue", "author", "post_date", "url",
        "quote", "text", "crit_score", "owner_score", "tier", "owner_evidence", "strength", "verified_via", "found_by", "id",
        "event_type", "event_label", "event_form", "event_date", "event_url", "event_score", "event_types"]
# Earlier 0.93 precision applied to an older qualification rubric, not contact value.
# Human contact labels are required before a contact-quality count can be reported.


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True); ap.add_argument("--out-dir", default="."); ap.add_argument("--target", type=int)
    a = ap.parse_args()
    R, O = os.path.abspath(a.run), os.path.abspath(a.out_dir)
    os.makedirs(O, exist_ok=True)
    cfg = state.jload(os.path.join(R, "run.json"))
    fin = state.final(R, a.target)
    leads = state.jload(os.path.join(R, "delivered.json"), []) or []
    out = []
    for l in leads:
        row = {k: l.get(k) for k in COLS}
        row["venue"] = l.get("venue")
        row["site"] = SITE_NAME.get(l.get("venue"), l.get("venue"))
        out.append(row)
    json.dump(out, open(os.path.join(O, "leads.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(O, "leads.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for row in out:
            w.writerow(row)
    # blind labeling page: the pipeline's reasons are hidden
    blind = [{**l, "why": "", "pred": None, "crit_score": None, "owner_score": None,
              **{k: None for k in ("event_type", "event_label", "event_form", "event_date", "event_url", "event_score", "event_types")}} for l in leads]
    bp = os.path.join(R, "leads_blind.json")
    json.dump(blind, open(bp, "w", encoding="utf-8"), ensure_ascii=False)
    lab = subprocess.run([sys.executable, os.path.join(SK, "leads-label", "scripts", "build_page.py"), "--out", os.path.join(O, "label"),
                          "--leads", f"run={bp}"], capture_output=True, text=True, env=state.ENV)
    # sample for a quick read
    k = min(10, len(out))
    idx = sorted({round(i * (len(out) - 1) / max(1, k - 1)) for i in range(k)}) if k else []
    md = [f"# Lead sample ({len(idx)} of {len(out)}), run date {time.strftime('%Y-%m-%d')}", ""]
    for i in idx:
        l = out[i]
        cap = l["market_cap_usd"]
        md += [f"## {l['rank']}. {l['ticker']} - {l['company']}",
               f"- market cap: ${cap / 1e6:.1f}M ({l['market_cap_source']}, {l['market_cap_asof']})" if cap else "- market cap: missing",
               f"- site: {l['site']}; author: {l['author']}; posted: {(l['post_date'] or '')[:10]}; link: {l['url']}",
               *([f"- why this company (SEC event): {l['event_label']} ({l['event_form']}, {l['event_date']}): {l['event_url']}"] if l.get("event_type") else []),
               f"- quote: \"{l['quote']}\"", f"- post: {(l['text'] or '').replace(chr(10), ' ')[:700]}", ""]
    open(os.path.join(O, "leads_sample.md"), "w", encoding="utf-8").write("\n".join(md))
    # report
    ls = state.loops(R)
    tok_loop = state.tokens_by_loop(R)
    funnel, gate_fail, venues = [], Counter(), {}
    for n in ls:
        L = os.path.join(R, f"loop_{n}")
        s = lambda f: state.jload(os.path.join(L, "stages", f), {}) or {}
        srch, t0, j, g, v = s("search.json"), s("tier0.json"), s("judge.json"), s("grade.json"), s("verify_stats.json")
        rk, su = s("ranker.json"), s("state_update.json")
        funnel.append({"loop": n, "tokens_noted": tok_loop.get(n, 0), "collected": srch.get("collected"),
                       "ranker": {k: rk.get(k) for k in ("in", "kept", "dropped", "dropped_score_max", "exempt", "exempt_by_site")} if rk else None,
                       "shortlist": srch.get("shortlist"), "tier0_kept": t0.get("tier0_kept"), "block_rates": su.get("block_rates"),
                       # V3: characters per post the first pass read (truncated to 500) and the judge read (full post)
                       "tier0_avg_chars": t0.get("tier0_avg_chars", srch.get("t0_avg_chars")), "tier1_avg_chars": t0.get("tier1_avg_chars"),
                       "sites_skipped_blocked": su.get("retired_blocked"),
                       "judge_kept": j.get("kept"), "grader_removed": (g.get("applied") or {}).get("removed", g.get("removed")),
                       "gates_passed": v.get("gates_passed"), "leads": v.get("delivered"),
                       "tier0_skipped": os.path.exists(os.path.join(L, ".tier0_skipped"))})
        for kf, x in (v.get("gate_fail") or {}).items():
            gate_fail[kf] += x
        for f in glob.glob(os.path.join(L, "collect_stats", "*.json")):
            cs = state.jload(f, {}) or {}
            site = os.path.basename(f)[:-5]
            agg = venues.setdefault(site, Counter())
            for kk in ("requests", "blocked", "written", "rate_limited", "rate_limit_gave_up", "host_backoffs", "retry_after_waits"):
                agg[kk] += int(cs.get(kk) or 0)
            if cs.get("venue_down"):
                agg["venue_down_loops"] += 1
            if "deadline" in (cs.get("stops") or []):
                agg["stopped_at_deadline"] += 1
    agents = state.rows_jsonl(os.path.join(R, "agents.jsonl"))
    tok = sum(int(x.get("tokens") or 0) for x in agents)
    secs = round(time.time() - cfg["started"])
    n = len(out)
    good = None
    sites_json = state.jload(os.path.join(R, "sites.json"), {}) or {}
    comps = state.jload(os.path.join(R, "companies.json"), {}) or {}
    rep = {"leads": n, "target": cfg["target"], "model": cfg.get("model"), "effort": cfg.get("effort"),
           "good_lead_estimate": good,
           "qualification_qa_required": fin.get("qualification_qa_required"),
           "qualification_qa": fin.get("qualification_qa"),
           "pending_qa_rounds": fin.get("pending_qa_rounds", []),
           "good_lead_basis": "unavailable until current-policy human labels; older 0.93 qualification precision is not contact quality",
           "tokens": tok or None, "tokens_note": "sum of subagent usage noted from task notifications (state.py note); the main session's own tokens are not included" if tok else "not measured (no subagent usage noted)",
           "tokens_per_good_lead": round(tok / good) if tok and good else None,
           "seconds": secs, "seconds_per_lead": round(secs / n, 1) if n else None,
           "sites_with_leads": len(fin.get("sites") or {}), "sites": fin.get("sites"), "site_shares": fin.get("site_shares"),
           "non_stocktwits_share": fin.get("non_stocktwits_share"), "needs_widening": fin.get("needs_widening"), "widening_why": fin.get("widening_why"),
           "tiers": fin.get("tiers"), "companies": fin.get("companies"), "companies_with_2plus": fin.get("companies_with_2plus"),
           "first_pass_avg_chars_per_post": (round(sum(f["tier0_avg_chars"] for f in funnel if f.get("tier0_avg_chars")) / max(1, sum(1 for f in funnel if f.get("tier0_avg_chars"))), 1)
                                             if any(f.get("tier0_avg_chars") for f in funnel) else None),
           "loops": len(ls), "funnel": funnel, "gate_failures": dict(gate_fail), "venues": {k: {**dict(v), "block_rate": round(v["blocked"] / v["requests"], 3) if v.get("requests") else 0.0} for k, v in venues.items()},
           "site_states": {s: x.get("state") for s, x in sites_json.items()}, "company_stages": dict(Counter(c["stage"] for c in comps.values())),
           "agents": len(agents), "budgets": {"time_s": cfg.get("time_budget_s") or None, "tokens_per_lead_stop": cfg.get("tpl_stop") or None,
                                             "token_ceiling": state.token_ceiling(cfg) or None},
           "weekly_quota_exhausted": state.weekly_quota_exhausted(R),
           "stop_reason": (state.jload(os.path.join(R, "status.json"), {}) or {}).get("why"),
           "shortfall": None}
    short = []
    if n < cfg["target"]:
        short.append(f"{cfg['target'] - n} leads short of {cfg['target']}")
    if fin.get("needs_widening"):
        short += fin.get("widening_why") or []
    rep["shortfall"] = "; ".join(short) or None
    # O0: new people against the history as it stood when the run started; repeats excluded; per-sub-site yield; history append
    hp = os.path.join(R, "history_persons.txt")
    hk = {x.strip() for x in open(hp, encoding="utf-8") if x.strip()} if os.path.exists(hp) else set()
    persons = [registry.person_key(l.get("venue"), l.get("author"), l.get("id")) for l in leads]
    new_p = sum(1 for k in persons if k not in hk)
    excl_people, excl_posts = set(), 0
    for m in ls:
        for r in state.rows_jsonl(os.path.join(R, f"loop_{m}", "history_excluded.jsonl")):
            excl_people.add(r.get("person")); excl_posts += 1
    new_good = None
    hist_path = cfg.get("history") or os.path.join(os.path.dirname(R), registry.HISTORY_DEFAULT)
    history_artifact = (os.path.relpath(os.path.join(O, "leads.json"), os.path.dirname(hist_path))
                        if os.path.splitdrive(O)[0].lower() == os.path.splitdrive(hist_path)[0].lower()
                        else os.path.join(O, "leads.json"))
    appended = 0  # History is written only after the final output checks pass.
    subs = {k: {x: v.get(x) for x in ("site", "state", "origin", "requests", "posts", "keeps", "leads", "yield")} | {"access": v.get("access")}
            for k, v in sites_json.items() if v.get("kind") == "subsite" and (v.get("requests") or v.get("posts") or v.get("keeps"))}
    rep.update({"new_people": new_p, "repeat_people_delivered": len(leads) - new_p, "include_history_repeats": bool(cfg.get("include_history_repeats")),
                "repeat_people_excluded": len(excl_people), "repeat_posts_excluded": excl_posts, "history_people_at_start": len(hk),
                "history_file": hist_path, "history_appended": appended,
                "new_good_lead_estimate": new_good, "tokens_per_new_good_lead": round(tok / new_good) if tok and new_good else None,
                "site_yield": {s: {"requests": x.get("requests"), "posts": x.get("posts"), "keeps": x.get("keeps"), "leads": x.get("leads"),
                                   "yield_leads_per_100_requests": round(100.0 * x["leads"] / x["requests"], 3) if x.get("requests") else None}
                               for s, x in sites_json.items() if x.get("kind") != "subsite"},
                "sub_sites": dict(sorted(subs.items(), key=lambda kv: (-(kv[1].get("leads") or 0), -(kv[1].get("keeps") or 0), -(kv[1].get("requests") or 0)))),
                "source_register": cfg.get("sources"), "allocation": registry.METHOD})
    rep["site_states"] = {s: x.get("state") for s, x in sites_json.items() if x.get("kind") != "subsite"}
    # O2: the EVENTS step and how much it yielded
    evd = state.jload(os.path.join(R, "events.json"), {}) or {}
    if evd:
        evmap = evd.get("events") or {}
        per_loop = []
        for m in ls:
            plan = state.jload(os.path.join(R, f"loop_{m}", "plan.json"), {}) or {}
            ll = state.jload(os.path.join(R, f"loop_{m}", "leads.json"), []) or []
            per_loop.append({"loop": m, "event_companies_planned": len(plan.get("event_companies") or []),
                             "gated_leads": len(ll), "gated_leads_at_event_companies": sum(1 for l in ll if (l.get("ticker") or "").upper() in evmap)})
        searched = sum(1 for t in evmap if (comps.get(t) or {}).get("searches"))
        ne = sum(1 for l in leads if l.get("event_type"))
        rep["events"] = {"step": "EVENTS (events.py scan, before loop 1)", "window": evd.get("window"), "companies_scanned": evd.get("companies_scanned"),
                         "companies_with_events": len(evmap), "event_company_share_of_universe": round(len(evmap) / evd["companies_scanned"], 3) if evd.get("companies_scanned") else None,
                         "by_type": evd.get("by_type"), "sec_requests": evd.get("requests_total_this_run", evd.get("requests")), "sec_throttled": evd.get("throttled"), "sec_errors": evd.get("errors"),
                         "seconds": evd.get("seconds"), "stopped": evd.get("stopped"), "event_companies_searched": searched, "per_loop": per_loop,
                         "leads_from_event_companies": ne, "share_of_leads_from_event_companies": round(ne / n, 3) if n else None,
                         "event_companies_with_leads": len({l["ticker"] for l in leads if l.get("event_type")}),
                         "leads_by_event_type": dict(Counter(l["event_type"] for l in leads if l.get("event_type"))),
                         "tokens": 0, "note": "code only (no model tokens); counted against the run's time budget"}
    else:
        rep["events"] = {"step": "not run (state.py init --no-events)"}
    rep.update(g1_sections(R, ls, leads))
    json.dump(rep, open(os.path.join(O, "run_report.json"), "w", encoding="utf-8"), indent=1)
    chk_cmd = [sys.executable, os.path.join(HERE, "check_output.py"), "--leads", os.path.join(O, "leads.json"), "--days", str(cfg.get("days", 90)),
               "--out", os.path.join(O, "checks.json")]
    if hk and not cfg.get("include_history_repeats"):
        chk_cmd += ["--history-persons", hp]
    if os.path.exists(os.path.join(R, "events.json")):
        chk_cmd += ["--events", os.path.join(R, "events.json")]
    chk = subprocess.run(chk_cmd, capture_output=True, text=True, env=state.ENV)
    checks = json.loads(chk.stdout.strip().splitlines()[-1]) if chk.stdout.strip() else {"all_pass": False, "error": chk.stderr[-300:]}
    if not checks.get("all_pass"):
        raise SystemExit(f"Delivery checks failed; history unchanged: {json.dumps(checks)[-700:]}")
    try:
        appended = registry.append_history(hist_path, leads, history_artifact,
                                          exclude_repeats=not cfg.get("include_history_repeats"))
    except (ValueError, TimeoutError) as error:
        checks.update(all_pass=False, history_error=str(error))
        with open(os.path.join(O, "checks.json"), "w", encoding="utf-8") as stream:
            json.dump(checks, stream, indent=1)
        raise SystemExit(str(error)) from error
    rep["history_appended"] = appended
    json.dump(rep, open(os.path.join(O, "run_report.json"), "w", encoding="utf-8"), indent=1)
    print(json.dumps({"leads": n, "good_lead_estimate": good, "new_people": new_p, "new_good_lead_estimate": new_good,
                      "repeat_people_excluded": len(excl_people),
                      "events": {k: rep["events"].get(k) for k in ("companies_with_events", "leads_from_event_companies", "share_of_leads_from_event_companies")}, "history_appended": appended,
                      "company_subs_snowball": {k: rep["company_subs_snowball"].get(k) for k in ("companies", "companies_from_history", "subs_read", "subs_reused_from_register", "subs_rejected_collision", "posts", "keeps", "leads")},
                      "pennystocks_sweep": {k: rep["pennystocks_sweep"].get(k) for k in ("items", "matches", "judge_keeps", "leads", "complete")},
                      "gate5_live": {k: rep["gate5_live"].get(k) for k in ("checked", "failed_contest", "failed_new_13d", "edgar_errors")}, "sites": fin.get("sites"), "non_stocktwits_share": fin.get("non_stocktwits_share"),
                      "snowball_venues": {v: {k: x.get(k) for k in ("requests", "posts", "keeps", "leads")} for v, x in (rep["snowball_venues"].get("per_venue") or {}).items()},
                      "tokens": tok or None, "seconds": secs, "checks_all_pass": checks.get("all_pass"), "label_page": lab.returncode == 0,
                      "shortfall": rep["shortfall"], "files": [os.path.join(O, f) for f in ("leads.json", "leads.csv", "run_report.json", "label/index.html", "checks.json")]}))


def g1_sections(R, ls, leads):
    """G1 report sections: company_subs_snowball, pennystocks_sweep, gate5_live.
    H1: company_subs_snowball covers the loop snowball (G1) and the background history snowball (snowball.py): companies_from_history,
    subs_read, subs_reused_from_register, posts, keeps, leads, and per subreddit posts/keeps/leads (background: also requests, pages
    and oldest date per kind); background {...} is snowball.py's own summary (budget, seconds, pending, stopped).
    I1: per subreddit also method (full / keyword / ticker_search), comments_read, coverage of the window (reached_window_start,
    pct, oldest_reached), keyword streams and threads read; background adds methods, siblings_found and siblings_read.
    I3: background_per_loop: per loop the background snowball's requests (since the previous loop's last drain), companies done
    (own subreddits complete) and with a first pass, posts handed to that loop, and the judge keeps and leads among them."""
    import sweep, snowball, snowball_venues
    lead_ids = {l.get("id") for l in leads}
    nv_cols = ("substack", "changeorg", "wallstreet_online", "bluesky_filtered")       # I2: new snowball venues
    nv = {c: Counter() for c in nv_cols}
    snow_cos, subs_read, subs_rej, posts, keeps, nleads = set(), set(), set(), 0, 0, 0
    reused = set()
    per_sub = {}

    def ps(sub):
        return per_sub.setdefault((sub or "?").lower(), {"posts": 0, "keeps": 0, "leads": 0, "via": set()})
    sw_keeps, sw_leads, sw_gated = 0, 0, 0
    g5 = Counter()
    g5_failed = {}
    bg_loops, prev_req = [], 0
    for m in ls:
        L = os.path.join(R, f"loop_{m}")
        plan = state.jload(os.path.join(L, "plan.json"), {}) or {}
        sn = {t.upper() for t in plan.get("company_subs_snowball") or []}
        cs = state.jload(os.path.join(L, "collect_stats", "company_subs.json"), {}) or {}
        done = {t.upper() for t in cs.get("snowball_full_done") or []}
        snow_cos |= done
        for t, ss in (cs.get("subs_read") or {}).items():
            if t.upper() in sn:
                subs_read |= {s.lower() for s in ss}
        for t, ss in (cs.get("subs_rejected_collision") or {}).items():
            subs_rej |= {s.lower() for s in ss}
        for t, ss in (cs.get("subs_reused_from_register") or {}).items():
            if t.upper() in sn:
                reused |= {s.lower() for s in ss}
        cand = state.rows_jsonl(os.path.join(L, "candidates.jsonl"))
        coll = {(r["id"], (r.get("ticker_hint") or "").upper()): r.get("collector") for r in cand}
        # H1: background snowball records carry snowball: history|run; loop snowball records are company_subs at snowball_full tickers
        csub = {(r["id"], (r.get("ticker_hint") or "").upper()): ((r.get("subreddit") or ""), "background" if r.get("snowball") else "loop")
                for r in cand if (r.get("collector") == "company_subs" and (r.get("snowball") or (r.get("ticker_hint") or "").upper() in sn))
                or (r.get("collector") == "reddit_ticker_search" and r.get("snowball"))}      # I1: + general-subreddit ticker searches
        snow_ids = set(csub)
        nvk = {(r["id"], (r.get("ticker_hint") or "").upper()): r.get("collector") for r in cand if r.get("collector") in nv_cols}
        for col in nvk.values():
            nv[col]["handed_to_loops"] += 1
        posts += len(snow_ids)
        for k, (sub, via) in csub.items():
            x = ps(sub); x["posts"] += 1; x["via"].add(via)
        judged = state.rows_jsonl(os.path.join(L, "judged_pregrade.jsonl")) or state.rows_jsonl(os.path.join(L, "judged.jsonl"))
        for r in judged:
            k = (r["id"], (r.get("ticker_hint") or "").upper())
            if k in snow_ids:
                keeps += 1; ps(csub[k][0])["keeps"] += 1
        sw_keeps += sum(1 for r in judged if coll.get((r["id"], (r.get("ticker_hint") or "").upper())) == sweep.COLLECTOR)
        for r in judged:
            col = nvk.get((r["id"], (r.get("ticker_hint") or "").upper()))
            if col:
                nv[col]["keeps"] += 1
        gated = state.jload(os.path.join(L, "leads.json"), []) or []
        for l in gated:
            k = (l.get("id"), (l.get("ticker") or "").upper())
            if l.get("id") in lead_ids and k in snow_ids:
                nleads += 1; ps(csub[k][0])["leads"] += 1
        # I3: the background snowball per loop (requests, companies done, posts handed, keeps, leads)
        bgk = {k for k, (sub, via) in csub.items() if via == "background"}
        sbs = (state.jload(os.path.join(L, "collect_stats", "company_subs_snowball.json"), {}) or {}).get("background") or {}
        rq = sbs.get("requests_total")
        bg_loops.append({"loop": m, "requests": (rq - prev_req) if isinstance(rq, int) else None, "requests_total": rq,
                         "companies_done": sbs.get("companies_done"), "companies_first_pass_done": sbs.get("companies_first_pass_done"),
                         "phase_at_prefilter": sbs.get("phase"), "posts_handed": len(bgk),
                         "posts_handed_before_prefilter": sbs.get("posts_handed_this_loop"),
                         "keeps": sum(1 for r in judged if (r["id"], (r.get("ticker_hint") or "").upper()) in bgk),
                         "leads": sum(1 for l in gated if l.get("id") in lead_ids and (l.get("id"), (l.get("ticker") or "").upper()) in bgk)})
        if isinstance(rq, int):
            prev_req = rq
        sw_gated += sum(1 for l in gated if coll.get((l["id"], (l.get("ticker") or "").upper())) == sweep.COLLECTOR)
        for l in gated:
            col = nvk.get((l.get("id"), (l.get("ticker") or "").upper()))
            if col:
                nv[col]["gated_leads"] += 1
                nv[col]["leads"] += 1 if l.get("id") in lead_ids else 0
        sw_leads += sum(1 for l in gated if l.get("id") in lead_ids and coll.get((l["id"], (l.get("ticker") or "").upper())) == sweep.COLLECTOR)
        v5 = (state.jload(os.path.join(L, "stages", "verify_stats.json"), {}) or {}).get("gate5_live") or {}
        for k in ("checked", "failed_contest", "failed_new_13d", "edgar_errors", "requests", "throttled"):
            g5[k] += int(v5.get(k) or 0)
        g5_failed.update(v5.get("failed_tickers") or {})
    swst = state.jload(os.path.join(R, "sweep", "state.json"), {}) or {}
    drained = (state.jload(os.path.join(R, "sweep", "drained.json"), {}) or {}).get("total", 0)
    bgst = state.jload(os.path.join(R, "snowball", "state.json"), {}) or {}
    bg = snowball.summary(bgst) if bgst else {"step": "not run"}
    for sub, x in (bg.get("per_sub") or {}).items():
        y = ps(sub)
        y.update({"ticker": x.get("ticker") or x.get("tickers"), "source": x.get("source"), "requests": x.get("requests"),
                  **{k: x[k] for k in ("submission", "comment") if k in x},
                  # I1: how the subreddit was read (full / keyword / ticker_search), comments read, window coverage, threads read
                  **{k: x[k] for k in ("method", "sibling", "posts_read", "comments_read", "est_comments_in_window", "coverage", "complete",
                                       "keywords", "threads_read", "threads_with_3plus_hits", "searches") if k in x}})
        y["posts_collected"] = x.get("posts")
        y["via"].add("background")
    subs_read |= {s.lower() for s in (bg.get("per_sub") or {})}
    reused |= {s.lower() for c in (bgst.get("companies") or {}).values() for s, ss in (c.get("subs") or {}).items()
               if ss.get("check_reused") and ss.get("status") not in ("rejected", "retired")}
    subs_rej |= {s.lower() for c in (bgst.get("companies") or {}).values() for s, ss in (c.get("subs") or {}).items() if ss.get("status") in ("rejected", "retired")}
    snow_cos |= {t for t, c in (bgst.get("companies") or {}).items() if c.get("status") in ("done", "partial", "no_subs", "reading", "first_pass", "subs_done",
                                                                                         "reading_ticker_search")}
    vst = state.jload(os.path.join(R, "venues", "state.json"), {}) or {}
    vbg = snowball_venues.summary(vst) if vst else {"step": "not run"}
    per_venue = {}
    for v, col in (("substack", "substack"), ("changeorg", "changeorg"), ("wallstreet_online", "wallstreet_online"), ("bluesky", "bluesky_filtered")):
        x = (vbg.get("per_venue") or {}).get(v) or {}
        per_venue[col] = {"requests": x.get("requests", 0), "posts": x.get("posts", 0), "handed_to_loops": nv[col]["handed_to_loops"],
                          "keeps": nv[col]["keeps"], "gated_leads": nv[col]["gated_leads"], "leads": nv[col]["leads"],
                          "companies": x.get("companies", 0), "blocked": x.get("blocked", 0), "robots_disallowed": x.get("robots_disallowed", 0)}
    per_sub_out = {s: {**{k: v for k, v in x.items() if k != "via"}, "via": sorted(x["via"])}
                   for s, x in sorted(per_sub.items(), key=lambda kv: (-kv[1]["leads"], -kv[1]["keeps"], -kv[1]["posts"]))}
    return {
        "company_subs_snowball": {"companies": len(snow_cos), "companies_from_history": bg.get("companies_from_history", 0),
                                  "companies_from_run_background": bg.get("companies_from_run", 0),
                                  "history_companies_not_in_universe": bg.get("skipped_not_in_universe", 0),
                                  "subs_read": len(subs_read), "subs_reused_from_register": len(reused),
                                  "discovery_reused_from_register": bg.get("discovery_reused_from_register", 0),
                                  "subs_rejected_collision": len(subs_rej),
                                  "rejected_examples": sorted(subs_rej)[:20], "posts": posts, "keeps": keeps, "leads": nleads,
                                  "per_subreddit": per_sub_out,
                                  "background_per_loop": bg_loops,
                                  "background": {k: v for k, v in bg.items() if k != "per_sub"}},
        "pennystocks_sweep": ({**sweep.summary(swst), "items": swst.get("items_read"), "handed_to_loops": drained, "judge_keeps": sw_keeps,
                               "gated_leads": sw_gated, "leads": sw_leads} if swst else {"step": "not run"}),
        "gate5_live": {**dict(g5), "failed_tickers": g5_failed, "note": "live SEC EDGAR check behind the activism snapshot; checked counts per loop"},
        "snowball_venues": {"per_venue": per_venue, "background": {k: v for k, v in vbg.items() if k != "per_venue"}},
    }


if __name__ == "__main__":
    main()
