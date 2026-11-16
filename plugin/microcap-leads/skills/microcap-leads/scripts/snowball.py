"""H1: REDDIT SNOWBALL OVER HISTORY. In the background, from before loop 1, read the ticker and company subreddits (r/<TICKER>,
r/<TICKER>stock(s), r/<Name>; found through Arctic Shift's subreddit search) of every company that had a delivered lead in an earlier
run, over the whole 90-day window (posts and comments), so a company whose holders talk in its own subreddit is read even when this
run's judge has not kept a post for it yet (G2: r/OPTT, r/TNXP and r/Ocugen held 8 verified hand-found leads and were never read,
because the in-loop snowball only follows this run's judge keeps).

Companies, in this order (re-ranked after every company):
  1. the tickers in the delivery history file the run already uses (run.json history; ./microcap-leads-history.jsonl), and the
     tickers in any extra list given with --also (JSON lines with a "ticker" field, or one ticker per line), each only if it is in
     this run's universe: the universe already applies gate 1 (cap <= $300M, yfinance), gate 5 (the activism snapshot) and gate 6
     (the non-U.S. snapshot), so membership is the cheap snapshot check; the rest are listed as skipped_not_in_universe;
  2. this run's companies with a judge keep or a lead (companies.json), unless the loop's own ticker-subreddit snowball (G1, plan
     company_subs_snowball / cursor full_done) already took them.
  Order: number of earlier leads (history rows) plus this run's leads, most first; then recency (newest lead post first; this run's
  companies count as now).
Per company: the subreddit list comes from the source register when an earlier run found it (30 days), else from the subreddit search
(then cached in the register); every subreddit passes the collision check (>= 2 of its newest posts/comments name the ticker or the
full company name; result cached in the register: accepted 60 days, rejected = retired). Each accepted subreddit is paged back to the
window start, posts then comments (sweep.page_back: complete only when the oldest item read is at or before the window start).
Records keep the G1/G2 company-subreddit form (collector company_subs, search sub:<sub>, sub_checked) plus snowball: history|run.

I1 REDDIT DEPTH (reddit_depth.py; H1 read r/MVIS comments only back to 2026-08-24 in its 600 s, and 16 of its 18 non-StockTwits
leads came from there): each accepted subreddit is read by the depth recipe instead of paging every comment:
  all posts in the window; then, if the posts' num_comments sum is under 2,000, every comment (method full), else in-subreddit
  comment body searches for about a dozen complaint keywords, each back to the window start, plus the comment trees (link_id) of the
  threads with >= 3 keyword hits and of financing/vote-day threads (method keyword).
  Sibling subreddits (r/MVIS2_0 next to r/MVIS) come from the subreddit search (collect.discover_subs) and pass the collision check.
  After a company's own subreddits: company-driven ticker searches in r/pennystocks, r/Shortsqueeze and r/smallcapstocks (posts
  query=, comments body=; records collector reddit_ticker_search, company evidence required, not sub_checked).
  Per subreddit the state reports method (full/keyword/ticker_search), posts and comments read, the window coverage (oldest date per
  stream, reached_window_start, pct) and threads read; deliver.py adds keeps and leads.

I3 THROUGHPUT AND PRIORITY (I1 live: the 5 s single stream gave the snowball 65 requests in 1,147 s, the r/pennystocks sweep took
most slots, the queue began with tiny subreddits and never reached r/MVIS; H1 at 1.5 s: r/MVIS 83 requests, 16 leads):
  pacing   one machine-wide Arctic Shift stream at 1.5 s (collect.as_pace; MICROCAP_AS_GAP raises it), doubled for every process
           on HTTP 429 or the API's timeout answer and recovered after 20 quiet seconds (collect.as_feedback).
  order    the queue is ordered by PAST YIELD first (past_yield: the run's source register plus data/company_sub_yield.json, the
           per-subreddit keeps and leads of earlier runs, plus Reddit leads in the delivery history): companies whose subreddits
           gave keeps or leads (r/MVIS, r/SRXH) first, most leads then keeps; then companies not read before; companies whose
           subreddits were read and gave nothing (known zero yield) last; inside each tier earlier leads, then recency.
  passes   1. FIRST PASS over the whole queue: each subreddit at most --first-pass-requests (40) requests, keyword streams 2 pages
              deep (reddit_depth.read_sub first pass), so one big subreddit cannot stall the queue (status first_pass);
           2. the REST of every first-pass subreddit, same order (keyword streams to the window start, thread trees);
           3. only then the ticker searches in r/pennystocks, r/Shortsqueeze and r/smallcapstocks (0 judge keeps in every run so
              far). state.json phase says company_subs / ticker_search / idle; sweep.py waits while the phase is company_subs.
  hand-off records go to the open loop as soon as they arrive (hand_off: after every subreddit pass and at most every 30 s, into
           the newest loop whose prefilter has not started; prefilter drains the rest), so loop 1 already judges r/MVIS posts.
           Each drain writes the step's live counters (requests, companies done, posts handed) to the loop's collect_stats.
Conduct: Arctic Shift only (Reddit pages are never fetched); ONE request stream for all of the run's Reddit work (collect.as_pace;
I3: 1.5 s base, adaptive); HTTP 429 backed off (10 s, 15 s, then the request is given up and counted); HTTP 422 and the API's
timeout answer retried after a backoff; never worked around. robots.txt is enforced in this process (robots.enforce).
No identity work: records carry the handle the archive shows and nothing else.

  run    python snowball.py run --run RUN [--max-seconds 1200] [--spacing 1.5] [--also LIST[,LIST]] [--tickers T1,T2] [--no-run-companies]
                [--full-max 2000] [--max-trees 12] [--no-ticker-search] [--first-pass-requests 40] [--no-handoff]
         Time budget: --max-seconds in total for the run (default 1200 s, I1; was 600 s; its own budget, separate from the market-subreddit pull and
         the sweep), also ending 5 minutes before the run's time budget. Resumable: state.py pick starts it again in the next loop
         while companies are pending and budget is left (one process at a time; RUN/snowball/run.lock). --tickers limits the queue
         (smoke tests). Writes RUN/snowball/items.jsonl and RUN/snowball/state.json.
  drain  python snowball.py drain --run RUN --loop LOOP   (state.py prefilter calls this itself)
         Hands records not yet given to a loop to LOOP/cand_company_subs_snowball.jsonl and the per-subreddit requests and posts since
         the last drain to LOOP/collect_stats/company_subs_snowball.json (state.py update writes them to the source register).
  status python snowball.py status --run RUN
  order  python snowball.py order --run RUN     (I3: the queue order and the past yield behind it)
"""
import argparse, glob, json, os, re, sys, time
from collections import Counter
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SK, "leads-collect", "scripts"))
sys.path.insert(0, os.path.join(SK, "leads-verify", "scripts"))
import budget, collect  # noqa: E402
import robots  # noqa: E402  (I3: robots.txt enforced in this process too; Arctic Shift allows all)
import reddit_depth  # noqa: E402
import registry  # noqa: E402
import sweep  # noqa: E402
from sweep import jload, jsave  # noqa: E402

BUDGET_S = 1200                     # I1: was 600 s; one 5 s request stream is shared with the sweep, a large subreddit needs ~70 requests
TICKER_COLLECTOR = "reddit_ticker_search"   # I1: company-driven ticker searches in the general subreddits
COLLECTOR = "company_subs"          # same collector as the in-loop company-subreddit pull (register keys company_subs:r/<sub>)
CAND_NAME = "company_subs_snowball"
RUN_END_MARGIN = 300                # stop 5 minutes before the run's time budget
FIRST_PASS_REQUESTS = reddit_depth.FIRST_PASS_REQUESTS   # I3: per subreddit in the first pass
COMPANY_FIRST_PASS_REQUESTS = 0  # opt-in scout cap; 0 preserves productive sibling coverage
YIELD_SEED = os.path.abspath(os.path.join(SK, "..", "data", "company_sub_yield.json"))   # I3: earlier runs' per-subreddit yield
PENDING = ("queued", "partial", "reading", "first_pass", "subs_done", "reading_ticker_search")
REDDIT_DONE = ("done", "no_subs", "partial", "taken_by_loop", "first_pass", "subs_done", "reading_ticker_search")   # own subs had a first pass
HANDOFF_EVERY = 30                  # I3: seconds between hand-offs to the open loop while a subreddit is being read


def _ts(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def history_counts(paths):
    """{TICKER: (rows, newest post_date ts)} from the delivery history and extra lists (JSON lines with ticker, or plain tickers)."""
    n, last = Counter(), {}
    for p in paths:
        if not p or not os.path.exists(p):
            continue
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            t, d = None, None
            if line.startswith("{"):
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                t, d = r.get("ticker"), r.get("post_date")
            elif line.replace(".", "").replace("-", "").isalnum() and len(line) <= 6 and ":" not in line:
                t = line
            if not t:
                continue
            t = t.upper().strip()
            n[t] += 1
            last[t] = max(last.get(t, 0.0), _ts(d) if d else 0.0)
    return {t: (n[t], last.get(t, 0.0)) for t in n}


def loop_taken(R):
    """Tickers the loop's own ticker-subreddit snowball (G1) planned or finished."""
    taken = set(((jload(os.path.join(R, "cursors", "company_subs.json"), {}) or {}).get("full_done") or {}))
    for p in glob.glob(os.path.join(R, "loop_*", "plan.json")):
        taken |= {t.upper() for t in (jload(p, {}) or {}).get("company_subs_snowball") or []}
    return taken


def past_yield(reg_path, hist_paths, seed=YIELD_SEED):
    """I3: {TICKER: {leads, keeps, requests, reddit_history_leads, subs, tier}} from (1) data/company_sub_yield.json (earlier runs'
    per-subreddit keeps/leads/requests), (2) the run's source register (company_subs:r/<sub> entries; ticker from the collision
    check or the discovery cache), per subreddit the larger count of the two, and (3) Reddit leads per ticker in the delivery history.
    tier 0 = some yield (leads, keeps or a Reddit history lead), 2 = read before (>= 2 requests) and nothing found, 1 = unknown."""
    per_sub = {}

    def add(sub, t, src, **k):
        if not sub or not t:
            return
        e = per_sub.setdefault(sub.lower(), {"ticker": t.upper(), "leads": 0, "keeps": 0, "requests": 0, "from": []})
        for x in ("leads", "keeps", "requests"):
            e[x] = max(e[x], int(k.get(x) or 0))
        if src not in e["from"]:
            e["from"].append(src)
    for sub, x in ((jload(seed, {}) or {}).get("subs") or {}).items():
        add(x.get("sub") or sub, x.get("ticker"), "earlier_runs", **{k: x.get(k) for k in ("leads", "keeps", "requests")})
    try:
        reg = registry.load_register(reg_path)[0] if reg_path else {}
    except Exception:
        reg = {}
    disc = {s.lower(): t for t, v in ((reg or {}).get("company_subs_discovery") or {}).items() for s in (v.get("subs") or [])}
    for k, e in ((reg or {}).get("sources") or {}).items():
        if k.startswith("company_subs:r/"):
            sub = k.split("r/", 1)[1]
            add(sub, (e.get("check") or {}).get("ticker") or disc.get(sub.lower()), "register",
                **{x: e.get(x) for x in ("leads", "keeps", "requests")})
    hist_reddit = Counter()
    for p in hist_paths:
        if not p or not os.path.exists(p):
            continue
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if not isinstance(r, dict):
                continue
            pid = str(r.get("post_id") or "")
            if r.get("ticker") and (pid.startswith("reddit") or r.get("venue") in ("reddit_archive", "reddit_submission")):
                hist_reddit[r["ticker"].upper()] += 1
    out = {}
    for sub, e in per_sub.items():
        y = out.setdefault(e["ticker"], {"leads": 0, "keeps": 0, "requests": 0, "reddit_history_leads": 0, "subs": {}})
        y["subs"][sub] = {k: e[k] for k in ("leads", "keeps", "requests", "from")}
        for x in ("leads", "keeps", "requests"):
            y[x] += e[x]
    for t, n in hist_reddit.items():
        out.setdefault(t, {"leads": 0, "keeps": 0, "requests": 0, "reddit_history_leads": 0, "subs": {}})["reddit_history_leads"] = n
    for y in out.values():
        y["tier"] = 0 if (y["leads"] or y["keeps"] or y["reddit_history_leads"]) else (2 if y["requests"] >= 2 else 1)
    return out


def order_key(c, yld):
    """I3 queue order: past-yield tier (some yield, unknown, known zero), most past leads, keeps and Reddit history leads, then
    earlier leads (history rows + this run's leads), then recency."""
    y = yld.get(c["ticker"]) or {}
    return (y.get("tier", 1), -y.get("leads", 0), -y.get("keeps", 0), -y.get("reddit_history_leads", 0),
            -(c.get("earlier_leads", 0) + c.get("run_leads", 0)), -(c.get("last_lead") or 0), c["ticker"])


def queue(R, st, by_t, hist, run_cos, only, yld=None):
    """Rebuild the ordered queue of pending companies (state companies entries are created as needed). I3: ordered by order_key."""
    cos = st["companies"]
    for t, (k, last) in hist.items():
        if only and t not in only:
            continue
        if t not in by_t:
            if t not in st["skipped_not_in_universe"]:
                st["skipped_not_in_universe"].append(t)
            continue
        c = cos.setdefault(t, {"ticker": t, "name": by_t[t]["name"], "source": "history", "earlier_leads": k, "last_lead": last, "status": "queued", "subs": {}})
        c["earlier_leads"], c["last_lead"] = k, last
    taken = loop_taken(R)
    now = time.time()
    for t, leads in run_cos.items():
        if (only and t not in only) or t not in by_t:
            continue
        c = cos.setdefault(t, {"ticker": t, "name": by_t[t]["name"], "source": "run", "earlier_leads": 0, "last_lead": now, "status": "queued", "subs": {}})
        c["run_leads"] = leads
        if c["source"] == "run":
            c["last_lead"] = now
    for t, c in cos.items():
        if c["status"] == "queued" and t in taken:
            c["status"] = "taken_by_loop"
    yld = yld if yld is not None else {}
    for c in cos.values():
        y = yld.get(c["ticker"])
        c["past_yield"] = {k: y[k] for k in ("tier", "leads", "keeps", "reddit_history_leads", "requests")} if y else {"tier": 1}
    pend = [c for c in cos.values() if c["status"] in PENDING]
    pend.sort(key=lambda c: order_key(c, yld))
    st["queue"] = [c["ticker"] for c in pend]
    st["pending"] = len(pend)
    return pend


class Writer:
    """Adds the snowball fields to collect._reddit_rec's lines and counts posts per subreddit. I1: general-subreddit ticker-search
    records get collector reddit_ticker_search and no sub_checked (they need company evidence in the text, like any market post)."""

    def __init__(self, fh, sub_state, source, collector=COLLECTOR):
        self.fh, self.ss, self.source, self.collector = fh, sub_state, source, collector

    def write(self, line):
        rec = json.loads(line)
        rec.update({"collector": self.collector, "snowball": self.source})
        if self.collector == COLLECTOR:
            rec["sub_checked"] = True
        self.fh.write(json.dumps(rec, ensure_ascii=False) + "\n"); self.fh.flush()
        self.ss["posts"] = self.ss.get("posts", 0) + 1


def read_company(c, r, st, stats, a, reg_path, found, checked, out, save, mode="first", after_sub=None):
    """I3: mode first = discovery, collision checks and the FIRST PASS of every accepted subreddit (capped at a.first_pass_requests
    each); mode rest = the remainder of every subreddit left at first_pass. Status afterwards: subs_done (own subreddits complete;
    ticker searches pending, phase 3), first_pass (some subreddit has its rest left), partial (a stall or failed check: retried at
    the next start), done / no_subs when ticker searches are off. after_sub() runs after every subreddit (the hand-off)."""
    t = c["ticker"]
    c["status"] = "reading"
    save()
    if t in found:
        subs = found[t]
        if mode == "first":
            c["discovery_reused"] = c.get("discovery_reused", True)
    else:
        subs = collect.discover_subs(r, stats)
        c["discovery_reused"] = False
        if stats.pop("_discover_incomplete", None):
            c["discovery_incomplete"] = True        # read what was found; not cached, so the next start searches again
        else:
            found[t] = subs
            c.pop("discovery_incomplete", None)
            registry.merge_sub_cache(reg_path, {t: subs}, None)
    c["subs_found"] = sorted(set(c.get("subs_found") or []) | set(subs))
    c["siblings"] = sorted(set((stats.get("subs_siblings") or {}).get(t) or []) | {s for s in subs if collect.sibling_of(s, t)})
    stalled, paused = False, False
    first_read_requests = 0
    if not subs:
        c["no_subs"] = True
        c["status"] = "partial" if c.get("discovery_incomplete") else ("no_subs" if a.no_ticker_search else "subs_done")
        return
    for sub in subs:
        if mode == "first" and a.first_pass_requests > 0 and a.company_first_pass_requests > 0 and first_read_requests >= a.company_first_pass_requests:
            paused = True
            break
        ss = c["subs"].setdefault(sub, {"status": None, "check_reused": None, "posts": 0, "requests": 0, "rate_limited": 0, "blocked": 0})
        if ss["status"] in ("done", "rejected", "retired", "check_failed_twice"):
            continue
        if mode == "rest" and ss["status"] not in ("first_pass", None):
            continue
        ck = checked.get(sub.lower())
        if ck is None or (ck.get("ok") and int(ck.get("v") or 1) < collect.COLLISION_CHECK_VERSION):
            ok, hits, read = collect.collision_check(sub, r, stats)
            if ok is None:
                ss["check_error"] = stats.get("last_http_error") or "network/5xx/429"
                ss["status"] = "check_failed_twice" if ss["status"] == "check_failed" else "check_failed"
                stalled = stalled or ss["status"] == "check_failed"
                continue
            ck = checked[sub.lower()] = {"ok": ok, "hits": hits, "read": read, "ticker": t, "sub": sub,
                                         "v": collect.COLLISION_CHECK_VERSION}
            registry.merge_sub_cache(reg_path, None, {sub.lower(): ck})
            ss["check_reused"] = False
        elif ss["check_reused"] is None:
            ss["check_reused"] = True
        if not ck["ok"]:
            ss["status"] = "retired" if ck.get("cached") else "rejected"
            continue
        ss["status"] = "reading"
        seen = set()
        w = Writer(out, ss, c["source"])
        snap = {k: stats.get(k, 0) for k in ("requests", "rate_limited", "blocked")}
        ds = ss.setdefault("depth", reddit_depth.new_state())       # I1: the depth recipe, resumable
        first = mode == "first" and a.first_pass_requests > 0
        if first:
            ds["first_pass_done"] = False
        ok = False
        try:
            ok = reddit_depth.read_sub(sub, st["after"], ds, stats, a.spacing,
                                       lambda kind, x: collect._reddit_rec(kind, x, r, f"sub:{sub}", stats, w, seen), save,
                                       full_max=a.full_max, max_trees=a.max_trees,
                                       first_pass_requests=(min(a.first_pass_requests, a.company_first_pass_requests - first_read_requests)
                                                            if first and a.company_first_pass_requests > 0 else a.first_pass_requests if first else 0))
        finally:
            for k in ("requests", "rate_limited", "blocked"):
                ss[k] += stats.get(k, 0) - snap[k]
            if first:
                ss["first_pass_requests"] = stats.get("requests", 0) - snap["requests"]
                first_read_requests += ss["first_pass_requests"]
                c["first_pass_read_requests"] = c.get("first_pass_read_requests", 0) + ss["first_pass_requests"]
        if ok:
            ss["status"] = "done"
        elif first and ds.get("first_pass_done"):
            ss["status"] = "first_pass"
            paused = True
        else:
            stalled = True
        save()
        if after_sub:
            after_sub()
    if stalled or c.get("discovery_incomplete"):
        c["status"] = "partial"
    elif paused or any((x.get("status") == "first_pass") for x in c["subs"].values()):
        c["status"] = "first_pass"
    else:
        c["status"] = "done" if a.no_ticker_search else "subs_done"


def ticker_search(c, r, st, stats, a, out, save):
    """I1: r/pennystocks, r/Shortsqueeze, r/smallcapstocks searched for this company's ticker (reddit_depth.ticker_search); state in
    c['general'] {sub: {submission|comment: cursor with requests}, '_posts': {sub: n}}. Returns True when done."""
    gs = c.setdefault("general", {})
    posts = gs.setdefault("_posts", {})
    seen = set()

    class _W:
        def __init__(self, sub):
            self.sub = sub

        def write(self, line):
            rec = json.loads(line)
            rec.update({"collector": TICKER_COLLECTOR, "snowball": c["source"]})
            out.write(json.dumps(rec, ensure_ascii=False) + "\n"); out.flush()
            posts[self.sub] = posts.get(self.sub, 0) + 1

    cur = {k: v for k, v in gs.items() if not k.startswith("_")}
    try:
        return reddit_depth.ticker_search(r, st["after"], cur, stats, a.spacing,
                                          lambda sub, kind, x: collect._reddit_rec(kind, x, r, f"ticker:r/{sub}", stats, _W(sub), seen), save)
    finally:
        gs.update(cur)


def run(a):
    R = os.path.abspath(a.run)
    D = os.path.join(R, "snowball")
    os.makedirs(D, exist_ok=True)
    lock = sweep.runlock(D)
    sp = os.path.join(D, "state.json")
    if not lock:
        print(json.dumps({"already_running": True, **summary(jload(sp, {}) or {})}))
        return
    try:
        _run(a, R, D, sp, lock)
    finally:
        sweep.unlock(lock)


def _run(a, R, D, sp, lock):
    cfg = jload(os.path.join(R, "run.json"), {}) or {}
    robots.enforce(R)               # I3: robots.txt read once per host per run (Arctic Shift allows all)
    days = int(cfg.get("days", 90))
    rows = (jload(os.path.join(R, "universe.json"), {"rows": []}) or {}).get("rows") or []
    by_t = {r["ticker"].upper(): r for r in rows}
    st = jload(sp, None) or {"started": collect.now_iso(), "days": days, "after": int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp()),
                              "budget_s": a.max_seconds or BUDGET_S, "seconds": 0.0, "runs": 0, "companies": {}, "skipped_not_in_universe": [],
                              "requests": 0, "rate_limited": 0, "rate_limit_gave_up": 0, "failed_requests": 0, "as_pace_waits": 0}
    if "raw_items_seen" not in st and st.get("requests"):
        st["raw_item_count_incomplete"] = True
    if st.get("running"):
        st["raw_item_count_incomplete"] = True  # prior process ended without final accounting
    st.setdefault("raw_items_seen", 0)
    st.setdefault("raw_item_pages", 0)
    if a.max_seconds:
        st["budget_s"] = a.max_seconds
    for c in st["companies"].values():          # a killed earlier start may have left its per-start marks
        for k in ("_tried_this_start", "_t1", "_t2", "_t3"):
            c.pop(k, None)
        if c.get("status") == "reading_ticker_search":
            c["status"] = "subs_done"
        elif c.get("status") == "reading":     # a start that crashed (e.g. VenueDown) or was killed mid-company: resume it
            c["status"] = "partial"
    st["window_start"] = datetime.fromtimestamp(st["after"], timezone.utc).isoformat(timespec="seconds")
    left = st["budget_s"] - st.get("seconds", 0)
    if cfg.get("started") and cfg.get("time_budget_s"):
        left = min(left, cfg["time_budget_s"] - RUN_END_MARGIN - (time.time() - cfg["started"]))
    hist_paths = [cfg.get("history") or os.path.join(os.path.dirname(R), registry.HISTORY_DEFAULT)]
    hist_paths += [p for p in (a.also or "").split(",") if p]
    st["history_files"] = hist_paths
    hist = history_counts(hist_paths)
    reg_path = cfg.get("sources") or os.path.join(os.path.dirname(R), registry.SOURCES_DEFAULT)
    yld = past_yield(reg_path, hist_paths)          # I3: queue order by past yield
    st["yield_sources"] = {"seed": YIELD_SEED if os.path.exists(YIELD_SEED) else None, "register": reg_path,
                           "tickers_with_yield": sorted((t for t, y in yld.items() if y["tier"] == 0), key=lambda t: (-yld[t]["leads"], -yld[t]["keeps"], t))[:20],
                           "tickers_known_zero": sum(1 for y in yld.values() if y["tier"] == 2)}
    comps = jload(os.path.join(R, "companies.json"), {}) or {}
    run_cos = {} if a.no_run_companies else {t.upper(): c.get("leads", 0) for t, c in comps.items() if c.get("hits", 0) > 0 or c.get("leads", 0) > 0}
    only = {t.strip().upper() for t in (a.tickers or "").split(",") if t.strip()}
    pend = queue(R, st, by_t, hist, run_cos, only, yld)
    if left < 20 or not pend:
        st["stopped"] = "budget spent" if left < 20 else None
        st["phase"] = "idle"
        jsave(sp, st)
        print(json.dumps(summary(st)))
        return
    st["runs"] += 1
    st["running"], st["pid"] = True, os.getpid()
    st["phase"] = "company_subs"
    found, checked = registry.sub_cache(registry.load_register(reg_path)[0])
    stats = {"_deadline": time.time() + left}
    t0 = time.time()
    base = {k: int(st.get(k) or 0) for k in ("requests", "rate_limited", "raw_items_seen", "raw_item_pages")}
    stopped = None
    last_handoff = [0.0]

    def live():
        """I3: counters while running (state.json live), so a drain can report them per loop."""
        cos = list(st["companies"].values())
        st["live"] = {"requests": base["requests"] + int(stats.get("requests") or 0),
                      "rate_limited": base["rate_limited"] + int(stats.get("rate_limited") or 0),
                      "as_timeouts": int(stats.get("as_timeout") or 0), "as_slowdowns": int(stats.get("as_slowdowns") or 0),
                      "as_gap_now": round(collect.as_gap(), 2), "seconds": round(st.get("seconds", 0) + time.time() - t0, 1),
                      "companies_first_pass_done": sum(1 for c in cos if c["status"] in ("first_pass", "subs_done", "reading_ticker_search", "done", "no_subs")),
                      "companies_done": sum(1 for c in cos if c["status"] in ("subs_done", "reading_ticker_search", "done", "no_subs")),
                      "phase": st.get("phase"), "at": collect.now_iso()}

    def handoff(force=False):
        if a.no_handoff or (not force and time.time() - last_handoff[0] < HANDOFF_EVERY):
            return
        last_handoff[0] = time.time()
        try:
            h = hand_off(R)
            if h and h.get("drained"):
                st.setdefault("handoffs", []).append({"loop": h["loop"], "drained": h["drained"], "at": collect.now_iso(),
                                                      "requests": (st.get("live") or {}).get("requests"),
                                                      "seconds": round(time.time() - t0, 1)})
                st["handoffs"] = st["handoffs"][-40:]
        except Exception as e:      # a hand-off problem must not stop the reading; prefilter drains anyway
            st["handoff_error"] = f"{type(e).__name__}: {e}"[:200]

    def save():
        st["heartbeat"] = time.time()
        live()
        for k in ("raw_items_seen", "raw_item_pages"):
            st[k] = base[k] + int(stats.get(k) or 0)
        sweep.touch(lock)
        jsave(sp, st)
        handoff()

    with open(os.path.join(D, "items.jsonl"), "a", encoding="utf-8") as out:
        try:
            while True:
                pend = queue(R, st, by_t, hist, run_cos, only, yld)
                p1 = [c for c in pend if c["status"] in ("queued", "partial") and not c.get("_t1")]
                p2 = [c for c in pend if c["status"] == "first_pass" and not c.get("_t2")]
                p3 = [c for c in pend if c["status"] == "subs_done" and not c.get("_t3")]
                if p1 or p2:
                    st["phase"] = "company_subs"
                    c, mode = (p1[0], "first") if p1 else (p2[0], "rest")
                    c["_t1" if mode == "first" else "_t2"] = True
                    st["current"] = {"ticker": c["ticker"], "pass": mode, "since": collect.now_iso()}
                    read_company(c, by_t[c["ticker"]], st, stats, a, reg_path, found, checked, out, save, mode,
                                 after_sub=lambda: handoff(True))
                elif p3:
                    st["phase"] = "ticker_search"      # I3: only after every company's own subreddits (0 judge keeps so far)
                    c = p3[0]
                    c["_t3"] = True
                    st["current"] = {"ticker": c["ticker"], "pass": "ticker_search", "since": collect.now_iso()}
                    c["status"] = "reading_ticker_search"
                    save()
                    ok = ticker_search(c, by_t[c["ticker"]], st, stats, a, out, save)
                    c["status"] = ("no_subs" if c.get("no_subs") else "done") if ok else "subs_done"
                else:
                    break
                save()
                if not a.no_run_companies:          # this run's judge keeps and leads join while the snowball runs
                    comps = jload(os.path.join(R, "companies.json"), {}) or comps
                    run_cos = {t.upper(): x.get("leads", 0) for t, x in comps.items() if x.get("hits", 0) > 0 or x.get("leads", 0) > 0}
        except budget.VenueDown:
            stopped = "venue_down"
        except budget.Deadline:
            stopped = "max_seconds"
    for c in st["companies"].values():
        tried = [k for k in ("_tried_this_start", "_t1", "_t2", "_t3") if c.pop(k, None)]
        if tried and c["status"] == "reading":
            c["status"] = "partial"
        elif c["status"] == "reading_ticker_search":
            c["status"] = "subs_done"
    st.pop("current", None)
    queue(R, st, by_t, hist, run_cos, only, yld)
    for k in ["requests", "rate_limited", "rate_limit_gave_up", "failed_requests", "as_pace_waits", "network_errors", "as_timeout",
              "as_slowdowns", "as_recoveries"] + [x for x in stats if x.startswith("http_")]:
        st[k] = st.get(k, 0) + int(stats.get(k) or 0)
    st["as_gap_max"] = max(float(st.get("as_gap_max") or 0), float(stats.get("as_gap_max") or 0)) or None
    st["seconds"] = round(st.get("seconds", 0) + time.time() - t0, 1)
    st["stopped"] = stopped
    st["running"] = False
    st["phase"] = "idle"
    st["finished"] = collect.now_iso()
    live()
    for k in ("raw_items_seen", "raw_item_pages"):
        st[k] = base[k] + int(stats.get(k) or 0)
    jsave(sp, st)
    handoff(True)
    jsave(sp, st)
    print(json.dumps(summary(st)))


def busy(R):
    """I3: True while the snowball is reading company subreddits (first pass or rest); sweep.py waits then. False when it is idle,
    in its ticker-search phase, finished, or not running (no fresh run.lock)."""
    D = os.path.join(os.path.abspath(R), "snowball")
    if not sweep.is_running(D):
        return False
    st = jload(os.path.join(D, "state.json"), None)
    if not st:
        return True                       # just started: the queue is being built
    if st.get("running") is False and st.get("finished"):
        return False
    return st.get("phase") in (None, "company_subs")


def open_loop(R):
    """I3: the newest loop folder whose prefilter has not started (plan.json present, no .prefilter_started, no candidates.jsonl)."""
    best = None
    for p in glob.glob(os.path.join(R, "loop_*", "plan.json")):
        L = os.path.dirname(p)
        m = re.match(r"loop_(\d+)$", os.path.basename(L))
        if m and not os.path.exists(os.path.join(L, ".prefilter_started")) and not os.path.exists(os.path.join(L, "candidates.jsonl")):
            if best is None or int(m.group(1)) > best[0]:
                best = (int(m.group(1)), L)
    return best[1] if best else None


def hand_off(R):
    """I3: drain the records found so far into the open loop (prefilter drains the rest). -> {loop, drained, total} or None."""
    L = open_loop(R)
    if not L:
        return None
    d = drain(R, L, only_open=True)
    return {"loop": os.path.basename(L), **d}


def summary(st):
    cos = (st or {}).get("companies") or {}
    after = (st or {}).get("after") or 0
    subs_read, reused, rejected, per_sub = set(), set(), set(), {}
    general = {}
    for c in cos.values():
        sibs = set(c.get("siblings") or [])
        for sub, ss in (c.get("subs") or {}).items():
            if ss.get("status") in ("reading", "done") or ss.get("submission") or ss.get("comment") or ss.get("depth"):
                subs_read.add(sub)
                ds = ss.get("depth") or {}
                per_sub[sub] = {"ticker": c["ticker"], "source": c.get("source"), "posts": ss.get("posts", 0), "requests": ss.get("requests", 0),
                                "status": ss.get("status"), **({"first_pass_requests": ss["first_pass_requests"]} if ss.get("first_pass_requests") is not None else {}),
                                **({"sibling": True} if sub in sibs else {}),
                                **{k: {x: (ss.get(k) or {}).get(x) for x in ("pages", "in_window", "oldest", "complete")} for k in ("submission", "comment") if ss.get(k)},
                                **({"submission": {x: (ds.get("posts") or {}).get(x) for x in ("pages", "in_window", "oldest", "complete")},
                                    **({"comment": {x: (ds.get("full") or {}).get(x) for x in ("pages", "in_window", "oldest", "complete")}} if ds.get("full") else {}),
                                    **reddit_depth.summary(ds, after)} if ds else {})}
            if ss.get("check_reused") and ss.get("status") not in ("rejected", "retired"):
                reused.add(sub)
            if ss.get("status") in ("rejected", "retired"):
                rejected.add(sub)
        gs = c.get("general") or {}
        for sub, kinds in gs.items():                 # I1: company-driven ticker searches in the general subreddits
            if sub.startswith("_") or not isinstance(kinds, dict):
                continue
            g = general.setdefault(sub, {"method": "ticker_search", "tickers": [], "posts": 0, "requests": 0, "comments_read": 0, "posts_read": 0,
                                         "searches": 0, "searches_reached_window_start": 0, "capped": 0, "failed": 0})
            g["tickers"].append(c["ticker"])
            g["posts"] += int((gs.get("_posts") or {}).get(sub, 0))
            for kind, cur in kinds.items():
                if not isinstance(cur, dict):
                    continue
                g["searches"] += 1
                g["requests"] += int(cur.get("requests") or 0)
                g["comments_read" if kind == "comment" else "posts_read"] += int(cur.get("in_window") or 0)
                g["searches_reached_window_start"] += 1 if cur.get("complete") else 0
                g["capped"] += 1 if cur.get("capped") else 0
                g["failed"] += 1 if cur.get("gave_up") or cur.get("stalled") else 0
    for sub, g in general.items():
        g["coverage"] = {"window_start": reddit_depth.iso(after) if after else None,
                         "searches_reaching_window_start": f"{g['searches_reached_window_start']}/{g['searches']}"}
        per_sub[sub] = {**g, "source": "ticker_search"}
    st_ct = Counter(c.get("status") for c in cos.values())
    lv = (st or {}).get("live") or {}
    alive = sweep.heartbeat_alive(st or {})
    return {"companies_from_history": sum(1 for c in cos.values() if c.get("source") == "history"),
            "companies_from_run": sum(1 for c in cos.values() if c.get("source") == "run"),
            "companies_done": st_ct.get("done", 0) + st_ct.get("no_subs", 0), "company_status": dict(st_ct), "pending": (st or {}).get("pending"),
            # I3: own subreddits finished (first pass and rest) / first pass finished; phase; queue head; live counters; hand-offs
            "companies_subs_done": sum(st_ct.get(k, 0) for k in ("subs_done", "done", "no_subs", "reading_ticker_search")),
            "companies_first_pass_done": sum(st_ct.get(k, 0) for k in ("first_pass", "subs_done", "done", "no_subs", "reading_ticker_search")),
            "phase": (st or {}).get("phase"), "queue_head": ((st or {}).get("queue") or [])[:10],
            "yield_order": (st or {}).get("yield_sources"), "live": lv or None,
            "handoffs": len((st or {}).get("handoffs") or []), "first_handoff": ((st or {}).get("handoffs") or [None])[0],
            "skipped_not_in_universe": len((st or {}).get("skipped_not_in_universe") or []),
            "subs_read": len(subs_read), "subs_reused_from_register": len(reused),
            "discovery_reused_from_register": sum(1 for c in cos.values() if c.get("discovery_reused")),
            "subs_rejected_collision": len(rejected), "posts": sum(x["posts"] for x in per_sub.values()),
            "requests": lv.get("requests") if alive and lv else (st or {}).get("requests"),
            "rate_limited": lv.get("rate_limited") if alive and lv else (st or {}).get("rate_limited"),
            "as_timeouts": (st or {}).get("as_timeout"), "as_slowdowns": (st or {}).get("as_slowdowns"), "as_gap_max": (st or {}).get("as_gap_max"),
            "seconds": lv.get("seconds") if alive and lv else (st or {}).get("seconds"),
            "budget_s": (st or {}).get("budget_s"), "runs": (st or {}).get("runs"), "stopped": (st or {}).get("stopped"),
            "running": sweep.heartbeat_alive(st or {}), "window_start": (st or {}).get("window_start"),
            "methods": dict(Counter(x.get("method") or "unknown" for x in per_sub.values())),
            "siblings_found": {c["ticker"]: c["siblings"] for c in cos.values() if c.get("siblings")},
            "siblings_read": sorted(s for s, x in per_sub.items() if x.get("sibling")),
            "per_sub": per_sub}


def drain(R, L, only_open=False):
    """Hand records not yet given to a loop to LOOP/cand_company_subs_snowball.jsonl; per-subreddit request and post deltas to
    LOOP/collect_stats/company_subs_snowball.json. Returns {drained, total}."""
    R, L = os.path.abspath(R), os.path.abspath(L)
    D = os.path.join(R, "snowball")
    src = os.path.join(D, "items.jsonl")
    if not os.path.exists(src):
        return {"drained": 0, "total": 0, "snowball": "not started"}
    lk = os.path.join(D, "drain.lock")          # I3: the snowball hands off to the open loop itself; prefilter drains too
    fd = collect._lock_acquire(lk, 20)
    try:
        if only_open and (os.path.exists(os.path.join(L, ".prefilter_started")) or os.path.exists(os.path.join(L, "candidates.jsonl"))):
            # I3: the loop's prefilter began while this hand-off waited for the lock; its records go to the next loop instead
            return {"drained": 0, "total": int((jload(os.path.join(D, "drained.json"), {}) or {}).get("total", 0)), "closed": True}
        return _drain(R, L, D, src)
    finally:
        collect._lock_release(fd, lk)


def _drain(R, L, D, src):
    dp = os.path.join(D, "drained.json")
    dd = jload(dp, {}) or {}
    off = int(dd.get("offset", 0))
    with open(src, "rb") as fh:                 # I3: read from the last offset only (the file grows to many MB)
        fh.seek(off)
        raw = fh.read()
    cut = raw.rfind(b"\n") + 1
    chunk = raw[:cut] if cut > 0 else b""
    end = off + cut
    n = 0
    if chunk:
        with open(os.path.join(L, f"cand_{CAND_NAME}.jsonl"), "a", encoding="utf-8") as f:
            for line in chunk.decode("utf-8", "replace").splitlines():
                if line.strip():
                    f.write(line + "\n"); n += 1
    st = jload(os.path.join(D, "state.json"), {}) or {}
    prev = dd.get("per_sub") or {}
    now, delta = {}, {}
    gnow = {}
    for c in (st.get("companies") or {}).values():
        for sub, ss in (c.get("subs") or {}).items():
            cur = {k: int(ss.get(k) or 0) for k in ("requests", "rate_limited", "blocked", "posts")}
            now[sub] = cur
            d = {k: cur[k] - int((prev.get(sub) or {}).get(k, 0)) for k in cur}
            if any(d.values()):
                delta[sub] = {**d, "ticker": c["ticker"]}
        gs = c.get("general") or {}             # I1: ticker searches in the general subreddits (register: reddit:r/<sub>)
        for sub, kinds in gs.items():
            if sub.startswith("_") or not isinstance(kinds, dict):
                continue
            g = gnow.setdefault(sub, {"requests": 0, "rate_limited": 0, "blocked": 0, "posts": 0})
            for cur in kinds.values():
                if isinstance(cur, dict):
                    for k in ("requests", "rate_limited", "blocked"):
                        g[k] += int(cur.get(k) or 0)
            g["posts"] += int((gs.get("_posts") or {}).get(sub, 0))
    gprev = dd.get("ticker_search") or {}
    gdelta = {}
    for sub, cur in gnow.items():
        d = {k: cur[k] - int((gprev.get(sub) or {}).get(k, 0)) for k in cur}
        if any(d.values()):
            gdelta[sub] = d
    for fname, dl in ((CAND_NAME, delta), (TICKER_COLLECTOR, gdelta)):
        if not (dl or fname == CAND_NAME):
            continue
        cs_path = os.path.join(L, "collect_stats", f"{fname}.json")
        cs = jload(cs_path, {}) or {"venue": fname, "requests": 0, "rate_limited": 0, "blocked": 0, "written": 0, "per_sub_stats": {}}
        if fname == CAND_NAME:          # I3: the background step's live counters at this drain (deliver reports them per loop)
            lv, ob = st.get("live") or {}, cs.get("background") or {}
            cs["background"] = {"requests_total": lv.get("requests", st.get("requests")), "rate_limited_total": lv.get("rate_limited", st.get("rate_limited")),
                                "companies_done": lv.get("companies_done"), "companies_first_pass_done": lv.get("companies_first_pass_done"),
                                "phase": st.get("phase"), "posts_handed_this_loop": int(ob.get("posts_handed_this_loop", 0)) + n,
                                "handed_total": int(dd.get("total", 0)) + n, "drains": int(ob.get("drains", 0)) + 1,
                                "first_drain_at": ob.get("first_drain_at") or collect.now_iso(), "last_drain_at": collect.now_iso()}
        for sub, d in dl.items():
            ps = cs["per_sub_stats"].setdefault(sub, {"requests": 0, "rate_limited": 0, "blocked": 0, "posts": 0, **({"ticker": d["ticker"]} if d.get("ticker") else {})})
            for k in ("requests", "rate_limited", "blocked", "posts"):
                ps[k] += d[k]; cs[k if k != "posts" else "written"] = cs.get(k if k != "posts" else "written", 0) + d[k]
        jsave(cs_path, cs)
    total = int(dd.get("total", 0)) + n
    jsave(dp, {"offset": max(off, end), "total": total, "per_sub": {**prev, **now}, "ticker_search": {**gprev, **gnow}, "last_loop": os.path.basename(L)})
    return {"drained": n, "total": total}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); spp = ap.add_subparsers(dest="cmd", required=True)
    p = spp.add_parser("run"); p.add_argument("--run", required=True); p.add_argument("--max-seconds", type=int, default=0)
    p.add_argument("--spacing", type=float, default=1.5); p.add_argument("--also", default=""); p.add_argument("--tickers", default="")
    p.add_argument("--no-run-companies", action="store_true")
    p.add_argument("--full-max", type=int, default=reddit_depth.FULL_MAX, help="I1: read every comment below this many comments in the window")
    p.add_argument("--max-trees", type=int, default=reddit_depth.MAX_TREES, help="I1: thread trees read per large subreddit")
    p.add_argument("--no-ticker-search", action="store_true", help="I1: skip the ticker searches in r/pennystocks, r/Shortsqueeze, r/smallcapstocks")
    p.add_argument("--first-pass-requests", type=int, default=FIRST_PASS_REQUESTS, help="I3: requests per subreddit in the first pass (0: no first pass)")
    p.add_argument("--company-first-pass-requests", type=int, default=COMPANY_FIRST_PASS_REQUESTS, help="total subreddit reading requests per company in the first pass")
    p.add_argument("--no-handoff", action="store_true", help="I3: do not hand records to the open loop while running (prefilter still drains)")
    q = spp.add_parser("drain"); q.add_argument("--run", required=True); q.add_argument("--loop", required=True)
    s = spp.add_parser("status"); s.add_argument("--run", required=True)
    y = spp.add_parser("order"); y.add_argument("--run", required=True)      # I3: the queue order and the past yield used
    a = ap.parse_args()
    if a.cmd == "run":
        a.spacing = max(1.5, a.spacing)
        if a.company_first_pass_requests < 0:
            ap.error("--company-first-pass-requests must be nonnegative")
        run(a)
    elif a.cmd == "drain":
        print(json.dumps(drain(a.run, a.loop)))
    elif a.cmd == "order":
        R = os.path.abspath(a.run)
        cfg = jload(os.path.join(R, "run.json"), {}) or {}
        hp = [cfg.get("history") or os.path.join(os.path.dirname(R), registry.HISTORY_DEFAULT)]
        yl = past_yield(cfg.get("sources") or os.path.join(os.path.dirname(R), registry.SOURCES_DEFAULT), hp)
        st0 = {"companies": {}, "skipped_not_in_universe": []}
        by = {r["ticker"].upper(): r for r in ((jload(os.path.join(R, "universe.json"), {"rows": []}) or {}).get("rows") or [])}
        pq = queue(R, st0, by, history_counts(hp), {}, set(), yl)
        print(json.dumps([{"ticker": c["ticker"], "past_yield": c["past_yield"], "earlier_leads": c.get("earlier_leads")} for c in pq[:30]]))
    else:
        print(json.dumps(summary(jload(os.path.join(os.path.abspath(a.run), "snowball", "state.json"), {}) or {})))
