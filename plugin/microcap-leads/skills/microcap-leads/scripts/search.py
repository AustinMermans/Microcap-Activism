"""Search for the staged judge: collect live posts (or re-screen another round's live pool), screen them for free, cut tier-0 chunks.
Three entry points share one pipeline.

  seed    python search.py seed --round DIR --slice i/n [--venues stocktwits,reddit_archive,ihub,stockhouse,tradingview] [--activism LIST|none]
                            [--non-us LIST] [--exclude-authors f] [--exclude-ids f] [--days 90] [--pages 3] [--max-tickers 0]
                            [--venue-budget 360] [--total-budget 720] [--snapshot universe_full.json]
          Universe slice from the live yfinance screener (leads-universe/scripts/universe.py; or --snapshot, same slicing rule), minus
          activist and non-U.S. companies, then every venue collects at once (one thread per venue, each paced on its own).
          C1 time budget: each venue stops at --venue-budget seconds (default 6 min) and every venue stops when the whole seed search
          (universe included) reaches --total-budget (default 12 min); records written before the stop are kept, and the venue's
          stats say stopped_at_deadline. HTTP 429: <= 20 s back-off, 3 tries, then the request is given up and counted.
  pool    python search.py pool --round DIR [--pool SRC] [--activism LIST|none] [--exclude-authors f] [--exclude-ids f] [--chunk-size 600]
          No requests. Copies SRC/universe.json and SRC/candidates.jsonl (read-only; default SRC = <round>/../../B1/<round basename>, node B1's
          run of the same generation; SRC/stages/search.json must exist unless --allow-partial), drops activist companies, then the shared
          pipeline below. Used to compare tier-0 cost on the same pool as B1.
  expand  python search.py expand --round DIR [--venues stocktwits,reddit_archive,company_subs,ihub,stockhouse,tradingview,bluesky] [--activism LIST|none]
                            [--non-us LIST] [--exclude-authors f] [--exclude-ids f] [--st-pages 25] [--st-budget 700] [--board-pages 20]
                            [--arch-pages 120] [--sub-pages 9] [--venue-budget 480] [--total-budget 480]
          Snowball on every venue except PullPush (removed in C1). Seeds = every company with a delivered lead in DIR/leads.json, from ANY site.
          Deep pulls at those companies: StockTwits paged back to the window start (within --st-budget requests, the API allows about 800 an
          hour), Reddit = Arctic Shift market-subreddit pulls read deeper than the seed (--arch-pages per subreddit, matched to the seed
          companies) plus company subreddits (r/TICKER, r/TICKERstock, r/Name), iHub and TradingView paged back to the window start, the
          Stockhouse bullboard, and Bluesky cashtag search. Time-capped: every venue stops at --venue-budget and all stop at --total-budget
          (default 8 minutes each; they run in parallel). Post ids already collected in DIR (and --exclude-ids) and authors already delivered
          (and --exclude-authors) are excluded. Output is a normal round in DIR/expand.
Default lists (C1): --activism and --non-us default to the snapshots shipped in <plugin>/data (activism.json, non_us.json); --activism none
skips the activism exclusion (the gate in verify_leads.py says so); the U.S.-HQ list cannot be skipped.

Shared pipeline after collection (all free, no model):
  activism   companies with activist=true in the list (Schedule 13D Item 4 or contested proxy; leads-activism) are dropped before collecting
  non-US     (C1) companies in the non-U.S. list (SEC business address outside the U.S.; hard gate 6) are dropped before collecting
  window     records older than --days are not written
  evidence   a post must name its company (cashtag, ticker, name or typo-tolerant name; the hard-gate-4 matcher), otherwise gate 4 drops it after judging
  prefilter  window, length, followers, novelty, author cap; NO keyword gate and NO ranker cut (the haiku prejudge screens instead).
             Each record carries "kw" (would the old keyword gate have passed it) for the recall report; judges do not see it.
  cheap      (M5) leads-collect/scripts/cheapfilter.py drops obvious non-candidates: emoji-only, links-only, fewer than --min-words (12) words of
             their own, pure price/chart talk with no word about people, conduct or governance. Every drop is logged in
             <round>/cheap_filter_dropped.jsonl (id, venue, ticker, reason, first 160 chars); counts in <round>/stages/cheap_filter.json.
             --no-cheap-filter skips it.
  chunks     tier-0 chunks of at most --chunk-size posts (default 600, so fewer haiku agents) in <round>/chunks
Prints one JSON line: collected, with_company_evidence, prefiltered, cheap_filter_dropped, shortlist, chunks, chunk_dir, per-venue counts.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, threading, time
from collections import Counter
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(SK, "leads-collect", "scripts"))
sys.path.insert(0, os.path.join(SK, "leads-verify", "scripts"))
sys.path.insert(0, os.path.join(SK, "leads-judge", "scripts"))
import boards, budget, cheapfilter, collect  # noqa: E402
import chunks as judge_chunks  # noqa: E402
from keywords import MG, OWN, CONC  # noqa: E402
from match_company import match_company  # noqa: E402

ENV = {**os.environ, "PYTHONWARNINGS": "ignore", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
SEED_VENUES = "stocktwits,reddit_archive,ihub,stockhouse,tradingview"
EXPAND_VENUES = "stocktwits,reddit_archive,company_subs,ihub,stockhouse,tradingview,bluesky"     # C1: no PullPush (reddit_search)
DATA = os.path.abspath(os.path.join(SK, "..", "data"))
DEFAULT_ACTIVISM = os.path.join(DATA, "activism.json")
DEFAULT_NON_US = os.path.join(DATA, "non_us.json")
T0_TRIM = 500      # V3: the first pass (tier 0, leads-prejudge) reads at most 500 characters per post; the judge and grader read the full post


def run(script, *args):
    r = subprocess.run([sys.executable, os.path.join(SK, script), *map(str, args)], capture_output=True, text=True, env=ENV)
    if r.returncode:
        raise SystemExit(f"{script} failed: {(r.stderr or r.stdout)[-600:]}")
    return (r.stdout or "").strip()


def lines(path):
    return [l.strip() for l in open(path, encoding="utf-8") if l.strip()] if path and os.path.exists(path) else []


def activist_tickers(path):
    path = path or DEFAULT_ACTIVISM          # C1: the plugin's snapshot by default; 'none' skips
    if path == "none" or not os.path.exists(path):
        return set(), "none: activism exclusion skipped" if path == "none" else f"missing: {path}"
    d = json.load(open(path, encoding="utf-8-sig"))
    rows = d.get("companies", []) if isinstance(d, dict) else d
    return {r["ticker"].upper() for r in rows if isinstance(r, dict) and r.get("activist")}, path


def non_us_tickers(path):
    """Non-U.S. companies (hard gate 6 list, format of shared/exclude/non_us.json). Default: the plugin's snapshot. Cannot be skipped."""
    path = path or DEFAULT_NON_US
    if not os.path.exists(path):
        raise SystemExit(f"non-U.S. list missing: {path}")
    d = json.load(open(path, encoding="utf-8-sig"))
    return {r["ticker"].upper() for r in d.get("companies", []) if isinstance(r, dict) and r.get("ticker")}, path


def even_size(n, cap):
    if n <= cap:
        return max(1, n)
    parts = -(-n // cap)
    return -(-n // parts)


def kw(text):
    return bool(MG.search(text)) and bool(OWN.search(text) or CONC.search(text))


class LineWriter:
    """collect.py's collectors write JSON lines to a file object; route them through the shared writer instead."""
    def __init__(self, fn):
        self.fn = fn

    def write(self, s):
        for ln in s.splitlines():
            if ln.strip():
                self.fn(json.loads(ln))


def collect_all(R, rows, plan, days, venue_budget=360, total_deadline=None):
    """plan: list of (venue, kwargs). One thread per venue. Returns per-venue stats; records go to R/candidates.jsonl.
    Each venue stops venue_budget seconds after it starts, and at total_deadline (epoch) at the latest (budget.Deadline)."""
    import robots
    robots.enforce(R)        # I3 (O6/E3): batch collection respects robots.txt too (disallowed paths are never requested)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cand = os.path.join(R, "candidates.jsonl")
    fh = open(cand, "w", encoding="utf-8")
    lock, seen, vstats = threading.Lock(), set(), {}
    cache = os.path.join(R, "cache")
    os.makedirs(cache, exist_ok=True)

    def writer(st, v):
        def w(rec):
            rec["collector"] = v
            if (rec.get("date") or "")[:19] < cutoff[:19]:
                st["older_than_window"] = st.get("older_than_window", 0) + 1
                return
            key = (rec["id"], rec.get("ticker_hint"))
            with lock:
                if key in seen:
                    st["duplicates"] = st.get("duplicates", 0) + 1
                    return
                seen.add(key)
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            st["written"] = st.get("written", 0) + 1
        return w

    def worker(v, kw_):
        st = vstats[v] = {"venue": v, "started": collect.now_iso()}
        t, w = time.time(), writer(st, v)
        dl = t + venue_budget if venue_budget else None
        if total_deadline:
            dl = min(dl, total_deadline) if dl else total_deadline
        if dl:
            st["_deadline"] = dl
            st["budget_s"] = round(dl - t, 1)
        try:
            if v == "stocktwits":
                collect.stocktwits(rows, LineWriter(w), cache, kw_.get("pages", 3), cutoff, st)
            elif v == "reddit_archive":
                collect.reddit_archive(rows, LineWriter(w), days, st, kw_.get("subs", collect.MARKET_SUBS), kw_.get("pages_per_sub", 40), kw_.get("start_before"))
            elif v == "company_subs":
                collect.company_subs(rows, LineWriter(w), days, st, kw_.get("pages", 9))
            elif v in boards.COLLECT:
                boards.COLLECT[v](rows, w, cutoff, kw_.get("pages", 3), st)
            else:
                st["error"] = "unknown venue"
        except budget.VenueDown:  # several requests in a row failed after retries: venue down, stop early, keep what was written
            st["venue_down"] = True
        except budget.Deadline:   # time budget spent: keep what was written, record it
            st["stopped_at_deadline"] = True
        except Exception as e:  # one venue failing must not sink the round; it is recorded
            st["error"] = f"{type(e).__name__}: {e}"[:300]
        for k in [k for k in st if k.startswith("_")]:
            st.pop(k)
        st["seconds"] = round(time.time() - t, 1)
        st["block_rate"] = round(st.get("blocked", 0) / st["requests"], 3) if st.get("requests") else 0.0
        open(os.path.join(R, "stages", f"collect_{v}.json"), "w").write(json.dumps(st))

    ths = [threading.Thread(target=worker, args=(v, k)) for v, k in plan]
    [t.start() for t in ths]
    [t.join() for t in ths]
    fh.close()
    return vstats


def screen_and_chunk(R, vstats, ex_authors, ex_ids, days, chunk_size, cheap=True, min_words=12, rank=None, t0_trim=T0_TRIM):
    cand = os.path.join(R, "candidates.jsonl")
    recs = [json.loads(l) for l in open(cand, encoding="utf-8") if l.strip()]
    kept = [r for r in recs if r.get("sub_checked") or match_company(r.get("text") or "", r["ticker_hint"], r.get("name_hint") or "")[0]]   # G2
    ev = os.path.join(R, "candidates_evidence.jsonl")
    with open(ev, "w", encoding="utf-8") as f:
        for r in kept:
            r["kw"] = kw(r.get("text") or "")
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    by_v = {}
    for r in recs:
        by_v.setdefault(r.get("collector") or r["venue"], {"collected": 0, "evidence": 0, "shortlist": 0})["collected"] += 1
    for r in kept:
        by_v[r.get("collector") or r["venue"]]["evidence"] += 1
    open(os.path.join(R, "stages", "company_evidence.json"), "w").write(json.dumps({"in": len(recs), "kept": len(kept), "by_venue": by_v}))
    pf = ["--in", ev, "--out", os.path.join(R, "shortlist.jsonl"), "--stats", os.path.join(R, "stages", "prefilter.json"), "--days", days,
          "--no-keywords", "--no-ranker", "--max-judge", 10 ** 9]
    if ex_authors:
        pf += ["--exclude-authors", ex_authors]
    if ex_ids:
        pf += ["--exclude-ids", ex_ids]
    st = json.loads(run("leads-collect/scripts/prefilter.py", *pf))
    sl = [json.loads(l) for l in open(os.path.join(R, "shortlist.jsonl"), encoding="utf-8") if l.strip()]
    cf = {"skipped": True}
    if cheap:      # M5: drop obvious non-candidates before tier 0 (pure price/chart talk, links-only, emoji-only, < min_words words); every drop logged
        n_pre = len(sl)
        sl, dropped = cheapfilter.filter_records(sl, min_words)
        with open(os.path.join(R, "cheap_filter_dropped.jsonl"), "w", encoding="utf-8") as f:
            for r, why in dropped:
                f.write(json.dumps(cheapfilter.log_row(r, why), ensure_ascii=False) + "\n")
        with open(os.path.join(R, "shortlist.jsonl"), "w", encoding="utf-8") as f:
            for r in sl:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        cf = {**cheapfilter.stats_of(n_pre, sl, dropped), "min_words": min_words, "log": "cheap_filter_dropped.jsonl"}
        json.dump(cf, open(os.path.join(R, "stages", "cheap_filter.json"), "w"), indent=1)
    rk = None
    if rank:       # V2: free ranker cut (state.py passes ranker.rank_cut with its limits); the dropped tail is logged, never judged
        n_pre = len(sl)
        sl, tail, rk = rank(sl)
        with open(os.path.join(R, "ranker_dropped.jsonl"), "w", encoding="utf-8") as f:
            for r in tail:
                f.write(json.dumps({"id": r["id"], "ticker_hint": r["ticker_hint"], "venue": r.get("venue"), "rank_score": r.get("rank_score"),
                                    "text": (r.get("text") or "")[:200]}, ensure_ascii=False) + "\n")
        with open(os.path.join(R, "shortlist_preranked.jsonl"), "w", encoding="utf-8") as f:
            for r in sl + tail:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        with open(os.path.join(R, "shortlist.jsonl"), "w", encoding="utf-8") as f:
            for r in sl:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        rk = {**rk, "log": "ranker_dropped.jsonl", "dropped_by_venue": dict(Counter(r.get("collector") or r["venue"] for r in tail))}
        json.dump(rk, open(os.path.join(R, "stages", "ranker.json"), "w"), indent=1)
    n = len(sl)
    for r in sl:
        by_v.setdefault(r.get("collector") or r["venue"], {"collected": 0, "evidence": 0, "shortlist": 0})["shortlist"] += 1
    cd = os.path.join(R, "chunks")
    for f in glob.glob(os.path.join(cd, "*")) + glob.glob(os.path.join(cd, ".*")):
        os.remove(f)
    shutil.rmtree(os.path.join(R, "chunks_t0"), ignore_errors=True)     # a fresh search invalidates an earlier tier-0 pass
    if n:
        run("leads-judge/scripts/chunks.py", "split", "--in", os.path.join(R, "shortlist.jsonl"), "--outdir", cd, "--size", even_size(n, chunk_size), "--trim", t0_trim)
    t0c = judge_chunks.avg_chars(cd)       # V3: what the first pass reads per post, against the full posts
    json.dump({**t0c, "trim": t0_trim}, open(os.path.join(R, "stages", "tier0_text.json"), "w"), indent=1)
    chunks = len([f for f in os.listdir(cd) if re.fullmatch(r"chunk_\d+\.json", f)])
    venues = {v: {"requests": vstats.get(v, {}).get("requests", 0), "blocked": vstats.get(v, {}).get("blocked", 0),
                  "items": vstats.get(v, {}).get("written", 0), **by_v.get(v, {}), **({"error": vstats[v]["error"]} if vstats.get(v, {}).get("error") else {}),
                  "seconds": vstats.get(v, {}).get("seconds"), **({"stopped_at_deadline": True} if vstats.get(v, {}).get("stopped_at_deadline") else {}),
                  **({"venue_down": True, "failed_requests": vstats[v].get("failed_requests")} if vstats.get(v, {}).get("venue_down") else {}),
                  **({"rate_limited": vstats[v]["rate_limited"], "rate_limit_gave_up": vstats[v].get("rate_limit_gave_up", 0)} if vstats.get(v, {}).get("rate_limited") else {})}
              for v in list(vstats) + [x for x in by_v if x not in vstats]}
    return {"collected": len(recs), "with_company_evidence": len(kept), "prefiltered": st["shortlist"],
            "cheap_filter_dropped": cf.get("dropped", 0), "cheap_filter_by_reason": cf.get("by_reason", {}),
            **({"ranker": {k: rk[k] for k in ("in", "kept", "dropped", "dropped_score_min", "dropped_score_max", "kept_score_min")}} if rk else {}), "shortlist": n, "shortlist_kw_true": sum(1 for r in sl if r.get("kw")),
            "chunks": chunks, "chunk_dir": cd, "tier": 0,
            "t0_trim": t0_trim, "t0_avg_chars": t0c["avg_chars_read"], "t0_avg_chars_full": t0c["avg_chars_full"], "venues": venues}


def prepare(R):
    for d in ("stages", "chunks", "cache"):
        os.makedirs(os.path.join(R, d), exist_ok=True)


def seed(a):
    R = os.path.abspath(a.round)
    prepare(R)
    t0 = time.time()
    uni = os.path.join(R, "universe.json")
    if a.snapshot:
        snap = json.load(open(a.snapshot, encoding="utf-8"))
        i, n = (int(x) for x in a.slice.split("/"))
        rows = [r for k, r in enumerate(sorted(snap["rows"], key=lambda r: r["ticker"])) if k % n == i]
        json.dump({"asof": snap.get("asof"), "cap_max": snap.get("cap_max"), "source": "screener snapshot (caps re-checked live by gate 1)", "slice": a.slice,
                   "screened": len(snap["rows"]), "rows": rows}, open(uni, "w", encoding="utf-8"), indent=1)
    else:
        run("leads-universe/scripts/universe.py", "--out", uni, "--slice", a.slice)
    doc = json.load(open(uni, encoding="utf-8"))
    act, act_src = activist_tickers(a.activism)
    nus, nus_src = non_us_tickers(a.non_us)
    rows = [r for r in doc["rows"] if r["ticker"].upper() not in act]
    dropped = len(doc["rows"]) - len(rows)
    n1 = len(rows)
    rows = [r for r in rows if r["ticker"].upper() not in nus]
    dropped_nus = n1 - len(rows)
    if a.max_tickers:
        rows = rows[: a.max_tickers]
    doc.update({"rows": rows, "dropped_activism": dropped, "activism_list": act_src, "dropped_non_us": dropped_nus, "non_us_list": nus_src})
    json.dump(doc, open(uni, "w", encoding="utf-8"), indent=1)
    plan = []
    for v in [x for x in a.venues.split(",") if x]:
        if v == "reddit_archive":
            plan.append((v, {"subs": [s for s in (a.subs or ",".join(collect.MARKET_SUBS)).split(",") if s], "pages_per_sub": a.pages_per_sub}))
        else:
            plan.append((v, {"pages": a.pages}))
    vstats = collect_all(R, rows, plan, a.days, a.venue_budget, t0 + a.total_budget if a.total_budget else None)
    out = screen_and_chunk(R, vstats, a.exclude_authors, a.exclude_ids, a.days, a.chunk_size, not a.no_cheap_filter, a.min_words)
    out.update({"tickers": len(rows), "dropped_activism": dropped, "dropped_non_us": dropped_nus, "seconds": round(time.time() - t0, 1),
                "budget": {"venue_s": a.venue_budget, "total_s": a.total_budget}, "stopped_at_deadline": sorted(v for v, s in vstats.items() if s.get("stopped_at_deadline")),
                "note": "tier 0: one haiku agent per chunk follows leads-prejudge; then staged.py tier1"})
    json.dump(out, open(os.path.join(R, "stages", "search.json"), "w"), indent=1)
    print(json.dumps(out))


def pool(a):
    """Re-screen another round's live pool (read-only; no requests): copy its universe.json and candidates.jsonl, then the same free
    screen, cheap filter and tier-0 chunks as seed. Default pool: <round>/../../B1/<round basename> (node B1's run of the same generation)."""
    R = os.path.abspath(a.round)
    prepare(R)
    t0 = time.time()
    src = os.path.abspath(a.pool or os.path.join(os.path.dirname(os.path.dirname(R)), "B1", os.path.basename(R)))
    if src == R:
        raise SystemExit("--pool must be a different round directory")
    need = ["universe.json", "candidates.jsonl"] + ([] if a.allow_partial else [os.path.join("stages", "search.json")])
    miss = [f for f in need if not os.path.exists(os.path.join(src, f))]
    if miss:
        raise SystemExit(f"pool {src} is missing {miss}: its seed search has not finished (pass --pool DIR, or run seed to collect live)")
    shutil.copyfile(os.path.join(src, "universe.json"), os.path.join(R, "universe.json"))
    act, act_src = activist_tickers(a.activism)
    n_in = n_act = 0
    with open(os.path.join(src, "candidates.jsonl"), encoding="utf-8") as fi, open(os.path.join(R, "candidates.jsonl"), "w", encoding="utf-8") as fo:
        for line in fi:
            if not line.strip():
                continue
            n_in += 1
            if (json.loads(line).get("ticker_hint") or "").upper() in act:
                n_act += 1; continue
            fo.write(line if line.endswith("\n") else line + "\n")
    vstats = {}
    for f in glob.glob(os.path.join(src, "stages", "collect_*.json")):
        st = json.load(open(f, encoding="utf-8"))
        vstats[st.get("venue") or os.path.basename(f)[8:-5]] = st
    out = screen_and_chunk(R, vstats, a.exclude_authors, a.exclude_ids, a.days, a.chunk_size, not a.no_cheap_filter, a.min_words)
    out.update({"pool": src, "pool_records": n_in, "dropped_activism_records": n_act, "activism_list": act_src, "new_requests": 0,
                "tickers": len(json.load(open(os.path.join(R, "universe.json"), encoding="utf-8")).get("rows", [])), "seconds": round(time.time() - t0, 1),
                "note": "requests/blocked per venue are the pool's own (copied, not re-made); tier 0: one haiku agent per chunk follows leads-prejudge; then staged.py tier1"})
    json.dump(out, open(os.path.join(R, "stages", "search.json"), "w"), indent=1)
    print(json.dumps(out))


def expand(a):
    R = os.path.abspath(a.round)
    E = os.path.join(R, "expand")
    prepare(E)
    t0 = time.time()
    leads = json.load(open(os.path.join(R, "leads.json"), encoding="utf-8")) if os.path.exists(os.path.join(R, "leads.json")) else []
    act, act_src = activist_tickers(a.activism)
    nus, nus_src = non_us_tickers(a.non_us)
    seeds = list(dict.fromkeys(l["ticker"].upper() for l in leads))
    skipped = [t for t in seeds if t in act]
    skipped_nus = [t for t in seeds if t in nus and t not in act]
    seeds = [t for t in seeds if t not in act and t not in nus]
    if a.max_seeds:
        seeds = seeds[: a.max_seeds]
    uni = os.path.join(R, "universe.json")
    urows = {r["ticker"].upper(): r for r in json.load(open(uni, encoding="utf-8"))["rows"]} if os.path.exists(uni) else {}
    rows = []
    for t in seeds:
        l = next(x for x in leads if x["ticker"].upper() == t)
        rows.append(urows.get(t) or {"ticker": t, "name": l["company"], "market_cap_usd": l.get("market_cap_usd"), "market_cap_asof": l.get("market_cap_asof"),
                                     "market_cap_source": l.get("market_cap_source"), "exchange": l.get("exchange")})
    seed_sites = {}
    for l in leads:
        seed_sites[l.get("venue")] = seed_sites.get(l.get("venue"), 0) + 1
    json.dump({"asof": datetime.now(timezone.utc).date().isoformat(), "source": "snowball seeds: companies with a delivered lead in leads.json (any site)",
               "cap_max": 3e8, "seeds": len(rows), "seed_leads_by_site": seed_sites, "skipped_activism": skipped, "activism_list": act_src,
               "skipped_non_us": skipped_nus, "non_us_list": nus_src, "rows": rows},
              open(os.path.join(E, "universe.json"), "w", encoding="utf-8"), indent=1)
    # novelty: every post id the seed round collected, people it delivered, plus the run's exclude lists
    ex_ids = set(lines(a.exclude_ids))
    for f in ("candidates.jsonl",):
        p = os.path.join(R, f)
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                try:
                    ex_ids.add(json.loads(line)["id"])
                except Exception:
                    pass
    ex_auth = {x.lower() for x in lines(a.exclude_authors)} | {(l.get("author") or "").lower() for l in leads if l.get("author")}
    ida, auf = os.path.join(E, "exclude_ids.txt"), os.path.join(E, "exclude_authors.txt")
    open(ida, "w", encoding="utf-8").write("\n".join(sorted(ex_ids)) + "\n")
    open(auf, "w", encoding="utf-8").write("\n".join(sorted(ex_auth)) + "\n")
    venues = [v for v in a.venues.split(",") if v]
    st_pages = a.st_pages
    if rows and "stocktwits" in venues:
        st_pages = max(1, min(a.st_pages, a.st_budget // len(rows)))     # stay inside the hourly StockTwits allowance
    if "reddit_search" in venues:
        raise SystemExit("reddit_search (PullPush) was removed in C1; Reddit snowball = reddit_archive + company_subs (Arctic Shift)")
    pages = {"stocktwits": st_pages, "company_subs": a.sub_pages, "ihub": a.board_pages, "tradingview": a.board_pages,
             "stockhouse": a.board_pages, "bluesky": 1}
    seed_arch = os.path.join(R, "stages", "collect_reddit_archive.json")      # resume each subreddit below where the seed search stopped
    start_before = (json.load(open(seed_arch, encoding="utf-8")).get("per_sub_oldest") or {}) if os.path.exists(seed_arch) else {}
    plan = [(v, {"subs": collect.MARKET_SUBS, "pages_per_sub": a.arch_pages, "start_before": start_before} if v == "reddit_archive" else {"pages": pages.get(v, 3)})
            for v in venues]
    vstats = collect_all(E, rows, plan, a.days, a.venue_budget, t0 + a.total_budget if a.total_budget else None) if rows else {}
    if not rows:
        open(os.path.join(E, "candidates.jsonl"), "w").close()
    out = screen_and_chunk(E, vstats, auf, ida, a.days, a.chunk_size, not a.no_cheap_filter, a.min_words)
    out.update({"round": E, "seeds": len(rows), "seed_leads_by_site": seed_sites, "skipped_activism": skipped, "skipped_non_us": skipped_nus,
                "stocktwits_pages_per_seed": st_pages, "budget": {"venue_s": a.venue_budget, "total_s": a.total_budget},
                "stopped_at_deadline": sorted(v for v, s in vstats.items() if s.get("stopped_at_deadline")),
                "excluded_ids": len(ex_ids), "excluded_authors": len(ex_auth), "seconds": round(time.time() - t0, 1),
                "note": "judge DIR/expand with the same three tiers (prejudge; staged.py tier1; leads-judge; staged.py grade; leads-grade; staged.py apply-grade; all with --round DIR/expand), then run_round.py finish --round DIR/expand"})
    json.dump(out, open(os.path.join(E, "stages", "search.json"), "w"), indent=1)
    print(json.dumps(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("seed", "pool", "expand"):
        p = sp.add_parser(name)
        p.add_argument("--round", required=True); p.add_argument("--activism", default="", help="activism list; default <plugin>/data/activism.json; 'none' skips")
        p.add_argument("--non-us", default="", help="non-U.S. list (gate 6 format); default <plugin>/data/non_us.json")
        p.add_argument("--exclude-authors", default=""); p.add_argument("--exclude-ids", default=""); p.add_argument("--days", type=int, default=90)
        p.add_argument("--chunk-size", type=int, default=600, help="tier-0 chunk size (M5: about 600 posts per haiku agent)")
        p.add_argument("--no-cheap-filter", action="store_true", help="skip the cheap code filter before tier 0")
        p.add_argument("--min-words", type=int, default=12, help="cheap filter: drop posts with fewer words of their own")
        if name == "seed":
            p.add_argument("--slice", default="0/1"); p.add_argument("--venues", default=SEED_VENUES); p.add_argument("--pages", type=int, default=3)
            p.add_argument("--subs", default=""); p.add_argument("--pages-per-sub", type=int, default=40); p.add_argument("--max-tickers", type=int, default=0)
            p.add_argument("--snapshot", default="", help="optional screener snapshot instead of the live screener (same slicing rule)")
            p.add_argument("--venue-budget", type=int, default=360, help="seconds per venue (default 6 min)")
            p.add_argument("--total-budget", type=int, default=720, help="seconds for the whole seed search, universe included (default 12 min)")
        elif name == "pool":
            p.add_argument("--pool", default="", help="round dir whose universe.json + candidates.jsonl to re-screen (default: B1's run of the same generation)")
            p.add_argument("--allow-partial", action="store_true", help="do not require the pool's stages/search.json (finished search)")
        else:
            p.add_argument("--venues", default=EXPAND_VENUES); p.add_argument("--st-pages", type=int, default=25); p.add_argument("--st-budget", type=int, default=700)
            p.add_argument("--board-pages", type=int, default=20); p.add_argument("--arch-pages", type=int, default=120); p.add_argument("--sub-pages", type=int, default=9)
            p.add_argument("--max-seeds", type=int, default=0)
            p.add_argument("--venue-budget", type=int, default=480, help="seconds per venue (default 8 min)")
            p.add_argument("--total-budget", type=int, default=480, help="seconds for the whole snowball collection (default 8 min)")
    a = ap.parse_args()
    {"seed": seed, "pool": pool, "expand": expand}[a.cmd](a)
