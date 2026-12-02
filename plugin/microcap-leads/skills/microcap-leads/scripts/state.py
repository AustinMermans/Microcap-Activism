"""State graph of a run (V2): two state files and the code steps of each loop. The orchestrator (main session) only dispatches
agents and reads these one-line outputs; code does every fact.

  init     python state.py init --run RUN [--slice 0/1] [--target 100]
                                 [--model MODEL] [--effort EFFORT]
                                 [--days 90] [--activism LIST] [--non-us LIST] [--exclude-authors f] [--exclude-ids f] [--max-companies 0]
           Live universe (yfinance screener, cap <= $300M, U.S. exchanges) minus activist and non-U.S. companies (shipped snapshots by
           default) -> RUN/universe.json, RUN/companies.json, RUN/sites.json, RUN/run.json (start time, budgets, target).
  pick     python state.py pick --run RUN
           Next loop's batch -> RUN/loop_<n>/plan.json: per site the companies to pull, pages, a request budget, and per collector
           family a deadline and a mode (agent or code).
           Loop 1 (seed): StockTwits scans one page across up to 250 unseen companies, then two more pages for up to 50 issuers
           selected from current-run first-page cues; --no-stocktwits-scout restores the earlier three-page plan. Reddit, iHub,
           Stockhouse and TradingView run concurrently. Bluesky is not used for seeds. The judge's StockTwits cap remains 150 posts.
           Loop 2+ with any judge keep (snowball, V3): every company that produced a lead (2+ leads first) gets deep pulls on every site
           that is not retired: StockTwits read back to the 90-day window, up to 25 pages in all per company (plan pages_by_ticker;
           streams whose cursor already reached the window are left out), iHub board pages, Stockhouse, TradingView, Bluesky, company
           subreddits, Reddit when up; then the companies with judge keeps; unseen companies take at most 10 percent of a site's slots.
           iHub and Stockhouse are skipped for the rest of the run once a loop's block rate exceeds 60 percent (state.py update).
           Prints the families to dispatch, which of them run in code (the reddit family always, unless a Reddit site is active),
           and a token estimate for the loop. Reports a stop when no permitted source work remains.
  prefilter python state.py prefilter --run RUN [--loop N] [--tier0-min 120] [--chunk-size 600]
                                     [--rank-keep 0.35] [--rank-min 150] [--rank-max 700] [--rank-max-first 420] [--no-rank]
           Merges the loop's cand_<site>.jsonl, then the free screen + cheap code filter (search.screen_and_chunk), then the free ranker
           (ranker.py, data/tier0_ranker.joblib): keeps the top --rank-keep share of the shortlist, never fewer than --rank-min posts
           and never more than --rank-max (--rank-max-first in loop 1); the dropped tail's count and score range go to
           LOOP/stages/ranker.json (log LOOP/ranker_dropped.jsonl). Then tier-0 chunks as before. Novelty: authors delivered in earlier
           loops and post ids collected in earlier loops are excluded. With at most --tier0-min posts the cheap tier is skipped by
           code (keep-all tier-0 verdicts; marker .tier0_skipped) and the next step is staged.py tier1. Prints a judging token estimate.
  O0 (OSINT base): init also loads the DELIVERY HISTORY (--history, default ./microcap-leads-history.jsonl beside RUN; people already
           delivered are excluded unless --include-history-repeats) and the SOURCE REGISTER (--sources, default ./microcap-leads-sources.json;
           seeded from data/subreddit_seed.json when missing). pick takes the market subreddits and their pages from the register
           (registry.allocate: Thompson sampling, 20 percent exploration); prefilter drops history people's posts (stages/history_exclusion.json);
           update writes per-sub-site outcomes to RUN/sites.json and the register. See registry.py.
  O2 (event pivot): after init, events.py scan --run RUN reads SEC EDGAR filings of the last 30 days for the universe companies
           (offerings, reverse splits, pay and share-authorization proxies, restatements, going-concern doubt, deficiency notices) ->
           RUN/events.json. pick refuses loop 1 until that file exists (init --no-events turns the step off); every loop's fresh
           companies are taken event companies first (strongest event score first) on every per-company site; plan.json lists
           event_companies. update counts judge keeps and leads at event companies into the register's pivot:sec_events entry.
  G1:      pick adds the TICKER-SUBREDDIT SNOWBALL (plan company_subs.snowball_full, plan company_subs_snowball): from loop 2 on, every
           company with a judge keep or a lead, and every SEC event company with StockTwits activity, has its ticker and company
           subreddits read over the whole window once per run, regardless of the general pick (which then fills at most 5 slots);
           subreddits that fail the collision check are retired in the register by update. prefilter first drains the r/pennystocks
           date sweep's matches (sweep.py) into LOOP/cand_pennystocks_sweep.jsonl.
  H1:      pick starts (and in later loops restarts, while incomplete) two background steps itself: sweep.py (r/pennystocks and
           r/smallcapstocks posts and comments paged back to the window start) and snowball.py (ticker and company subreddits of every
           company with a delivered lead in the delivery history, plus this run's keep/lead companies, 600 s budget of its own);
           companies the background snowball reads are left out of the loop's snowball_full. prefilter drains both
           (LOOP/cand_company_subs_snowball.jsonl); update adds the snowball's per-subreddit requests to the register, under its lock.
  I2:      a third background step, snowball_venues.py (Substack, wallstreet-online.de, filtered Bluesky per company after its Reddit
           work; change.org petitions), 600 s budget of its own; prefilter drains it (LOOP/cand_snowball_venues.jsonl); pick prints
           changeorg_queries (web searches for the orchestrator, answered with snowball_venues.py changeorg-add).
  I3:      Reddit throughput and priority: one Arctic Shift stream at 1.5 s (adaptive slow-down on 429 / timeout answers); the
           background snowball reads companies by past yield, first passes of 40 requests per subreddit, the
           rest afterwards, its ticker searches last; sweep.py waits while the snowball reads company subreddits. The snowball hands
           its records to the open loop as they arrive; prefilter marks LOOP/.prefilter_started first, so no hand-off lands after
           the loop's candidates were assembled, and prints the snowball's live counters (requests, companies done, handed).
  update   python state.py update --run RUN [--loop N]
           After run_round.py finish and independent qualification QA on the loop: updates companies.json (stage unseen/probed/active/done/parked, hits, accepted leads, posts,
           searches per site) and sites.json (searches, posts, keeps, leads, yield, block rate, state candidate/trial/active/cooling/retired).
  note     python state.py note --run RUN --role judge-1-0 --tokens 41000 [--seconds 95] [--loop N]
                                 [--model ACTUAL_AGENT_MODEL] [--effort ACTUAL_AGENT_EFFORT]
           Records one subagent's usage (from its task notification) in RUN/agents.jsonl with its loop (default: the loop number in the
           role, else the latest loop), for planning and reporting.
  status   python state.py status --run RUN [--weekly-quota-exhausted]
           Runs final.py over every loop (one lead per person, ranked, site shares) and prints delivered, sites, non-StockTwits share,
           elapsed seconds, noted tokens per loop and the projected tokens per lead when agent usage was reported, and stop: true/false with the reason:
             target met (requested number of independently QA-accepted new people across at least two sites);
             weekly quota exhausted (record this flag only when the host confirms its weekly model limit);
             no permitted source work remains, or an explicitly supplied run limit is reached.
           The source-yield checkpoint reports when to try a different source.
"""
import argparse, glob, hashlib, json, math, os, random, re, subprocess, sys, time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import search  # noqa: E402  (activist_tickers, non_us_tickers, screen_and_chunk, prepare, run)
import registry  # noqa: E402  (O0: delivery history and source register)
import person_packets  # noqa: E402  (lossless shadow index for person-first review)

ENV = {**os.environ, "PYTHONWARNINGS": "ignore", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}

# site -> collector family, record venue, cost model (seconds per company for a broad pass), pages (broad, deep)
SITES = {
    "stocktwits":     {"family": "stocktwits", "venue": "stocktwits", "sec": 1.6, "pages": 3, "deep": 12},
    "reddit_archive": {"family": "reddit", "venue": "reddit_archive", "sec": None, "pages": 40, "deep": 40},
    "company_subs":   {"family": "reddit", "venue": "reddit_archive", "sec": 10.0, "pages": 6, "deep": 9, "snowball_only": True},
    # V2: iHub and Stockhouse are paced at >= 2 s per request (boards.MIN_INTERVAL), so a company costs more seconds there
    "ihub":           {"family": "boards", "venue": "ihub", "sec": 6.5, "pages": 2, "deep": 8},
    "stockhouse":     {"family": "boards", "venue": "stockhouse", "sec": 3.0, "pages": 1, "deep": 1},
    "tradingview":    {"family": "boards", "venue": "tradingview", "sec": 2.5, "pages": 2, "deep": 8},
    # V2: Bluesky only in snowball loops, only for companies with a lead or a judge keep
    "bluesky":        {"family": "boards", "venue": "bluesky", "sec": 1.0, "pages": 1, "deep": 1, "snowball_deep_only": True},
}
PER_COMPANY = [s for s, v in SITES.items() if v["sec"]]
ST_COLLECT_REQUESTS = 600      # StockTwits allows about 800 requests an hour; the rest is left for the gates' live re-fetch
EXPLORE = 0.2
SNOW_UNSEEN = 0.8              # V6: loop 2+ mostly fresh companies
SNOW_ST_PAGES = 12             # V6: dense companies (2+ leads) get their StockTwits stream read up to 12 pages in all
BLOCK_SKIP = {"ihub": 0.6, "stockhouse": 0.6}   # V3: skip these for the rest of the run once a loop's block rate exceeds this
BLOCK_SKIP_MIN_REQUESTS = {"ihub": 5, "stockhouse": 2}  # stockhouse circuit probes twice, then stops
STAGES = ("unseen", "probed", "active", "done", "parked")
CODE_FAMILIES = ("reddit",)    # collected in code (autocollect) unless one of the family's sites is active

# Default token estimates for planning when measured counts are unavailable.
SUBAGENT_FIXED = 30000
COLLECTOR_TOKENS = 31000
PREJUDGE_PER_POST, JUDGE_PER_POST, GRADER_TOKENS = 135, 230, 45000
PREJUDGE_CHUNK, JUDGE_CHUNK = 600, 150
T0_KEEP_AFTER_RANK = 0.45      # tier-0 keep rate on the ranked top part
ORCH_LOOP_TOKENS = 40000       # the main session's own tokens per loop (not noted by state.py note)
REDDIT_PAGE_BUDGET = 400       # Max market-subreddit pages per loop when this source has demonstrated qualified-lead yield.
REDDIT_EXPLORATION_PAGES = 20
REDDIT_PAGES_PER_LEAD = 80     # Expand only from independent-QA-accepted people in the source register.


def reddit_page_budget(reg):
    """Keep low-yield generic Reddit exploratory; scale up if it actually produces qualified people."""
    leads = sum(max(0, int(e.get("leads") or 0)) for e in registry.market_subs(reg))
    return min(REDDIT_PAGE_BUDGET, REDDIT_EXPLORATION_PAGES + REDDIT_PAGES_PER_LEAD * leads)


def judge_tokens(shortlist):
    """Estimated tokens for prejudge + judge + grader on a shortlist of this size (after the ranker cut)."""
    if shortlist <= 0:
        return 0
    t0 = math.ceil(shortlist / PREJUDGE_CHUNK) * SUBAGENT_FIXED + shortlist * PREJUDGE_PER_POST
    keeps = int(shortlist * T0_KEEP_AFTER_RANK)
    t1 = math.ceil(keeps / JUDGE_CHUNK) * SUBAGENT_FIXED + keeps * JUDGE_PER_POST if keeps else 0
    return t0 + t1 + (GRADER_TOKENS if keeps else 0)


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def jsave(p, obj):
    tmp = p + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def rows_jsonl(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if os.path.exists(p) else []


def loops(R):
    return sorted(int(os.path.basename(d)[5:]) for d in glob.glob(os.path.join(R, "loop_*")) if os.path.basename(d)[5:].isdigit())


def accepted_authors_before(R, loop_number):
    """Exclude only people already accepted by independent QA in earlier loops."""
    authors = set()
    for m in loops(R):
        if m >= loop_number:
            continue
        for lead in jload(os.path.join(R, f"loop_{m}", "qualified_leads.json"), []) or []:
            if lead.get("author"):
                authors.add(lead["author"].lower())
    return authors


def tokens_used(R):
    return sum(int(x.get("tokens") or 0) for x in rows_jsonl(os.path.join(R, "agents.jsonl")))


ROLE_LOOP = re.compile(r"(?:collect-[a-z_]+|prejudge|judge|grade)-(\d+)")
QUOTA_STOP_FILE = "weekly_quota_exhausted.json"


def loop_of_role(role):
    m = ROLE_LOOP.search(role or "")
    return int(m.group(1)) if m else None


def tokens_by_loop(R):
    out = Counter()
    for x in rows_jsonl(os.path.join(R, "agents.jsonl")):
        n = x.get("loop") or loop_of_role(x.get("role")) or 0
        out[int(n)] += int(x.get("tokens") or 0)
    return dict(out)


def token_ceiling(cfg):
    return int(cfg.get("token_ceiling") or cfg.get("token_budget") or 0)


def time_remaining(cfg):
    budget = cfg.get("time_budget_s")
    return budget - (time.time() - cfg["started"]) if budget else None


def weekly_quota_exhausted(R):
    return os.path.isfile(os.path.join(R, QUOTA_STOP_FILE))


def met_target(cfg, fin):
    return fin.get("delivered", 0) >= cfg["target"] and len(fin.get("sites") or {}) >= 2


# ---------------------------------------------------------------- init
def init(a):
    R = os.path.abspath(a.run)
    if a.activism == "none":
        raise SystemExit("gate 5 (no existing activist) cannot be skipped: pass an activism list or leave --activism out for the plugin's snapshot")
    os.makedirs(R, exist_ok=True)
    t0 = time.time()
    uni = os.path.join(R, "universe.json")
    search.run("leads-universe/scripts/universe.py", "--out", uni, "--slice", a.slice)
    doc = json.load(open(uni, encoding="utf-8"))
    act, act_src = search.activist_tickers(a.activism)
    nus, nus_src = search.non_us_tickers(a.non_us)
    n0 = len(doc["rows"])
    rows = [r for r in doc["rows"] if r["ticker"].upper() not in act and r["ticker"].upper() not in nus]
    if a.max_companies:
        rows = rows[: a.max_companies]
    doc.update({"rows": rows, "dropped_activism": sum(1 for r in doc["rows"] if r["ticker"].upper() in act), "activism_list": act_src,
                "dropped_non_us": sum(1 for r in doc["rows"] if r["ticker"].upper() in nus and r["ticker"].upper() not in act), "non_us_list": nus_src})
    json.dump(doc, open(uni, "w", encoding="utf-8"), indent=1)
    salt = datetime.now(timezone.utc).strftime("%Y%m%d")
    comps = {}
    for r in rows:
        t = r["ticker"].upper()
        comps[t] = {"ticker": t, "name": r["name"], "cap": r.get("market_cap_usd"), "cap_asof": r.get("market_cap_asof"), "cap_source": r.get("market_cap_source"),
                    "exchange": r.get("exchange"), "stage": "unseen", "hits": 0, "leads": 0, "posts": 0, "searches": {}, "pages": {},
                    "prior": int(hashlib.md5((salt + t).encode()).hexdigest()[:8], 16) / 16 ** 8, "last_loop": 0}
    jsave(os.path.join(R, "companies.json"), comps)
    # O0: delivery history and source register, beside the run folder by default (the working folder), so later runs learn
    base = Path(R).parent
    packaged_run = Path(R).name == "engine" and base.parent.name == "runs"
    if packaged_run:
        base = base.parent.parent
    hist = os.path.abspath(a.history) if a.history else os.path.join(base, registry.HISTORY_DEFAULT)
    srcp = os.path.abspath(a.sources) if a.sources else os.path.join(base, registry.SOURCES_DEFAULT)
    if packaged_run and os.path.abspath(hist) == str(base / registry.HISTORY_DEFAULT):
        registry.import_run_histories(base / "runs", hist)
    hrows, hkeys = registry.load_history(hist)
    open(os.path.join(R, "history_persons.txt"), "w", encoding="utf-8").write("\n".join(sorted(hkeys)) + ("\n" if hkeys else ""))
    with registry.locked(srcp):
        seed = srcp
        if packaged_run and srcp == str(base / registry.SOURCES_DEFAULT) and not os.path.exists(srcp):
            legacy = list((base / "runs").glob("*/" + registry.SOURCES_DEFAULT))
            if legacy:
                seed = str(max(legacy, key=lambda path: (path.stat().st_mtime_ns, str(path))))
        reg, reg_new = registry.load_register(seed, a.probe or None)
        registry.save_register(srcp, reg)
    sites = {s: {"site": s, "kind": "site", "venue": v["venue"], "family": v["family"], "searches": 0, "posts": 0, "keeps": 0, "leads": 0, "yield": 0.0,
                 "state": registry.site_state_for_run(reg["sources"].get(s, {})), "dry_loops": 0, "requests": 0, "blocked": 0, "history": [],
                 "register": {k: reg["sources"].get(s, {}).get(k) for k in ("state", "requests", "leads", "yield", "access_rating", "runs")}} for s, v in SITES.items()}
    # O0: sites.json is also the run's sub-site register (each subreddit; company streams and boards stay implicit per company)
    for k, e in reg["sources"].items():
        if e["kind"] == "subsite":
            sites[k] = {"site": e["site"], "kind": "subsite", "name": e["name"], "origin": e["origin"], "first_seen": e["first_seen"],
                        "state": e["state"], "requests": 0, "rate_limited": 0, "blocked": 0, "posts": 0, "keeps": 0, "leads": 0, "yield": 0.0,
                        "access": dict(e["access"]), "history": [],
                        "register": {x: e[x] for x in ("state", "requests", "keeps", "leads", "yield", "access_rating", "runs")}}
    jsave(os.path.join(R, "sites.json"), sites)
    cfg = {"started": t0, "started_iso": datetime.now(timezone.utc).isoformat(timespec="seconds"), "target": a.target, "time_budget_s": a.time_budget,
           "model": a.model or None, "effort": a.effort or None,
           "token_budget": a.token_ceiling, "token_ceiling": a.token_ceiling, "tpl_stop": a.tpl_stop, "days": a.days, "slice": a.slice, "activism": a.activism or "", "non_us": a.non_us or "",
           "exclude_authors": os.path.abspath(a.exclude_authors) if a.exclude_authors else "", "exclude_ids": os.path.abspath(a.exclude_ids) if a.exclude_ids else "",
           "max_loops": a.max_loops, "st_requests_used": 0,
           "run_id": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + hashlib.md5(R.encode()).hexdigest()[:6],
           "history": hist, "history_people_at_start": len(hkeys), "include_history_repeats": bool(a.include_history_repeats),
           "sources": srcp, "sources_created": reg_new, "events": not a.no_events,
           "qualification_qa_required": True, "qualification_qa_rubric": "holder-and-independent-grievance-v6"}
    jsave(os.path.join(R, "run.json"), cfg)
    print(json.dumps({"run": R, "screened": n0, "companies": len(comps), "model": cfg["model"], "effort": cfg["effort"],
                      "dropped_activism": doc["dropped_activism"], "dropped_non_us": doc["dropped_non_us"],
                      "history": hist, "history_people": len(hkeys), "history_excluded": not a.include_history_repeats,
                      "sources": srcp, "sources_created": reg_new, "subsites": sum(1 for x in sites.values() if x.get("kind") == "subsite"),
                      "seconds": round(time.time() - t0, 1),
                      "next": (f"events.py scan --run {R} (EVENTS step), then " if not a.no_events else "") + f"state.py pick --run {R} (it starts the sweep and the subreddit snowball in the background itself)"}))


# ---------------------------------------------------------------- pick
def last_final(R):
    return jload(os.path.join(R, "stages", "final.json"), {}) or {}


def pick(a):
    R = os.path.abspath(a.run)
    cfg, comps, sites = jload(os.path.join(R, "run.json")), jload(os.path.join(R, "companies.json")), jload(os.path.join(R, "sites.json"))
    left = time_remaining(cfg)
    if weekly_quota_exhausted(R):
        status(a)
        return
    previous = jload(os.path.join(R, "status.json"), {}) or {}
    if previous.get("stop"):
        print(json.dumps(previous))
        return
    done = loops(R)
    n = (done[-1] + 1) if done else 1
    stocktwits_scout = bool(a.stocktwits_scout and n == 1)
    if done and not os.path.exists(os.path.join(R, f"loop_{done[-1]}", "stages", "state_update.json")):
        raise SystemExit(f"loop_{done[-1]} is not finished: run its judging, run_round.py finish and state.py update first")
    # O2: the EVENTS step (events.py scan) runs before loop 1, so loop 1 can search the companies with fresh SEC events first
    ev_path = os.path.join(R, "events.json")
    if n == 1 and cfg.get("events", True) and not os.path.exists(ev_path):
        raise SystemExit(f"EVENTS step missing: run events.py scan --run {R} first (state.py init --no-events turns it off)")
    evmap = (jload(ev_path, {}) or {}).get("events") or {}
    ev_score = lambda t: (evmap.get(t) or {}).get("score", 0.0)
    reserve = 420 if n == 1 else 360       # judging + grader + gates after collection
    fin = last_final(R) if previous.get("loops") == len(done) else final(R) if done else {}
    if met_target(cfg, fin) or (left is not None and left < reserve + 120) or (cfg.get("max_loops") and n > cfg["max_loops"]):
        status(a)
        return
    collect_s = 300 if n == 1 else 240
    if left is not None:
        collect_s = min(collect_s, int(left - reserve))
    optional_ceiling = token_ceiling(cfg)
    non_st = fin.get("non_stocktwits_share")
    boost_non_st = n > 1 and (non_st is None or non_st < 0.2)
    now = time.time()
    rng = random.Random(f"{cfg['started_iso']}-{n}")
    L = os.path.join(R, f"loop_{n}")

    # V6: the snowball is kept only for dense companies (2+ leads); other lead and hit companies are not re-read
    snow = sorted([c for c in comps.values() if c["leads"] >= 2 and c["stage"] != "parked"],
                  key=lambda c: (-c["leads"], -c["hits"], c["prior"]))
    lead_cos = [c for c in snow if c["leads"] > 0]
    snowball_loop = n > 1 and bool(snow)
    activity = lambda c: c["posts"]

    plan_sites = {}
    for s, v in SITES.items():
        st = sites[s]
        if st["state"] == "retired":
            continue
        if v.get("snowball_deep_only") and not snowball_loop:
            continue           # V2: Bluesky is not used for seeds
        if v["sec"] is None:   # whole market subreddits, matched to the universe locally
            # O0: subreddits and pages from the source register (Thompson sampling + 20 percent exploration; registry.allocate)
            reg, _ = registry.load_register(cfg.get("sources") or os.path.join(os.path.dirname(R), registry.SOURCES_DEFAULT))
            page_budget = reddit_page_budget(reg)
            pbs, explore_subs, samples = registry.allocate(reg, page_budget, f"{cfg.get('run_id') or cfg['started_iso']}-{n}")
            if pbs:
                plan_sites[s] = {"family": v["family"], "pages": v["pages"], "subs": list(pbs), "pages_by_sub": pbs, "explore_subs": explore_subs,
                             "allocation": registry.METHOD, "samples": samples, "page_budget": page_budget,
                             "tickers": [], "deep": [], "max_requests": 0}
            continue
        weight = {"candidate": 1.0, "trial": 1.0, "active": 1.0 + min(1.0, st["yield"] * 5), "cooling": 0.3}[st["state"]]
        if boost_non_st and s != "stocktwits":
            weight *= 1.5
        k = int(collect_s * 0.6 / v["sec"] * weight)
        if s == "stocktwits":
            st_left = max(0, ST_COLLECT_REQUESTS - cfg.get("st_requests_used", 0))
            k = min(k, int(min(st_left, 350) / v["pages"]))
            if stocktwits_scout:
                # Experimental two-pass scan: up to 250 issuers get one page,
                # then up to 50 current-signal issuers get two more pages.
                k = min(250, int(collect_s * 0.6 / 0.65), max(0, st_left - 100))
        if st["state"] == "candidate" and v.get("trial_cap"):
            k = min(k, v["trial_cap"])
        if k <= 0:
            continue
        max_reads = 1 if v["deep"] == 1 else 3        # Stockhouse and Bluesky have no deeper public pages: one read per company
        # V2: every lead company goes deep on every site, however often it was read (the tools resume from the run's cursors and
        # stop at once, without a request, when the window start was already reached); sites with no deeper public pages
        # (Stockhouse, Bluesky) read a company once per run. Hit-only companies keep the read cap.
        lead_deep = [c["ticker"] for c in snow if c["leads"] > 0 and (max_reads > 1 or c["searches"].get(s, 0) < 1)]
        hit_deep = [c["ticker"] for c in snow if c["leads"] == 0 and c["searches"].get(s, 0) < max_reads]
        deep = lead_deep + hit_deep[:max(0, max(1, k // 2) - len(lead_deep))]
        pages_by = {}
        if s == "stocktwits" and deep:
            if snowball_loop:
                # V3: lead companies (2+ leads first: snow is sorted by leads) get their stream read back to the window, up to
                # SNOW_ST_PAGES pages in all; a stream whose cursor already reached the window start costs nothing and is left out.
                # Hit-only companies follow at the usual deep pages while the loop's allowance lasts; unseen ones keep a small share.
                ended = {t for t, x in ((jload(os.path.join(R, "cursors", "stocktwits.json"), {}) or {}).get("maxid") or {}).items() if x == "end"}
                allow = st_left - int(k * SNOW_UNSEEN) * v["pages"]
                used, keep_deep = 0, []
                for t in deep:
                    if t in ended:
                        continue
                    pg = max(0, SNOW_ST_PAGES - comps[t]["pages"].get(s, 0)) if t in lead_deep else v["deep"]
                    if pg <= 0 or used + pg > allow:
                        continue
                    pages_by[t] = pg; used += pg; keep_deep.append(t)
                deep = keep_deep
            else:
                # keep the deep pulls inside the loop's StockTwits allowance: drop the weakest hit-only companies first
                deep = deep[:int(min(st_left, 350) // v["deep"])]
        pool = [c for c in comps.values() if c["searches"].get(s, 0) == 0 and c["stage"] not in ("parked", "done") and c["ticker"] not in deep]
        if v.get("snowball_only"):
            pool = [c for c in pool if c["posts"] >= 20]
        rest = max(0, k - len(deep))
        if snowball_loop:
            rest = min(rest, int(k * SNOW_UNSEEN))     # V2: snowball first; a smaller set of unseen companies
        if v.get("snowball_deep_only"):
            rest = 0
        n_explore = int(round(EXPLORE * rest))
        # O2: companies with fresh SEC events first (strongest event score first), then the usual order
        exploit = sorted(pool, key=lambda c: (-ev_score(c["ticker"]), -(c["hits"] > 0), -activity(c), c["prior"]))[: rest - n_explore]
        others = [c for c in pool if c not in exploit]
        explore = rng.sample(others, min(n_explore, len(others)))
        tick = deep + [c["ticker"] for c in exploit] + [c["ticker"] for c in explore]
        if not tick:
            continue
        mr = 0      # request budget per loop: StockTwits only (hourly API allowance); other venues are paced and time-capped
        if s == "stocktwits":
            deep_req = sum(pages_by.get(t, v["deep"]) for t in deep)
            mr = min(max(0, ST_COLLECT_REQUESTS - cfg.get("st_requests_used", 0)), deep_req + (len(tick) - len(deep)) * v["pages"] + 40)
            if stocktwits_scout:
                mr = min(st_left, 350, len(tick) + 2 * 50)
        if s == "company_subs":    # O0: company subreddits the register retired (name collisions, no keeps) are not read again
            reg, _ = registry.load_register(cfg.get("sources") or os.path.join(os.path.dirname(R), registry.SOURCES_DEFAULT))
            skip_subs = sorted(e["name"] for e in reg["sources"].values() if e["kind"] == "subsite" and e["site"] == "company_subs" and e["state"] == "retired")
        else:
            skip_subs = []
        plan_sites[s] = {"family": v["family"], "pages": v["pages"], "deep_pages": v["deep"], "tickers": tick, "deep": deep,
                         **({"skip_subs": skip_subs} if skip_subs else {}),
                         **({"pages_by_ticker": pages_by} if pages_by else {}),
                         "lead_companies": [t for t in deep if t in lead_deep], "unseen": len(tick) - len(deep),
                         "explore": [c["ticker"] for c in explore], "max_requests": mr, "state": st["state"],
                         "event_companies": [t for t in tick if t in evmap]}
    # G1: TICKER-SUBREDDIT SNOWBALL. Every company with a judge keep or a lead, and every SEC event company with StockTwits activity,
    # gets its ticker and company subreddits (r/<TICKER>, r/<TICKER>stock(s), r/<Name>; name collisions rejected by the collision
    # check) read over the whole 90-day window in the next loop, regardless of the general pick. Once per company per run (cursor full_done).
    snow_subs = []
    if n > 1:
        full_done = set(((jload(os.path.join(R, "cursors", "company_subs.json"), {}) or {}).get("full_done") or {}))
        # H1: companies the background snowball (snowball.py) has read or is reading are not read again in the loop
        full_done |= {t for t, c in ((jload(os.path.join(R, "snowball", "state.json"), {}) or {}).get("companies") or {}).items()
                      if c.get("status") in ("reading", "done", "partial", "no_subs", "first_pass", "subs_done", "reading_ticker_search")}
        cands = [c for c in comps.values() if c["ticker"] not in full_done and (
            c["hits"] > 0 or c["leads"] > 0 or (c["ticker"] in evmap and c["searches"].get("stocktwits") and c["posts"] > 0))]
        snow_subs = [c["ticker"] for c in sorted(cands, key=lambda c: (-c["leads"], -c["hits"], -ev_score(c["ticker"]), c["prior"]))]
    if snow_subs:
        v = SITES["company_subs"]
        p = plan_sites.get("company_subs")
        if p is None:
            reg, _ = registry.load_register(cfg.get("sources") or os.path.join(os.path.dirname(R), registry.SOURCES_DEFAULT))
            skip_subs = sorted(e["name"] for e in reg["sources"].values() if e["kind"] == "subsite" and e["site"] == "company_subs" and e["state"] == "retired")
            p = {"family": v["family"], "pages": v["pages"], "deep_pages": v["deep"], "tickers": [], "deep": [], **({"skip_subs": skip_subs} if skip_subs else {}),
                 "lead_companies": [], "unseen": 0, "explore": [], "max_requests": 0, "state": sites["company_subs"]["state"], "event_companies": []}
        general = [t for t in p["tickers"] if t not in snow_subs]
        p["tickers"] = snow_subs + general[:max(0, 5 - len(snow_subs))]      # the snowball replaces most of the general pick (collisions)
        p["deep"] = [t for t in p["tickers"] if t in snow_subs or t in p["deep"]]
        p["snowball_full"] = snow_subs
        p["event_companies"] = [t for t in p["tickers"] if t in evmap]
        plan_sites["company_subs"] = p
    fams = defaultdict(list)
    for s, p in plan_sites.items():
        fams[p["family"]].append(s)
    # V2: a family runs in code (no agent) when its deep-pull judgement adds little: the reddit family, unless a Reddit site is active
    fmode = {f: ("code" if f in CODE_FAMILIES and not any(sites[s]["state"] == "active" for s in ss) else "agent") for f, ss in fams.items()}
    if stocktwits_scout and "stocktwits" in fmode:
        fmode["stocktwits"] = "code"
    # cost discipline: each collector agent costs ~COLLECTOR_TOKENS; judging needs ~4 agents a loop
    mode = "agents"
    if optional_ceiling:
        tok_left = optional_ceiling - tokens_used(R)
        agents_affordable = max(0, tok_left - 4 * (SUBAGENT_FIXED + 15000)) // (COLLECTOR_TOKENS + 12000)
        if agents_affordable < sum(m == "agent" for m in fmode.values()):
            mode = "code"
    if mode == "code":
        fmode = {f: "code" for f in fmode}
    families = {f: {"sites": ss, "deadline": now + collect_s, "mode": fmode[f]} for f, ss in fams.items()}
    agent_f = [f for f, m in fmode.items() if m == "agent"]
    code_f = [f for f, m in fmode.items() if m == "code"]
    rank_max = 150
    est = len(agent_f) * COLLECTOR_TOKENS + judge_tokens(rank_max)
    # V3: from loop 2 on, the estimate is also taken from the real tokens noted for the last loop plus the orchestrator allowance
    by_loop = tokens_by_loop(R)
    last_real = (by_loop.get(done[-1], 0) + ORCH_LOOP_TOKENS) if done and by_loop.get(done[-1]) else None
    plan = {"loop": n, "created": now, "collect_seconds": collect_s, "deadline": now + collect_s, "families": families, "sites": plan_sites,
            "stocktwits_scout": stocktwits_scout,
            "mode": mode, "snowball_loop": snowball_loop, "boost_non_stocktwits": boost_non_st, "snowball_companies": [c["ticker"] for c in snow][:40],
            "lead_companies": [c["ticker"] for c in lead_cos], "token_estimate_max": est, "last_loop_real_tokens_plus_orch": last_real,
            "event_companies": sorted({t for p in plan_sites.values() for t in p.get("event_companies") or []}, key=lambda t: -ev_score(t)),
            "events_scanned": os.path.exists(ev_path), "company_subs_snowball": snow_subs}
    if families:
        search.prepare(L)
        jsave(os.path.join(L, "plan.json"), plan)
    bg = ensure_background(R, cfg)
    try:                                # I2: change.org web searches the new-venue step asks the orchestrator to run
        import snowball_venues
        co_q = snowball_venues.pending_queries(R)[:5]
    except Exception:
        co_q = []
    if not families:
        if not co_q and not any(s in {"started", "resumed", "running"} for s in bg.values()):
            status(a, no_sources=True)
            return
        search.prepare(L)
        jsave(os.path.join(L, "plan.json"), plan)
    nxt = []
    if agent_f:
        nxt.append(f"one leads-collect-agent subagent (model haiku) per agent family {agent_f}, in parallel")
    if code_f:
        nxt.append(f"collect in code, in the same message (Bash, run in background is fine): python \"{os.path.join(SK, 'leads-collect-agent', 'scripts', 'autocollect.py')}\" --loop \"{L}\" --family "
                   + ("all" if not agent_f else ",".join(code_f)) + " --share 1.0")
    print(json.dumps({"loop": n, "loop_dir": L, "collect_seconds": collect_s, "mode": mode, "snowball_loop": snowball_loop,
                      "families": {f: ss for f, ss in fams.items()}, "agent_families": agent_f, "code_families": code_f,
                      "companies_per_site": {s: len(p["tickers"]) for s, p in plan_sites.items() if p["tickers"]},
                      "reddit_pages_by_sub": (plan_sites.get("reddit_archive") or {}).get("pages_by_sub"),
                      "reddit_explore_subs": (plan_sites.get("reddit_archive") or {}).get("explore_subs"),
                      "lead_companies": len(lead_cos), "snowball": len(snow), "company_subs_snowball": len(snow_subs),
                      "event_companies_in_plan": len(plan["event_companies"]), "event_companies_left_unseen": sum(1 for t in evmap if t in comps and not comps[t]["searches"]), "boost_non_stocktwits": boost_non_st, "seconds_left": round(left) if left is not None else None,
                      "tokens_noted": tokens_used(R), "loop_token_estimate_max": est, "last_loop_real_tokens_plus_orch": last_real,
                      "skipped_sites": sorted(x for x, y in sites.items() if y["state"] == "retired" and y.get("kind") != "subsite"),
                      "background": bg,
                      **({"changeorg_queries": co_q, "changeorg_add": f"python \"{os.path.join(HERE, 'snowball_venues.py')}\" changeorg-add --run \"{R}\" --query Q [--url URL ...]"} if co_q else {}),
                      "next": ("; ".join(nxt) if nxt else "let the background collectors finish") + f"; then state.py prefilter --run {R}"}))


def ensure_background(R, cfg):
    """H1: the background steps (sweep.py: r/pennystocks and r/smallcapstocks by date; snowball.py: ticker and company subreddits
    of earlier runs' lead companies) are started by pick, before loop 1 and again in every later loop while they are incomplete,
    not running and time is left, so a step stopped by its time cap resumes from its cursors in the next loop. Detached processes;
    output in RUN/<step>/log.txt. Returns {step: started|running|complete|...}."""
    import sweep
    out = {}
    left = time_remaining(cfg)
    # I2: + venues (snowball_venues.py: Substack, change.org, wallstreet-online.de, filtered Bluesky; its own 600 s budget)
    for step, script in (("sweep", "sweep.py"), ("snowball", "snowball.py"), ("venues", "snowball_venues.py")):
        D = os.path.join(R, step)
        st = jload(os.path.join(D, "state.json"), {}) or {}
        if sweep.is_running(D):
            out[step] = "running"; continue
        if step == "sweep":
            if st and st.get("complete"):
                out[step] = "complete"; continue
            if left is not None and left < 480 + 90:
                out[step] = "no time left" if st else "not started (no time left)"; continue
        else:
            if st and (st.get("budget_s", 600) - st.get("seconds", 0) < 20):
                out[step] = "budget spent"; continue
            if st and not st.get("pending") and not st.get("stopped") and not (step == "venues" and snowball_venues_new_urls(R)):
                out[step] = "complete"; continue
            if left is not None and left < 300 + 60:
                out[step] = "no time left"; continue
        os.makedirs(D, exist_ok=True)
        kw = {"stdin": subprocess.DEVNULL, "stdout": open(os.path.join(D, "log.txt"), "a", encoding="utf-8"), "stderr": subprocess.STDOUT,
              "env": {**ENV, "MICROCAP_RUN_STOP_FILE": os.path.join(R, QUOTA_STOP_FILE)}, "close_fds": True}
        if os.name == "nt":
            kw["creationflags"] = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        else:
            kw["start_new_session"] = True
        try:
            subprocess.Popen([sys.executable, os.path.join(HERE, script), "run", "--run", R], **kw)
            out[step] = "started" if not st else "resumed"
        except Exception as e:
            out[step] = f"could not start: {type(e).__name__}"
    return out


def snowball_venues_new_urls(R):
    """I2: change.org petition URLs added (changeorg-add) that the venues step has not read yet."""
    D = os.path.join(R, "venues")
    done = set(((jload(os.path.join(D, "state.json"), {}) or {}).get("changeorg") or {}).get("urls_done") or [])
    return [x for x in (jload(os.path.join(D, "changeorg_urls.json"), []) or []) if x.get("url") not in done]


# ---------------------------------------------------------------- prefilter
def prefilter(a):
    R = os.path.abspath(a.run)
    n = a.loop or loops(R)[-1]
    L = os.path.join(R, f"loop_{n}")
    cfg = jload(os.path.join(R, "run.json"))
    search.prepare(L)
    open(os.path.join(L, ".prefilter_started"), "w").write(str(time.time()))     # I3: the snowball's hand-offs stop for this loop
    import sweep      # G1: the r/pennystocks date sweep's matches found so far join this loop (LOOP/cand_pennystocks_sweep.jsonl)
    sw = sweep.drain(R, L)
    import snowball   # H1: the background subreddit snowball's records so far (LOOP/cand_company_subs_snowball.jsonl)
    sb = snowball.drain(R, L)
    # I3: records the snowball already handed to this loop while it collected, and the step's live counters
    sbg = (jload(os.path.join(L, "collect_stats", "company_subs_snowball.json"), {}) or {}).get("background") or {}
    sb = {**sb, "handed_this_loop": sbg.get("posts_handed_this_loop"), "requests_total": sbg.get("requests_total"),
          "companies_done": sbg.get("companies_done"), "companies_first_pass_done": sbg.get("companies_first_pass_done"), "phase": sbg.get("phase")}
    import snowball_venues   # I2: the new venues' records so far (LOOP/cand_snowball_venues.jsonl; Bluesky bot authors dropped here)
    sv_out = snowball_venues.drain(R, L)
    seen, recs = set(), []
    for f in sorted(glob.glob(os.path.join(L, "cand_*.jsonl"))):
        for r in rows_jsonl(f):
            k = (r["id"], r.get("ticker_hint"))
            if k not in seen:
                seen.add(k); recs.append(r)
    # O0: people delivered by earlier runs (the delivery history) are excluded unless the operator requested repeats
    hx = {"posts": 0, "people": 0, "include_history_repeats": bool(cfg.get("include_history_repeats"))}
    if not cfg.get("include_history_repeats"):
        hkeys = set(search.lines(os.path.join(R, "history_persons.txt")))
        if hkeys:
            keep, drop = [], []
            for r in recs:
                (drop if registry.person_key(r.get("venue"), r.get("author"), r.get("id")) in hkeys else keep).append(r)
            if drop:
                with open(os.path.join(L, "history_excluded.jsonl"), "w", encoding="utf-8") as fh:
                    for r in drop:
                        fh.write(json.dumps({"id": r["id"], "person": registry.person_key(r.get("venue"), r.get("author"), r.get("id")),
                                             "ticker_hint": r.get("ticker_hint"), "collector": r.get("collector")}, ensure_ascii=False) + "\n")
            hx = {**hx, "posts": len(drop), "people": len({registry.person_key(r.get("venue"), r.get("author"), r.get("id")) for r in drop})}
            recs = keep
    os.makedirs(os.path.join(L, "stages"), exist_ok=True)
    jsave(os.path.join(L, "stages", "history_exclusion.json"), hx)
    with open(os.path.join(L, "candidates.jsonl"), "w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    # the loop's universe for the gates: the run's companies (caps are re-checked live by gate 1)
    uni = jload(os.path.join(R, "universe.json"))
    json.dump(uni, open(os.path.join(L, "universe.json"), "w", encoding="utf-8"), indent=1)
    # novelty across loops: post IDs collected earlier and authors accepted by QA earlier, plus run exclude lists.
    # A gate-passed but QA-rejected person's later post may supply better ownership or grievance evidence.
    ids = set(search.lines(cfg.get("exclude_ids")))
    auth = {x.lower() for x in search.lines(cfg.get("exclude_authors"))}
    for m in loops(R):
        if m >= n:
            continue
        for r in rows_jsonl(os.path.join(R, f"loop_{m}", "candidates.jsonl")):
            ids.add(r["id"])
    auth.update(accepted_authors_before(R, n))
    idf, auf = os.path.join(L, "exclude_ids.txt"), os.path.join(L, "exclude_authors.txt")
    open(idf, "w", encoding="utf-8").write("\n".join(sorted(ids)) + "\n")
    open(auf, "w", encoding="utf-8").write("\n".join(sorted(auth)) + "\n")
    vstats = {}
    for f in glob.glob(os.path.join(L, "collect_stats", "*.json")):
        st = jload(f, {})
        vstats[os.path.basename(f)[:-5]] = {**st, "written": st.get("written", 0)}
    rank = None
    if not a.no_rank:
        import ranker
        rmax = a.rank_max_first if n == 1 else a.rank_max
        rmax = max(a.rank_min, min(a.rank_max, rmax))
        rank = lambda recs: ranker.rank_cut(recs, a.rank_keep, a.rank_min, rmax)
    out = search.screen_and_chunk(L, vstats, auf, idf, cfg.get("days", 90), a.chunk_size, True, 12, rank=rank)
    packet_stats = person_packets.write_packets(os.path.join(L, "shortlist.jsonl"),
                                                os.path.join(L, "person_packets.jsonl"),
                                                os.path.join(L, "stages", "person_packets.json"))
    json.dump({**out, "loop": n, "excluded_ids": len(ids), "excluded_authors": len(auth)}, open(os.path.join(L, "stages", "search.json"), "w"), indent=1)
    # StockTwits request accounting for the run (the API allows about 800 an hour)
    cfg["st_requests_used"] = sum((jload(os.path.join(R, f"loop_{m}", "collect_stats", "stocktwits.json"), {}) or {}).get("requests", 0) for m in loops(R))
    jsave(os.path.join(R, "run.json"), cfg)
    nxt = "prejudge"
    marker = os.path.join(L, ".tier0_skipped")
    if os.path.exists(marker):
        os.remove(marker)
    if out["shortlist"] <= a.tier0_min:
        cd = os.path.join(L, "chunks")
        for f in sorted(glob.glob(os.path.join(cd, "chunk_*_full.jsonl"))):
            k = os.path.basename(f)[6:-11]
            m = len(rows_jsonl(f))
            json.dump({"n": m, "keeps": list(range(m)), "by": "code: tier 0 skipped (small shortlist; the judge reads every post)"},
                      open(os.path.join(cd, f"verdict_{k}.json"), "w"))
        open(marker, "w").write(str(out["shortlist"]))
        nxt = "tier1 (tier 0 skipped by code)"
    if out["shortlist"] == 0:
        nxt = "nothing to judge: run_round.py finish is not needed; run state.py update, then status"
    small = {k: out[k] for k in ("collected", "with_company_evidence", "prefiltered", "cheap_filter_dropped") }
    small["history_excluded"] = {"posts": hx["posts"], "people": hx["people"]}
    if out.get("ranker"):
        small["ranker"] = out["ranker"]
    small.update({k: out[k] for k in ("shortlist", "chunks", "chunk_dir")})
    small["person_packets"] = {k: packet_stats[k] for k in ("packets", "multi_post_packets", "posts_after_top_two", "unmatched_occurrences")}
    small.update({k: out.get(k) for k in ("t0_trim", "t0_avg_chars", "t0_avg_chars_full")})   # V3: first-pass text per post
    small["venues"] = {v: {k: x.get(k) for k in ("requests", "blocked", "items", "shortlist") if x.get(k)} for v, x in out["venues"].items()}
    small["judging_token_estimate"] = judge_tokens(out["shortlist"])
    small["pennystocks_sweep"] = sw
    small["company_subs_snowball"] = sb
    small["snowball_venues"] = sv_out
    print(json.dumps({"loop": n, **small, "next": nxt}))


# ---------------------------------------------------------------- update
def update(a):
    R = os.path.abspath(a.run)
    n = a.loop or loops(R)[-1]
    L = os.path.join(R, f"loop_{n}")
    done_p = os.path.join(L, "stages", "state_update.json")
    if os.path.exists(done_p) and not a.force:
        # O0: update is applied once per loop (a second call would count the loop's searches, keeps and leads twice)
        prev = jload(done_p, {}) or {}
        print(json.dumps({**{k: v for k, v in prev.items() if k != "sites_detail"}, "already_applied": True, "next": f"state.py status --run {R}"}))
        return
    comps, sites = jload(os.path.join(R, "companies.json")), jload(os.path.join(R, "sites.json"))
    cand_rows = rows_jsonl(os.path.join(L, "candidates.jsonl"))
    coll = {r["id"]: r.get("collector") for r in cand_rows}
    subr = {r["id"]: r.get("subreddit") for r in cand_rows if r.get("subreddit")}
    judged = rows_jsonl(os.path.join(L, "judged_pregrade.jsonl")) or rows_jsonl(os.path.join(L, "judged.jsonl"))
    gate_leads = jload(os.path.join(L, "leads.json"), []) or []
    if (jload(os.path.join(R, "run.json"), {}) or {}).get("qualification_qa_required") and gate_leads:
        import qualification_qa
        try:
            leads, qa_counts = qualification_qa.accepted_at(Path(L))
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    else:
        leads, qa_counts = gate_leads, {"accepted": len(gate_leads), "rejected": 0}
    hits_t, keeps_s = Counter(), Counter()
    for r in judged:
        hits_t[r["ticker_hint"].upper()] += 1
        keeps_s[r.get("collector") or coll.get(r["id"]) or r.get("venue")] += 1
    leads_t, leads_s = Counter(), Counter()
    for l in leads:
        leads_t[l["ticker"].upper()] += 1
        leads_s[coll.get(l["id"]) or l.get("venue")] += 1
    searched_s, posts_s = Counter(), Counter()
    touched = set()
    for s in SITES:
        for row in rows_jsonl(os.path.join(L, f"searched_{s}.jsonl")):
            t = (row.get("t") or "").upper()
            if t not in comps:
                continue
            c = comps[t]
            new = int(row.get("new") or 0)
            if s == "reddit_archive":          # whole market subreddits: not a per-company search; count the posts it matched
                if new:
                    c["posts"] += new; posts_s[s] += new; touched.add(t); c["last_loop"] = n
                continue
            c["searches"][s] = c["searches"].get(s, 0) + 1
            c["pages"][s] = c["pages"].get(s, 0) + int(row.get("pages") or 0)
            c["posts"] += new
            posts_s[s] += new
            searched_s[s] += 1
            touched.add(t)
            c["last_loop"] = n
    for t in set(hits_t) | set(leads_t):
        if t in comps:
            comps[t]["hits"] += hits_t[t]; comps[t]["leads"] += leads_t[t]; touched.add(t)
    moved = Counter()
    for t in touched:
        c = comps[t]
        old = c["stage"]
        searched_on = [s for s in PER_COMPANY if c["searches"].get(s) and sites[s]["state"] != "retired"]
        if c["hits"] > 0 or c["leads"] > 0:
            live_sites = [s for s in PER_COMPANY if sites[s]["state"] != "retired" and not SITES[s].get("snowball_only")]
            if old == "active" and not hits_t[t] and all(c["searches"].get(s, 0) >= 2 for s in live_sites):
                c["stage"] = "done"          # searched deeply everywhere and the last search found nothing new
            elif old != "done":
                c["stage"] = "active"
        elif c["posts"] == 0 and len(searched_on) >= 2:
            c["stage"] = "parked"            # no posts on two or more sites: nobody talks about it
        elif old == "unseen":
            c["stage"] = "probed"
        if c["stage"] != old:
            moved[f"{old}->{c['stage']}"] += 1
    loop_sites = {}
    for s, st in sites.items():
        if st.get("kind") == "subsite":
            continue
        cs = jload(os.path.join(L, "collect_stats", f"{s}.json"), {}) or {}
        if not cs and not searched_s[s] and not posts_s[s]:
            continue
        st["searches"] += searched_s[s]; st["posts"] += posts_s[s]; st["keeps"] += keeps_s[s]; st["leads"] += leads_s[s]
        st["requests"] += cs.get("requests", 0); st["blocked"] += cs.get("blocked", 0)
        st["yield"] = round(st["leads"] / max(1, st["searches"] or (1 if st["posts"] else 0)), 4)
        old = st["state"]
        dry = not keeps_s[s] and not leads_s[s]
        broken = cs.get("venue_down") or (cs.get("requests", 0) >= 10 and cs.get("block_rate", 0) > 0.8)
        st["dry_loops"] = st["dry_loops"] + 1 if dry else 0
        if old == "candidate":
            st["state"] = "trial"
        br = cs.get("block_rate", round(cs.get("blocked", 0) / cs["requests"], 3) if cs.get("requests") else 0.0)
        if s in BLOCK_SKIP and cs.get("requests", 0) >= BLOCK_SKIP_MIN_REQUESTS[s] and br > BLOCK_SKIP[s]:
            # V3: a board that blocked most of a loop's requests is skipped for the rest of the run (V2 loop 2: iHub 80, Stockhouse 78 percent)
            st["state"] = "retired"; st["retired_why"] = f"blocked {br:.0%} of {cs.get('requests')} requests in loop {n} (> {BLOCK_SKIP[s]:.0%})"
        elif broken:
            st["state"] = "retired" if old == "cooling" else "cooling"
        elif not dry:
            st["state"] = "active"
        elif old == "trial" and st["searches"] >= 10:      # a full trial loop first
            st["state"] = "cooling"
        elif old == "active":
            st["state"] = "cooling"
        elif old == "cooling" and st["dry_loops"] >= 2:
            st["state"] = "retired"
        rec = {"loop": n, "searched": searched_s[s], "posts": posts_s[s], "keeps": keeps_s[s], "leads": leads_s[s], "requests": cs.get("requests", 0),
               "blocked": cs.get("blocked", 0), "block_rate": cs.get("block_rate", round(cs.get("blocked", 0) / cs["requests"], 3) if cs.get("requests") else 0.0),
               **({k: cs[k] for k in ("rate_limited", "host_backoffs", "retry_after_waits") if cs.get(k)}),
               **({"venue_down": True} if cs.get("venue_down") else {}), "state": f"{old}->{st['state']}"}
        st["history"].append(rec)
        loop_sites[s] = rec
    sub_out = update_register(R, n, sites, loop_sites, judged, leads, coll, subr, L)
    jsave(os.path.join(R, "companies.json"), comps)
    jsave(os.path.join(R, "sites.json"), sites)
    out = {"loop": n, "judge_keeps": len(judged), "gate_passed": len(gate_leads),
           "qualification_qa": qa_counts, "leads": len(leads), "companies_touched": len(touched), "stage_moves": dict(moved),
           "stages": dict(Counter(c["stage"] for c in comps.values())),
           "sites": {s: f"{r['state']} posts={r['posts']} keeps={r['keeps']} leads={r['leads']} blocked={r['block_rate']:.0%}" for s, r in loop_sites.items()},
           "block_rates": {s: r["block_rate"] for s, r in loop_sites.items() if r.get("requests")},
           "retired_blocked": {s: sites[s]["retired_why"] for s in loop_sites if sites[s].get("retired_why") and sites[s]["state"] == "retired" and f"loop {n} " in sites[s]["retired_why"]},
           "subsites": sub_out}
    os.makedirs(os.path.join(L, "stages"), exist_ok=True)
    jsave(os.path.join(L, "stages", "state_update.json"), {**out, "sites_detail": loop_sites})
    print(json.dumps({**out, "next": f"state.py status --run {R}"}))


def update_register(R, n, sites, loop_sites, judged, leads, coll, subr, L):
    """O0: per-sub-site outcomes of the loop into RUN/sites.json (sub-site entries) and the persistent source register (once per run+loop).
    H1: under the register lock (the background snowball writes its subreddit cache into the same file)."""
    cfg = jload(os.path.join(R, "run.json"), {}) or {}
    srcp = cfg.get("sources") or os.path.join(os.path.dirname(R), registry.SOURCES_DEFAULT)
    with registry.locked(srcp):
        return _update_register(R, n, sites, loop_sites, judged, leads, coll, subr, L, cfg, srcp)


def _update_register(R, n, sites, loop_sites, judged, leads, coll, subr, L, cfg, srcp):
    reg, _ = registry.load_register(srcp)
    run_id = cfg.get("run_id") or cfg.get("started_iso") or R
    tag = f"{run_id}:loop_{n}"
    keeps_sub, leads_sub = Counter(), Counter()
    for r in judged:
        c = r.get("collector") or coll.get(r["id"])
        c = "reddit_archive" if c == "reddit_ticker_search" else c      # I1: ticker searches credit the general subreddit (reddit:r/<sub>)
        sb = r.get("subreddit") or subr.get(r["id"])
        if c in ("reddit_archive", "company_subs") and sb:
            keeps_sub[registry.sub_key(c, sb)] += 1
    for l in leads:
        c = coll.get(l["id"]) or l.get("collector")
        c = "reddit_archive" if c == "reddit_ticker_search" else c
        sb = l.get("subreddit") or subr.get(l["id"])
        if c in ("reddit_archive", "company_subs") and sb:
            leads_sub[registry.sub_key(c, sb)] += 1
    outcomes = {}
    for site, fname in (("reddit_archive", "reddit_archive"), ("reddit_archive", "reddit_ticker_search"), ("company_subs", "company_subs"),
                        ("company_subs", "company_subs_snowball")):
        cs = jload(os.path.join(L, "collect_stats", f"{fname}.json"), {}) or {}
        for sb, ps in (cs.get("per_sub_stats") or {}).items():
            k = registry.sub_key(site, sb)
            if k in outcomes:      # H1: the background snowball's requests add to the loop's own company-subreddit pull
                prev = outcomes[k][2]
                ps = {x: int(prev.get(x, 0)) + int(ps.get(x, 0)) for x in ("requests", "rate_limited", "blocked", "posts")}
            outcomes[k] = (site, sb, ps)
    for k in set(keeps_sub) | set(leads_sub):
        if k not in outcomes:
            site, sb = k.split(":r/", 1)
            outcomes[k] = ("reddit_archive" if site == "reddit" else site, sb, {})
    applied = tag in reg.get("applied", [])
    out = {}
    for k, (site, sb, ps) in outcomes.items():
        if k not in reg["sources"]:
            registry.add_source(reg, site, sb, "pivot" if site == "company_subs" else "explorer")
        e = reg["sources"][k]
        req, rl, bl, po = int(ps.get("requests", 0)), int(ps.get("rate_limited", 0)), int(ps.get("blocked", 0)), int(ps.get("posts", 0))
        if not applied:
            registry.apply_outcome(e, req, rl, bl, po, keeps_sub[k], leads_sub[k], run_id, n)
        st = sites.setdefault(k, {"site": site, "kind": "subsite", "name": sb, "origin": e["origin"], "first_seen": e["first_seen"], "state": e["state"],
                                  "requests": 0, "rate_limited": 0, "blocked": 0, "posts": 0, "keeps": 0, "leads": 0, "yield": 0.0, "access": {}})
        if not any(h.get("loop") == n for h in st.setdefault("history", [])):
            st["requests"] += req; st["rate_limited"] += rl; st["blocked"] += bl; st["posts"] += po; st["keeps"] += keeps_sub[k]; st["leads"] += leads_sub[k]
            st["yield"] = round(100.0 * st["leads"] / st["requests"], 3) if st["requests"] else 0.0
            if st["requests"]:
                st["access"] = {"open": round(1 - (st["rate_limited"] + st["blocked"]) / st["requests"], 3), "rate_limited": round(st["rate_limited"] / st["requests"], 3),
                                "blocked": round(st["blocked"] / st["requests"], 3)}
            st["history"].append({"loop": n, "requests": req, "posts": po, "keeps": keeps_sub[k], "leads": leads_sub[k]})
        st["state"] = e["state"]
        st["register"] = {x: e[x] for x in ("state", "requests", "keeps", "leads", "yield", "access_rating", "runs")}
        if req or po or keeps_sub[k] or leads_sub[k]:
            out[k] = f"{e['state']} req={req} posts={po} keeps={keeps_sub[k]} leads={leads_sub[k]}"
    # G1: company subreddits that failed the collision check (fewer than 2 of their newest posts/comments mention the ticker or the
    # full company name) are remembered as retired, so no later loop or run spends requests on them
    csd = jload(os.path.join(L, "collect_stats", "company_subs.json"), {}) or {}
    for t, subs in (csd.get("subs_rejected_collision") or {}).items():
        for sb in subs:
            k, _ = registry.add_source(reg, "company_subs", sb, "pivot")
            e = reg["sources"][k]
            det = (csd.get("subs_rejected_detail") or {}).get(sb) or {}
            if e["state"] != "retired":
                e["state"] = "retired"
                e["retired_why"] = f"name collision: {det.get('hits', 0)} of {det.get('read', 0)} newest posts/comments mention {t} or its full name (< 2)"
            sites.setdefault(k, {"site": "company_subs", "kind": "subsite", "name": sb, "origin": e["origin"], "first_seen": e["first_seen"], "requests": 0,
                                 "rate_limited": 0, "blocked": 0, "posts": 0, "keeps": 0, "leads": 0, "yield": 0.0, "access": {}, "history": []})
            sites[k]["state"] = "retired"; sites[k]["retired_why"] = e["retired_why"]
            out[k] = f"retired (name collision for {t})"
    # O2: the SEC event pivot's yield: judge keeps and leads at companies with events (requests were recorded by events.py)
    evmap = (jload(os.path.join(R, "events.json"), {}) or {}).get("events") or {}
    if evmap:
        ek = sum(1 for r in judged if (r.get("ticker_hint") or "").upper() in evmap)
        el = sum(1 for l in leads if (l.get("ticker") or "").upper() in evmap)
        out["pivot:sec_events"] = f"keeps={ek} leads={el}"
        if not applied:
            import events as _ev
            e = reg["sources"].setdefault(_ev.REGISTER_KEY, registry.new_entry("pivot", "sec_edgar", "sec_events", "pivot", "active"))
            registry.apply_outcome(e, 0, 0, 0, 0, ek, el, run_id, n)
    # sites: the register keeps cumulative per-site outcomes and the run's last state for each site
    if not applied:
        for s, rec in loop_sites.items():
            e = reg["sources"].setdefault(s, registry.new_entry("site", s, s, "seed"))
            registry.apply_outcome(e, rec.get("requests", 0), rec.get("rate_limited", 0), rec.get("blocked", 0), rec.get("posts", 0), rec.get("keeps", 0),
                                   rec.get("leads", 0), run_id, n)
            e["state"] = sites[s]["state"]
        reg.setdefault("applied", []).append(tag)
        reg["applied"] = reg["applied"][-200:]
    registry.save_register(srcp, reg)
    return out


# ---------------------------------------------------------------- note / status
def note(a):
    R = os.path.abspath(a.run)
    ls = loops(R)
    n = a.loop or loop_of_role(a.role) or (ls[-1] if ls else 0)
    with open(os.path.join(R, "agents.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"role": a.role, "loop": n, "model": a.model or None, "effort": a.effort or None,
                            "tokens": a.tokens, "seconds": a.seconds, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n")
    cfg = jload(os.path.join(R, "run.json"))
    print(json.dumps({"loop": n, "tokens_noted": tokens_used(R), "loop_tokens": tokens_by_loop(R).get(n, 0), "token_ceiling": token_ceiling(cfg)}))


def final(R, target=None):
    cfg = jload(os.path.join(R, "run.json"))
    cmd = [sys.executable, os.path.join(HERE, "final.py"), "--round", R, "--target", str(target if target is not None else cfg["target"])]
    if weekly_quota_exhausted(R):
        cmd.append("--allow-incomplete-qa")
    if cfg.get("activism"):
        cmd += ["--activism", cfg["activism"]]
    if cfg.get("non_us"):
        cmd += ["--non-us", cfg["non_us"]]
    r = subprocess.run(cmd, capture_output=True, text=True, env=ENV)
    if r.returncode:
        raise SystemExit(f"final.py failed: {(r.stderr or r.stdout)[-400:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def recent_source_yield(R, ls, min_requests=500, max_new_people=1):
    """Two-loop productivity checkpoint over independently accepted site authors and reported collector requests.

    This is a source-pivot signal, not an estimate of contact quality. Background
    and live-gate requests may be outside collector stats, so the request count is
    explicitly partial. Never run it before two completed loops.
    """
    if len(ls) < 2:
        return None
    earlier = set()
    for m in ls[:-2]:
        for lead in jload(os.path.join(R, f"loop_{m}", "qualified_leads.json"), []) or []:
            earlier.add(registry.person_key(lead.get("venue"), lead.get("author"), lead.get("id")))
    recent, requests = set(), 0
    for m in ls[-2:]:
        L = os.path.join(R, f"loop_{m}")
        for lead in jload(os.path.join(L, "qualified_leads.json"), []) or []:
            key = registry.person_key(lead.get("venue"), lead.get("author"), lead.get("id"))
            if key not in earlier:
                recent.add(key)
        for path in glob.glob(os.path.join(L, "collect_stats", "*.json")):
            requests += int((jload(path, {}) or {}).get("requests") or 0)
    return {"loops": ls[-2:], "collector_reported_requests": requests, "new_people": len(recent),
            "pivot_required": requests >= min_requests and len(recent) <= max_new_people,
            "threshold": {"min_two_loop_reported_requests": min_requests, "max_two_loop_new_people": max_new_people},
            "coverage": "collector stats only; not all background and live-gate requests"}


def status(a, no_sources=False):
    R = os.path.abspath(a.run)
    cfg = jload(os.path.join(R, "run.json"))
    if getattr(a, "weekly_quota_exhausted", False) and not weekly_quota_exhausted(R):
        jsave(os.path.join(R, QUOTA_STOP_FILE), {"recorded_at": datetime.now(timezone.utc).isoformat()})
    exhausted = weekly_quota_exhausted(R)
    fin = final(R, getattr(a, "final_target", None))
    elapsed = time.time() - cfg["started"]
    left = time_remaining(cfg)
    tok = tokens_used(R)
    n = fin.get("delivered", 0)
    sites_n = len(fin.get("sites") or {})
    non_st = fin.get("non_stocktwits_share") or 0.0
    ls = loops(R)
    source_yield = recent_source_yield(R, ls)
    # V2 budget-aware stop: use noted agent tokens plus an orchestration estimate, but never report a token cost from zero usage notes.
    by_loop = tokens_by_loop(R)
    found = fin.get("found_by") or {}
    per_loop = []
    for m in ls:
        t = by_loop.get(m, 0)
        new = int(found.get(f"loop_{m}", 0))
        per_loop.append({"loop": m, "tokens_noted": t, "new_leads": new,
                         "tokens_per_lead": round((t + ORCH_LOOP_TOKENS) / new) if t > 0 and new else None,
                         "token_coverage": "partial_or_unverified" if t > 0 else "unavailable"})
    last = per_loop[-1] if per_loop else None
    projected = last["tokens_per_lead"] if last else None
    tpl_stop = int(cfg.get("tpl_stop") or 0)
    ceiling = token_ceiling(cfg)
    max_loops = cfg.get("max_loops") or 0
    stop, why = False, ""
    if met_target(cfg, fin):
        stop, why = True, f"target met: {n} leads, {sites_n} sites, {non_st:.0%} not StockTwits"
    elif exhausted:
        stop, why = True, "host reported weekly model quota exhausted"
    elif no_sources or (jload(os.path.join(R, "status.json"), {}) or {}).get("source_work_unavailable"):
        stop, why = True, "no permitted source work remains in the current run"
        no_sources = True
    elif left is not None and left < (480 if ls else 540):
        stop, why = True, "explicit time limit cannot fit another loop"
    elif tpl_stop and len(ls) >= 2 and last["new_leads"] == 0:
        stop, why = True, "zero leads in the last loop under an explicit cost-per-lead stop"
    elif tpl_stop and len(ls) >= 2 and projected is not None and projected > tpl_stop:
        stop, why = True, f"next loop projected at {projected} noted-plus-estimated tokens per lead (> {tpl_stop}) after {len(ls)} loops"
    elif ceiling and tok >= ceiling:
        stop, why = True, "explicit run token ceiling reached"
    elif max_loops and ls and ls[-1] >= max_loops:
        stop, why = True, "explicit loop limit reached"
    out = {"loops": len(ls), "delivered": n, "model": cfg.get("model"), "effort": cfg.get("effort"),
           "sites": fin.get("sites"), "non_stocktwits_share": fin.get("non_stocktwits_share"), "needs_widening": fin.get("needs_widening"),
           "widening_why": fin.get("widening_why"), "companies_with_2plus": fin.get("companies_with_2plus"), "elapsed_s": round(elapsed), "time_budget_s": cfg.get("time_budget_s") or None,
           "tokens_noted": tok, "token_coverage": "partial_or_unverified" if tok > 0 else "unavailable",
           "per_loop": per_loop, "projected_tokens_per_lead": projected, "tpl_stop": tpl_stop or None, "token_ceiling": ceiling or None,
           "source_yield_checkpoint": source_yield,
           "weekly_quota_exhausted": exhausted, "source_work_unavailable": no_sources,
           "pending_qa_rounds": fin.get("pending_qa_rounds", []),
           "stop": stop, "why": why,
           "next": f"deliver.py --run {R}" if stop else f"state.py pick --run {R} (next loop)"}
    if stop and (n < cfg["target"] or fin.get("needs_widening")):
        out["shortfall"] = f"{max(0, cfg['target'] - n)} short of {cfg['target']}" + (f"; {'; '.join(fin.get('widening_why') or [])}" if fin.get("needs_widening") else "")
    jsave(os.path.join(R, "status.json"), out)
    print(json.dumps(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("init"); p.add_argument("--run", required=True); p.add_argument("--slice", default="0/1"); p.add_argument("--target", type=int, default=100)
    p.add_argument("--model", default="", help="main run model, recorded verbatim for the run log")
    p.add_argument("--effort", default="", help="main run reasoning effort, recorded verbatim for the run log")
    p.add_argument("--time-budget", type=int, default=0, help="Optional time limit in seconds"); p.add_argument("--days", type=int, default=90)
    p.add_argument("--tpl-stop", type=int, default=0, help="Optional projected tokens-per-lead stop after at least two loops")
    p.add_argument("--token-ceiling", "--token-budget", dest="token_ceiling", type=int, default=0, help="Optional limit on reported run tokens")
    p.add_argument("--activism", default=""); p.add_argument("--non-us", default=""); p.add_argument("--exclude-authors", default=""); p.add_argument("--exclude-ids", default="")
    p.add_argument("--max-companies", type=int, default=0); p.add_argument("--max-loops", type=int, default=0)
    p.add_argument("--history", default="", help="O0: delivery history (default: microcap-leads-history.jsonl beside the run folder)")
    p.add_argument("--include-history-repeats", action="store_true", help="O0: let people delivered by earlier runs be delivered again")
    p.add_argument("--sources", default="", help="O0: source register (default: microcap-leads-sources.json beside the run folder)")
    p.add_argument("--probe", default="", help="O0: optional subreddit probe file whose subreddits seed the register as candidates")
    p.add_argument("--no-events", action="store_true", help="O2: skip the EVENTS step (SEC filings); loop 1 then picks companies as O0 did")
    p = sp.add_parser("pick"); p.add_argument("--run", required=True)
    p.add_argument("--stocktwits-scout", dest="stocktwits_scout", action="store_true", default=True,
                   help="first-loop breadth-first StockTwits collection (default)")
    p.add_argument("--no-stocktwits-scout", dest="stocktwits_scout", action="store_false",
                   help="use the earlier three-pages-per-issuer StockTwits plan")
    p = sp.add_parser("prefilter"); p.add_argument("--run", required=True); p.add_argument("--loop", type=int, default=0)
    # V3: the free ranker already cuts the shortlist to at most 420-700 posts, so the Haiku first pass is skipped by default and the
    # judge reads the ranked posts directly (V2: the first pass cost 297k of 794k tokens; the judge reading ~150 more posts costs ~100k)
    p.add_argument("--tier0-min", type=int, default=1000); p.add_argument("--chunk-size", type=int, default=600)
    p.add_argument("--rank-keep", type=float, default=0.35, help="share of the shortlist the free ranker keeps (top by score)")
    p.add_argument("--rank-min", type=int, default=150); p.add_argument("--rank-max", type=int, default=150)
    p.add_argument("--rank-max-first", type=int, default=150, help="V8: the judge reads the top 150 ranked posts per loop (6 runs: 74 percent of delivered leads sat in the top 150 of about 340 read)")
    p.add_argument("--no-rank", action="store_true")
    p = sp.add_parser("update"); p.add_argument("--run", required=True); p.add_argument("--loop", type=int, default=0)
    p.add_argument("--force", action="store_true", help="O0: apply the loop again even though stages/state_update.json exists (counts twice)")
    p = sp.add_parser("note"); p.add_argument("--run", required=True); p.add_argument("--role", required=True); p.add_argument("--tokens", type=int, required=True)
    p.add_argument("--seconds", type=float, default=None); p.add_argument("--loop", type=int, default=0)
    p.add_argument("--model", default="", help="actual model used by this agent")
    p.add_argument("--effort", default="", help="actual reasoning effort used by this agent")
    p = sp.add_parser("status"); p.add_argument("--run", required=True); p.add_argument("--final-target", type=int)
    p.add_argument("--weekly-quota-exhausted", action="store_true", help="Record the host's confirmed weekly model quota stop")
    a = ap.parse_args()
    {"init": init, "pick": pick, "prefilter": prefilter, "update": update, "note": note, "status": status}[a.cmd](a)
