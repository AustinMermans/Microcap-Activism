"""I2: NEW VENUES IN THE PER-COMPANY SNOWBALL (venue probe 2026-10-23: results/venue_probe/RANKING.md items 3-6). A third background
step beside the r/pennystocks sweep and the Reddit history snowball, started and resumed by state.py pick (ensure_background), with
its own time budget. It reads the same companies as the Reddit snowball (snowball.py): every company with a delivered lead in the
delivery history that is in this run's universe, and this run's keep/lead companies, most earlier leads first, then the newest lead.
A company is read here AFTER its Reddit work (I1): when snowball.py has finished it (done / no_subs / partial / taken_by_loop; I3: or
its company subreddits had their first pass: first_pass / subs_done, since the rest and the ticker searches come much later) or the
Reddit snowball is not running and has no budget or nothing pending. Different hosts, so it runs beside the one Arctic Shift stream.

Per company (leads-collect/scripts/snowvenues.py has the fetch methods and the robots notes):
  substack           '$TICKER' and company-name searches (2 pages each), Notes, posts and post comments that name the company, in window
  wallstreet_online  the company's German thread (stock page found by name slug, ticker checked), newest page + up to two 500-post
                     pages back to the window start; only posts with a German or English complaint keyword
  bluesky            '$TICKER' and name searches; only posts matching \\$TICKER\\b; authors with 4+ hits across tickers (and the probe's
                     bot list) are dropped at hand-over (collector bluesky_filtered, venue bluesky)
Market-wide, once per run: change.org /topic/wallstreet-en-us petitions naming a universe company (cashtag or full name), plus petition
URLs the orchestrator found with its web search (changeorg-add); each petition's starter text (when created in the window) and its
in-window supporter comments are posts. For the companies read, the step suggests web-search queries (changeorg_queries, at most 10 a
run) that the orchestrator runs with its WebSearch tool and answers with changeorg-add.

Every request: robots.txt of the host first (robots.py; disallowed URLs are never requested, counted robots_disallowed), honest
User-Agent, 2-3 s spacing per host, 403/429 cool that host only and are never worked around. No identity work.
New-venue posts are non-StockTwits sites: exempt from the ranker cut within the existing 150-per-loop cap (ranker.py), judged and
gated like every other post (gates and judge unchanged; verify_leads.py re-fetches them through snowvenues.live_copy).

  run    python snowball_venues.py run --run RUN [--max-seconds 600] [--tickers T1,T2] [--venues substack,wallstreet_online,bluesky,changeorg]
                [--no-wait-reddit] [--no-run-companies] [--pages 2]
         Writes RUN/venues/items.jsonl, RUN/venues/bsky_held.jsonl and RUN/venues/state.json. Resumable (one process; RUN/venues/run.lock).
  drain  python snowball_venues.py drain --run RUN --loop LOOP   (state.py prefilter calls it) -> LOOP/cand_snowball_venues.jsonl and
         LOOP/collect_stats/<collector>.json (requests, blocked, robots_disallowed, written per venue since the last drain)
  changeorg-add  python snowball_venues.py changeorg-add --run RUN [--query Q] [--url https://www.change.org/p/<slug> ...] [--ticker T]
         Marks a suggested query as searched and queues petition URLs (read at the next start of the step).
  status python snowball_venues.py status --run RUN
"""
import argparse, json, os, sys, time
from collections import Counter
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SK, "leads-collect", "scripts"))
sys.path.insert(0, os.path.join(SK, "leads-verify", "scripts"))
import budget  # noqa: E402
import registry  # noqa: E402
import robots  # noqa: E402
import snowvenues as sv  # noqa: E402
import sweep  # noqa: E402
from sweep import jload, jsave  # noqa: E402

BUDGET_S = 600                    # its own budget, separate from the Reddit snowball's 1200 s
RUN_END_MARGIN = 300
PER_COMPANY = ("substack", "wallstreet_online", "bluesky")
ALL_VENUES = PER_COMPANY + ("changeorg",)
CAND_NAME = "snowball_venues"
MAX_QUERIES = 10                  # change.org web-search suggestions per run
MAX_TOPIC_PETITIONS = 15
STAT_KEYS = ("requests", "ok", "blocked", "rate_limited", "rate_limit_gave_up", "robots_disallowed", "failed_requests", "errors")
REDDIT_DONE = ("done", "no_subs", "partial", "taken_by_loop", "first_pass", "subs_done", "reading_ticker_search")   # I3: a first pass is enough


def _ts(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def new_state(days):
    after = datetime.now(timezone.utc) - timedelta(days=days)
    return {"started": sv.now_iso(), "days": days, "after_iso": after.isoformat(timespec="seconds"), "budget_s": BUDGET_S, "seconds": 0.0,
            "runs": 0, "companies": {}, "venue_stats": {v: {"posts": 0, "companies": 0, "raw_items_seen": 0, "raw_item_pages": 0} for v in ALL_VENUES}, "wo_threads": {},
            "changeorg": {"topic_done": False, "slugs_read": [], "urls_done": [], "queries": [], "queries_done": []},
            "bsky_authors": {}, "skipped_not_in_universe": []}


def reddit_eligible(R):
    """Tickers whose Reddit work (snowball.py) is finished, or None when every company is eligible (Reddit snowball idle or absent)."""
    sp = os.path.join(R, "snowball", "state.json")
    st = jload(sp, None)
    if not st:
        return None
    running = sweep.is_running(os.path.join(R, "snowball"))
    spent = st.get("budget_s", 1200) - st.get("seconds", 0) < 20
    if not running and (spent or not st.get("pending") or st.get("stopped")):
        return None
    return {t for t, c in (st.get("companies") or {}).items() if c.get("status") in REDDIT_DONE}


def queue(R, st, by_t, a):
    import snowball
    cfg = jload(os.path.join(R, "run.json"), {}) or {}
    hist_paths = [cfg.get("history") or os.path.join(os.path.dirname(R), registry.HISTORY_DEFAULT)]
    hist = snowball.history_counts(hist_paths)
    comps = {} if a.no_run_companies else (jload(os.path.join(R, "companies.json"), {}) or {})
    only = {t.strip().upper() for t in (a.tickers or "").split(",") if t.strip()}
    cos = st["companies"]
    for t, (k, last) in hist.items():
        if only and t not in only:
            continue
        if t not in by_t:
            if t not in st["skipped_not_in_universe"]:
                st["skipped_not_in_universe"].append(t)
            continue
        c = cos.setdefault(t, {"ticker": t, "name": by_t[t]["name"], "source": "history", "status": "queued", "venues": {}, "posts": {}})
        if c.get("source") == "changeorg":     # first seen through a petition: still read on the per-company venues
            c.update(source="history", status="queued")
        c["earlier_leads"], c["last_lead"] = k, last
    now = time.time()
    for t, c0 in comps.items():
        t = t.upper()
        if (only and t not in only) or t not in by_t or not (c0.get("hits", 0) > 0 or c0.get("leads", 0) > 0):
            continue
        c = cos.setdefault(t, {"ticker": t, "name": by_t[t]["name"], "source": "run", "status": "queued", "venues": {}, "posts": {},
                               "earlier_leads": 0, "last_lead": now})
        if c.get("source") == "changeorg":     # first seen through a petition: still read on the per-company venues
            c.update(source="run", status="queued", earlier_leads=c.get("earlier_leads", 0), last_lead=c.get("last_lead") or now)
        c["run_leads"] = c0.get("leads", 0)
    for t in only:                       # smoke tests: listed tickers in the universe even without history
        if t in by_t and t not in cos:
            cos[t] = {"ticker": t, "name": by_t[t]["name"], "source": "listed", "status": "queued", "venues": {}, "posts": {},
                      "earlier_leads": 0, "last_lead": now}
    pend = [c for c in cos.values() if c["status"] in ("queued", "partial")]
    pend.sort(key=lambda c: (-(c.get("earlier_leads", 0) + c.get("run_leads", 0)), -(c.get("last_lead") or 0), c["ticker"]))
    st["pending"] = len(pend)
    return pend


class Out:
    """Writes records; Bluesky posts go to the held file (bot filter at hand-over) and count their author."""

    def __init__(self, D, st):
        self.items = open(os.path.join(D, "items.jsonl"), "a", encoding="utf-8")
        self.held = open(os.path.join(D, "bsky_held.jsonl"), "a", encoding="utf-8")
        self.st = st

    def writer(self, venue, c):
        def w(rec):
            fh = self.held if venue == "bluesky" else self.items
            fh.write(json.dumps({**rec, "snowball": c["source"]}, ensure_ascii=False) + "\n"); fh.flush()
            c["posts"][venue] = c["posts"].get(venue, 0) + 1
            self.st["venue_stats"][venue]["posts"] = self.st["venue_stats"][venue].get("posts", 0) + 1
            if venue == "bluesky":
                a = (rec.get("author") or "").lower()
                self.st["bsky_authors"][a] = self.st["bsky_authors"].get(a, 0) + 1
        return w

    def close(self):
        self.items.close(); self.held.close()


def _merge(st, v, stats):
    vs = st["venue_stats"].setdefault(v, {"posts": 0, "companies": 0})
    if stats.get("raw_item_count_incomplete"):
        vs["raw_item_count_incomplete"] = True
    for k, x in stats.items():
        if k.startswith("_") or not isinstance(x, (int, float)) or isinstance(x, bool):
            continue
        vs[k] = vs.get(k, 0) + x
    for ex in stats.get("robots_examples") or []:
        e = vs.setdefault("robots_examples", [])
        if len(e) < 5 and ex not in e:
            e.append(ex)


def changeorg_step(st, by_t, rows, out, deadline, R):
    """Topic page once per run, then queued petition URLs. Each petition is assigned to the companies it names (or the given ticker)."""
    co = st["changeorg"]
    stats = {"_deadline": deadline}
    targets = []
    try:
        if not co.get("topic_done"):
            slugs = sv.co_topic_slugs(stats)
            targets += [(s, None) for s in slugs[:MAX_TOPIC_PETITIONS]]
            co["topic_done"] = True
            co["topic_slugs"] = len(slugs)
        for line in sweep.jload(os.path.join(R, "venues", "changeorg_urls.json"), []) or []:
            if line.get("url") not in co["urls_done"]:
                targets.append((sv.co_slug(line["url"]), line.get("ticker")))
                co["urls_done"].append(line["url"])
        for slug, tk in targets:
            if not slug or slug in co["slugs_read"]:
                continue
            p = sv.co_fetch(slug, stats)
            co["slugs_read"].append(slug)
            if not p:
                continue
            hit = [by_t[tk.upper()]] if tk and tk.upper() in by_t else sv.co_match(p, rows)[:2]
            if not hit:
                sv._bump(stats, "petitions_no_universe_company")
                continue
            for row in hit:
                c = st["companies"].setdefault(row["ticker"].upper(), {"ticker": row["ticker"].upper(), "name": row["name"], "source": "changeorg",
                                                                        "status": "done", "venues": {}, "posts": {}})
                sv.changeorg_petition(p, row, st["after_iso"], out.writer("changeorg", c), stats)
    finally:
        _merge(st, "changeorg", stats)


def suggest_queries(st):
    co = st["changeorg"]
    have = set(co["queries"]) | set(co["queries_done"])
    for c in st["companies"].values():
        if len(have) >= MAX_QUERIES:
            break
        if c["status"] != "done" or c.get("source") == "changeorg":
            continue
        q = f'site:change.org "{sv.core_name(c["name"])}" shareholders'
        if q not in have:
            co["queries"].append(q); have.add(q)


def read_company(c, by_t, st, out, venues, deadline, a):
    row = by_t[c["ticker"]]
    for v in PER_COMPANY:
        if v not in venues or c["venues"].get(v) == "done":
            continue
        stats = {"_deadline": deadline}
        try:
            if v == "substack":
                sv.substack_company(row, st["after_iso"], stats, out.writer(v, c), pages=a.pages)
            elif v == "wallstreet_online":
                sv.wallstreet_company(row, st["after_iso"], stats, out.writer(v, c), st["wo_threads"])
            elif v == "bluesky":
                sv.bluesky_company(row, st["after_iso"], stats, out.writer(v, c))
            c["venues"][v] = "done"
            st["venue_stats"][v]["companies"] = st["venue_stats"][v].get("companies", 0) + 1
        except budget.Deadline:            # (VenueDown is a Deadline) stops the step; the venue is retried at the next start
            raise
        except Exception as ex:            # a malformed page or item: recorded, so one company cannot crash the step at every start
            sv._bump(stats, "errors")
            c["venues"][v] = "error"
            c.setdefault("errors", {})[v] = f"{type(ex).__name__}: {str(ex)[:120]}"
        finally:
            _merge(st, v, stats)
    c["status"] = "done" if all(c["venues"].get(v) in ("done", "error") for v in PER_COMPANY if v in venues) else "partial"


def run(a):
    R = os.path.abspath(a.run)
    D = os.path.join(R, "venues")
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
    rows = (jload(os.path.join(R, "universe.json"), {"rows": []}) or {}).get("rows") or []
    by_t = {r["ticker"].upper(): r for r in rows}
    st = jload(sp, None) or new_state(int(cfg.get("days", 90)))
    for v in ALL_VENUES:
        vs = st["venue_stats"].setdefault(v, {})
        if "raw_items_seen" not in vs and vs.get("requests"):
            vs["raw_item_count_incomplete"] = True
        if st.get("running"):
            vs["raw_item_count_incomplete"] = True
        vs.setdefault("raw_items_seen", 0)
        vs.setdefault("raw_item_pages", 0)
    if a.max_seconds:
        st["budget_s"] = a.max_seconds
    for c in st["companies"].values():          # a killed earlier start may have left its per-start marks
        c.pop("_tried", None)
    qd = jload(os.path.join(D, "changeorg_queries_done.json"), []) or []
    st["changeorg"]["queries_done"] = sorted(set(st["changeorg"].get("queries_done") or []) | set(qd))
    venues =[v.strip() for v in (a.venues or ",".join(ALL_VENUES)).split(",") if v.strip()]
    left = st["budget_s"] - st.get("seconds", 0)
    if cfg.get("started") and cfg.get("time_budget_s"):
        left = min(left, cfg["time_budget_s"] - RUN_END_MARGIN - (time.time() - cfg["started"]))
    pend = queue(R, st, by_t, a)
    if left < 20:
        st["stopped"] = "budget spent"
        jsave(sp, st); print(json.dumps(summary(st))); return
    robots.enforce(R)              # robots.txt cached for the run (RUN/robots_cache.json)
    st["runs"] += 1
    st["running"], st["pid"] = True, os.getpid()
    deadline = time.time() + left
    t0 = time.time()
    stopped, waited = None, 0

    def save():
        st["heartbeat"] = time.time()
        sweep.touch(lock)
        jsave(sp, st)

    out = Out(D, st)
    try:
        if "changeorg" in venues:
            changeorg_step(st, by_t, rows, out, deadline, R)
            save()
        while True:
            pend = queue(R, st, by_t, a)
            elig = None   # I3 fix: the new venues use other hosts, so they no longer wait for a company's Reddit work (I2 live: 1 company read per venue); --no-wait-reddit kept for compatibility
            ready = [c for c in pend if (elig is None or c["ticker"] in elig) and not c.get("_tried")]
            if not ready:
                waited = len(pend)
                break
            c = ready[0]
            c["_tried"] = True
            read_company(c, by_t, st, out, venues, deadline, a)
            save()
    except budget.VenueDown:
        stopped = "venue_down"
    except budget.Deadline:
        stopped = "max_seconds"
    finally:
        out.close()
    for c in st["companies"].values():
        if c.pop("_tried", None) and c["status"] == "queued":
            c["status"] = "partial"
    suggest_queries(st)
    queue(R, st, by_t, a)
    st["waiting_for_reddit"] = waited
    st["seconds"] = round(st.get("seconds", 0) + time.time() - t0, 1)
    st["stopped"] = stopped
    st["running"] = False
    st["finished"] = sv.now_iso()
    jsave(sp, st)
    print(json.dumps(summary(st)))


def summary(st):
    cos = (st or {}).get("companies") or {}
    vs = (st or {}).get("venue_stats") or {}
    co = (st or {}).get("changeorg") or {}
    return {"companies": len(cos), "company_status": dict(Counter(c.get("status") for c in cos.values())), "pending": (st or {}).get("pending"),
            "waiting_for_reddit": (st or {}).get("waiting_for_reddit"), "seconds": (st or {}).get("seconds"), "budget_s": (st or {}).get("budget_s"),
            "runs": (st or {}).get("runs"), "stopped": (st or {}).get("stopped"), "running": sweep.heartbeat_alive(st or {}),
            "window_start": (st or {}).get("after_iso"),
            "per_venue": {v: {k: x.get(k, 0) for k in ("requests", "posts", "companies", "blocked", "rate_limited", "robots_disallowed", "failed_requests")}
                          for v, x in vs.items()},
            "changeorg": {"topic_slugs": co.get("topic_slugs"), "petitions_read": len(co.get("slugs_read") or []),
                          "queries_pending": [q for q in co.get("queries") or [] if q not in (co.get("queries_done") or [])],
                          "queries_done": len(co.get("queries_done") or [])},
            "wallstreet_threads": {t: x.get("tslug") for t, x in ((st or {}).get("wo_threads") or {}).items() if x.get("tid")}}


def drain(R, L):
    """Hand new records to LOOP/cand_snowball_venues.jsonl (Bluesky posts by authors with 4+ hits across tickers, or on the probe's bot
    list, are dropped here) and per-venue request deltas to LOOP/collect_stats/<collector>.json."""
    R, L = os.path.abspath(R), os.path.abspath(L)
    D = os.path.join(R, "venues")
    st = jload(os.path.join(D, "state.json"), {}) or {}
    if not st:
        return {"drained": 0, "venues": "not started"}
    dp = os.path.join(D, "drained.json")
    dd = jload(dp, {}) or {}
    written, dropped_bots = Counter(), 0
    authors = st.get("bsky_authors") or {}
    offs = dict(dd.get("offsets") or {})
    with open(os.path.join(L, f"cand_{CAND_NAME}.jsonl"), "a", encoding="utf-8") as f:
        for fname in ("items.jsonl", "bsky_held.jsonl"):
            src = os.path.join(D, fname)
            if not os.path.exists(src):
                continue
            raw = open(src, "rb").read()
            off, end = int(offs.get(fname, 0)), raw.rfind(b"\n") + 1
            for line in (raw[off:end] if end > off else b"").decode("utf-8", "replace").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                if r.get("venue") == "bluesky":
                    au = (r.get("author") or "").lower()
                    if au in sv.BOT_DENY or authors.get(au, 0) >= sv.BSKY_BOT_HITS:
                        dropped_bots += 1
                        continue
                f.write(line + "\n")
                written[r.get("collector") or r.get("venue")] += 1
            offs[fname] = max(off, end)
    prev = dd.get("stats") or {}
    now = {v: {k: int((st.get("venue_stats") or {}).get(v, {}).get(k, 0)) for k in ("requests", "blocked", "rate_limited", "robots_disallowed", "failed_requests")}
           for v in ALL_VENUES}
    for v in ALL_VENUES:
        col = sv.COLLECTOR[v]
        d = {k: now[v][k] - int((prev.get(v) or {}).get(k, 0)) for k in now[v]}
        if not any(d.values()) and not written[col]:
            continue
        cs_path = os.path.join(L, "collect_stats", f"{col}.json")
        cs = jload(cs_path, {}) or {"venue": col, "requests": 0, "blocked": 0, "rate_limited": 0, "robots_disallowed": 0, "written": 0}
        for k, x in d.items():
            cs[k] = cs.get(k, 0) + x
        cs["written"] = cs.get("written", 0) + written[col]
        if col == "bluesky_filtered":
            cs["dropped_bot_authors"] = cs.get("dropped_bot_authors", 0) + dropped_bots
        cs["block_rate"] = round(cs["blocked"] / cs["requests"], 3) if cs.get("requests") else 0.0
        jsave(cs_path, cs)
    total = int(dd.get("total", 0)) + sum(written.values())
    jsave(dp, {"offsets": offs, "stats": now, "total": total, "dropped_bot_authors": int(dd.get("dropped_bot_authors", 0)) + dropped_bots,
               "last_loop": os.path.basename(L)})
    return {"drained": sum(written.values()), "by_collector": dict(written), "bluesky_bot_posts_dropped": dropped_bots, "total": total}


def changeorg_add(a):
    R = os.path.abspath(a.run)
    D = os.path.join(R, "venues")
    os.makedirs(D, exist_ok=True)
    p = os.path.join(D, "changeorg_urls.json")
    urls = jload(p, []) or []
    added, bad = [], []
    for u in a.url or []:
        s = sv.co_slug(u)
        if not s:
            bad.append(u); continue
        u = f"{sv.CO}/p/{s}"
        if u not in [x["url"] for x in urls]:
            urls.append({"url": u, "ticker": (a.ticker or "").upper() or None, "query": a.query, "added": sv.now_iso()}); added.append(u)
    jsave(p, urls)
    if a.query:          # the state file belongs to the running step; record answered queries beside it
        qp = os.path.join(D, "changeorg_queries_done.json")
        qd = jload(qp, []) or []
        if a.query not in qd:
            qd.append(a.query)
        jsave(qp, qd)
        sp = os.path.join(D, "state.json")
        st = jload(sp, None)
        if st and not sweep.is_running(D):
            st["changeorg"]["queries_done"] = sorted(set(st["changeorg"].get("queries_done") or []) | set(qd))
            jsave(sp, st)
    print(json.dumps({"added": added, "not_petition_urls": bad, "queued": len(urls)}))


def pending_queries(R):
    D = os.path.join(os.path.abspath(R), "venues")
    st = jload(os.path.join(D, "state.json"), {}) or {}
    done = set(jload(os.path.join(D, "changeorg_queries_done.json"), []) or []) | set((st.get("changeorg") or {}).get("queries_done") or [])
    return [q for q in (st.get("changeorg") or {}).get("queries") or [] if q not in done]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); spp = ap.add_subparsers(dest="cmd", required=True)
    p = spp.add_parser("run"); p.add_argument("--run", required=True); p.add_argument("--max-seconds", type=int, default=0)
    p.add_argument("--tickers", default=""); p.add_argument("--venues", default=""); p.add_argument("--pages", type=int, default=2)
    p.add_argument("--no-wait-reddit", action="store_true", help="read companies without waiting for their Reddit work (smoke tests)")
    p.add_argument("--no-run-companies", action="store_true")
    q = spp.add_parser("drain"); q.add_argument("--run", required=True); q.add_argument("--loop", required=True)
    c = spp.add_parser("changeorg-add"); c.add_argument("--run", required=True); c.add_argument("--url", action="append")
    c.add_argument("--ticker", default=""); c.add_argument("--query", default="")
    s = spp.add_parser("status"); s.add_argument("--run", required=True)
    a = ap.parse_args()
    if a.cmd == "run":
        run(a)
    elif a.cmd == "drain":
        print(json.dumps(drain(a.run, a.loop)))
    elif a.cmd == "changeorg-add":
        changeorg_add(a)
    else:
        st = jload(os.path.join(os.path.abspath(a.run), "venues", "state.json"), {}) or {}
        print(json.dumps({**summary(st), "changeorg_queries": pending_queries(a.run)}))
