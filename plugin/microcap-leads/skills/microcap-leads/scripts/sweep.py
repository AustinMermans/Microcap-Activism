"""G1: R/PENNYSTOCKS DATE SWEEP. Once per run, page whole market subreddits (default r/pennystocks and r/smallcapstocks) by date
through the Arctic Shift archive API (posts, then comments; newest first, after/before, limit 100) over the run's window and keep
every item that mentions a universe company: a cashtag ($OPTT), or a standalone uppercase ticker (OPTT) with company-name support
in the same text (match_company finds the name once the ticker is taken out). Arctic Shift's full-text search times out on big
subreddits; date paging plus local matching works (manual sweep: r/pennystocks about 1,600 posts in 90 days).

  run    python sweep.py run --run RUN [--days 90] [--max-seconds 900] [--subs pennystocks,smallcapstocks] [--spacing 1.5]
         Run it in the background right after the EVENTS step; it stops at --max-seconds (default: the run's time budget minus 8
         minutes, at most 900 s) and resumes from its cursors if started again. Spacing >= 1.5 s between requests (Arctic Shift wants
         1-4 s); HTTP 429 backs off (10 s, 15 s, then the request is given up and counted), never worked around. Reddit pages are
         never fetched. Writes RUN/sweep/items.jsonl (matched records, collector pennystocks_sweep, venue reddit_archive) and
         RUN/sweep/state.json (per subreddit and kind: pages, items read, matches, oldest date reached, complete).
         H1: posts AND comments of every subreddit are paged back to the window start (page_back: no `after` filter; complete only
         when the oldest item read is at or before the window start, or the archive has nothing older); a failing page is retried,
         then left incomplete; a stop at --max-seconds leaves complete=false and state.py pick starts the sweep again in the next
         loop, resuming from the cursors. One process at a time (heartbeat in state.json); Arctic Shift spacing is shared with the
         other Reddit processes of the run (collect.as_pace).
         I3 PRIORITY: the sweep has produced 0 judge keeps in every run so far, so it YIELDS the shared Arctic Shift stream to the
         company-subreddit snowball: before every page it asks snowball.busy(RUN) (the snowball is reading company subreddits) and,
         while busy, waits (checks every 10 s, counted as yield_wait_s) instead of requesting; it pages only while the snowball is
         idle, finished, out of budget or in its own ticker-search phase. robots.txt is enforced in this process (robots.enforce).
  drain  python sweep.py drain --run RUN --loop LOOP   (state.py prefilter calls this itself)
         Copies the matched records not yet handed to a loop into LOOP/cand_pennystocks_sweep.jsonl, so each loop judges what the
         sweep has found so far. Prints {drained, total}.
  status python sweep.py status --run RUN   -> the state summary (deliver.py reports it as pennystocks_sweep).
"""
import argparse, json, os, re, sys, time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(SK, "leads-collect", "scripts"))
sys.path.insert(0, os.path.join(SK, "leads-verify", "scripts"))
import budget, collect  # noqa: E402
from match_company import match_company, COMMON  # noqa: E402

SUBS = ("pennystocks", "smallcapstocks")
COLLECTOR = "pennystocks_sweep"
CASHTAG = re.compile(r"\$([A-Za-z]{1,5})\b")
UPPER = re.compile(r"(?<![A-Za-z0-9$])([A-Z]{2,5})(?![A-Za-z0-9])")


def jload(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def jsave(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    for i in range(20):          # I3: Windows refuses the replace while another process has the file open for reading
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.1)


def match_universe(text, by_t, cap=3):
    """Universe rows this text mentions: cashtags first, then uppercase tickers that have company-name support in the same text."""
    hits = {}
    for c in CASHTAG.findall(text):
        r = by_t.get(c.upper())
        if r:
            hits[r["ticker"].upper()] = (r, "cashtag")
    for w in set(UPPER.findall(text)):
        if w in hits or w in COMMON or w not in by_t:
            continue
        r = by_t[w]
        rest = re.sub(r"(?<![A-Za-z0-9$])" + re.escape(w) + r"(?![A-Za-z0-9])", " ", text)
        ok, method, _ = match_company(rest, w, r["name"])
        if ok and method in ("name", "fuzzy-name"):
            hits[w] = (r, "ticker+name")
    return list(hits.values())[:cap]


def rec_of(kind, c, r, sub, how):
    if kind == "comment":
        text, rid = c.get("body") or "", c["id"]
    else:
        body = c.get("selftext") or ""
        body = "" if body in ("[removed]", "[deleted]") else body
        text, rid = ((c.get("title") or "") + "\n\n" + body).strip(), "t3_" + c["id"]
    return {"id": f"reddit:{rid}", "venue": "reddit_archive", "url": "https://www.reddit.com" + (c.get("permalink") or ""), "text": text,
            "author": c.get("author"), "date": datetime.fromtimestamp(int(c["created_utc"]), timezone.utc).isoformat(timespec="seconds"),
            "subreddit": c.get("subreddit") or sub, "search": f"sweep:r/{sub}", "match": how, "ticker_hint": r["ticker"], "name_hint": r["name"],
            "collector": COLLECTOR, "fetched_at": collect.now_iso()}


def text_of(kind, c):
    if kind == "comment":
        return c.get("body") or ""
    return (c.get("title") or "") + "\n\n" + (c.get("selftext") or "")


def new_cursor():
    return {"before": None, "pages": 0, "items": 0, "in_window": 0, "matches": 0, "newest": None, "oldest": None, "complete": False,
            "exhausted": False, "errors": 0, "last_error": None, "stalled": False}


def page_back(sub, kind, cur, after, stats, spacing, on_item, save=None, stop=None):
    """H1: page one subreddit's posts (kind submission) or comments newest first through Arctic Shift back to the window start
    (complete only when an item at or before the window start was read, or the archive has nothing older; a failing page is retried
    3 times, then left incomplete). I1: one implementation, reddit_depth.page_back, which also treats the API's "Timeout. Maybe slow
    down a bit" answer as a failure (it used to read as an empty page, i.e. the end of the subreddit)."""
    import reddit_depth
    return reddit_depth.page_back(sub, kind, cur, after, stats, spacing, on_item, save, stop=stop)


def budget_over(stats):
    dl = (stats or {}).get("_deadline")
    return bool(dl and time.time() >= dl)


YIELD_CHECK_S = 10       # I3: how often a yielding sweep looks again whether the snowball is still busy


def yield_check(R):
    """I3: a cached snowball.busy(R) (looked up at most every 3 s) for page_back's stop hook."""
    import snowball
    memo = {"at": 0.0, "v": False}

    def busy():
        if time.time() - memo["at"] >= 3:
            memo["at"], memo["v"] = time.time(), bool(snowball.busy(R))
        return memo["v"]
    return busy


LOCK_STALE = 300    # seconds without a heartbeat after which a step's run.lock is taken over (a killed process)


def heartbeat_alive(st, grace=LOCK_STALE):
    """H1: another process is still running this step (its heartbeat is recent and it has not finished)."""
    hb = (st or {}).get("heartbeat") or 0
    return bool((st or {}).get("running")) and time.time() - hb < grace


def runlock(D, retry=True):
    """H1: one process per background step (sweep, snowball). Returns the lock path, or None when another live process holds it."""
    p = os.path.join(D, "run.lock")
    os.makedirs(D, exist_ok=True)
    try:
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode()); os.close(fd)
        return p
    except FileExistsError:
        try:
            if retry and time.time() - os.path.getmtime(p) > LOCK_STALE:
                os.remove(p)
                return runlock(D, False)
        except OSError:
            pass
        return None


def is_running(D):
    p = os.path.join(D, "run.lock")
    try:
        return time.time() - os.path.getmtime(p) <= LOCK_STALE
    except OSError:
        return False


def touch(p):
    try:
        os.utime(p, None)
    except OSError:
        pass


def unlock(p):
    try:
        os.remove(p)
    except OSError:
        pass


def run(a):
    R = os.path.abspath(a.run)
    D = os.path.join(R, "sweep")
    os.makedirs(D, exist_ok=True)
    cfg = jload(os.path.join(R, "run.json"), {}) or {}
    days = a.days or int(cfg.get("days", 90))
    max_s = a.max_seconds or int(max(60, min(900, (cfg.get("time_budget_s") or 1500) - 480 - (time.time() - cfg.get("started", time.time())))))
    rows = (jload(os.path.join(R, "universe.json"), {"rows": []}) or {}).get("rows") or []
    by_t = {r["ticker"].upper(): r for r in rows}
    sp = os.path.join(D, "state.json")
    st = jload(sp, None) or {"started": collect.now_iso(), "days": days, "after": int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp()),
                              "subs": {}, "requests": 0, "rate_limited": 0, "rate_limit_gave_up": 0, "failed_requests": 0, "items_read": 0,
                              "matches": 0, "seconds": 0.0, "runs": 0}
    if "raw_items_seen" not in st and st.get("requests"):
        st["raw_item_count_incomplete"] = True
    if st.get("running"):
        st["raw_item_count_incomplete"] = True
    st.setdefault("raw_items_seen", 0)
    st.setdefault("raw_item_pages", 0)
    lock = runlock(D)
    if not lock:
        print(json.dumps({"already_running": True, **summary(st)}))
        return
    try:
        _run(a, R, D, sp, st, days, max_s, by_t, lock)
    finally:
        unlock(lock)


def _run(a, R, D, sp, st, days, max_s, by_t, lock):
    import robots
    robots.enforce(R)            # I3: robots.txt read once per host per run (Arctic Shift allows all)
    st["runs"] += 1
    st["running"], st["pid"], st["heartbeat"] = True, os.getpid(), time.time()
    st["window_start"] = datetime.fromtimestamp(st["after"], timezone.utc).isoformat(timespec="seconds")
    subs = [s for s in (a.subs or ",".join(st.get("sub_list") or SUBS)).split(",") if s]
    st["sub_list"] = sorted(set(st.get("sub_list") or []) | set(subs))
    stats = {"_deadline": time.time() + max_s}
    raw_base = {k: int(st.get(k) or 0) for k in ("raw_items_seen", "raw_item_pages")}
    t0 = time.time()
    stopped = None
    seen = set()
    busy = (lambda: False) if a.no_yield else yield_check(R)

    def save():
        st["heartbeat"] = time.time()
        for k in ("raw_items_seen", "raw_item_pages"):
            st[k] = raw_base[k] + int(stats.get(k) or 0)
        touch(lock)
        jsave(sp, st)

    def wait_idle():
        """I3: no request while the snowball reads company subreddits; heartbeat kept, deadline honoured (Deadline propagates)."""
        t = time.time()
        try:
            while busy():
                st["yielding"] = True
                save()
                budget.nap(YIELD_CHECK_S, stats)
        finally:                     # counted also when the deadline ends the wait
            if st.get("yielding"):
                st["yield_wait_s"] = round(st.get("yield_wait_s", 0) + time.time() - t, 1)
                st["yield_waits"] = st.get("yield_waits", 0) + 1
                if not budget_over(stats):
                    st.pop("yielding", None)
                save()

    with open(os.path.join(D, "items.jsonl"), "a", encoding="utf-8") as out:
        try:
            for kind in ("submission", "comment"):      # posts first: few pages, whole window; then comments
                # H1: comments of the smaller subreddit first (fewest posts in the window), so r/pennystocks' ~25k comments in 90
                # days cannot starve r/smallcapstocks' comments when the time cap stops a start
                order = subs if kind == "submission" else sorted(subs, key=lambda s: ((st["subs"].get(s) or {}).get("submission") or {}).get("in_window", 0))
                for sub in order:
                    cur = st["subs"].setdefault(sub, {}).setdefault(kind, new_cursor())
                    for k, v in new_cursor().items():
                        cur.setdefault(k, v)

                    def on_item(c, kind=kind, sub=sub, cur=cur):
                        st["items_read"] += 1
                        text = text_of(kind, c)
                        if len(text) < 40 or text.strip() in ("[removed]", "[deleted]"):
                            return
                        for r, how in match_universe(text, by_t):
                            rec = rec_of(kind, c, r, sub, how)
                            k = (rec["id"], rec["ticker_hint"])
                            if k in seen:
                                continue
                            seen.add(k)
                            out.write(json.dumps(rec, ensure_ascii=False) + "\n"); out.flush()
                            cur["matches"] += 1; st["matches"] += 1
                    while True:                     # I3: page only while the snowball is not reading company subreddits
                        wait_idle()
                        page_back(sub, kind, cur, st["after"], stats, a.spacing, on_item, save, stop=busy)
                        if not cur.get("paused"):
                            break
                    save()
        except budget.VenueDown:
            stopped = "venue_down"
        except budget.Deadline:
            stopped = "max_seconds"
    for k in ("requests", "rate_limited", "rate_limit_gave_up", "failed_requests", "as_pace_waits"):
        st[k] = st.get(k, 0) + int(stats.get(k) or 0)
    for k in ("raw_items_seen", "raw_item_pages"):
        st[k] = raw_base[k] + int(stats.get(k) or 0)
    st["seconds"] = round(st.get("seconds", 0) + time.time() - t0, 1)
    st["stopped"] = stopped or ("stalled" if any(x.get("stalled") for s in st["subs"].values() for x in s.values()) else None)
    st["complete"] = all(x.get("complete") for s in st["subs"].values() for x in s.values()) and all(
        k in (st["subs"].get(s) or {}) for s in st["sub_list"] for k in ("submission", "comment"))
    st["running"] = False
    st.pop("yielding", None)
    st["finished"] = collect.now_iso()
    jsave(sp, st)
    print(json.dumps(summary(st)))


def summary(st):
    return {"subs": {s: {k: {x: v.get(x) for x in ("pages", "items", "in_window", "matches", "newest", "oldest", "complete", "exhausted", "errors", "last_error")}
                         for k, v in kinds.items()} for s, kinds in (st.get("subs") or {}).items()},
            "window_start": st.get("window_start") or (datetime.fromtimestamp(st["after"], timezone.utc).isoformat(timespec="seconds") if st.get("after") else None),
            "items_read": st.get("items_read"), "raw_items_seen": st.get("raw_items_seen"), "matches": st.get("matches"), "requests": st.get("requests"), "rate_limited": st.get("rate_limited"),
            "rate_limit_gave_up": st.get("rate_limit_gave_up"), "seconds": st.get("seconds"), "runs": st.get("runs"), "stopped": st.get("stopped"),
            "complete": st.get("complete"), "running": heartbeat_alive(st), "window_days": st.get("days"),
            "yield_wait_s": st.get("yield_wait_s", 0), "yield_waits": st.get("yield_waits", 0), "yielding_now": bool(st.get("yielding"))}


def drain(R, L):
    """Hand the matched records not yet given to a loop to LOOP/cand_pennystocks_sweep.jsonl. Returns {drained, total}."""
    R, L = os.path.abspath(R), os.path.abspath(L)
    src = os.path.join(R, "sweep", "items.jsonl")
    if not os.path.exists(src):
        return {"drained": 0, "total": 0, "sweep": "not started"}
    dp = os.path.join(R, "sweep", "drained.json")
    off = int((jload(dp, {}) or {}).get("offset", 0))
    raw = open(src, "rb").read()
    end = raw.rfind(b"\n") + 1            # only complete lines (the sweep may still be writing)
    chunk = raw[off:end] if end > off else b""
    n = 0
    if chunk:
        with open(os.path.join(L, f"cand_{COLLECTOR}.jsonl"), "a", encoding="utf-8") as f:
            for line in chunk.decode("utf-8", "replace").splitlines():
                if line.strip():
                    f.write(line + "\n"); n += 1
    total = int((jload(dp, {}) or {}).get("total", 0)) + n
    jsave(dp, {"offset": max(off, end), "total": total, "last_loop": os.path.basename(L)})
    return {"drained": n, "total": total}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("run"); p.add_argument("--run", required=True); p.add_argument("--days", type=int, default=0)
    p.add_argument("--max-seconds", type=int, default=0); p.add_argument("--subs", default=""); p.add_argument("--spacing", type=float, default=1.5)   # H1: 1.5 s (was 2.0): r/pennystocks comments are ~260 pages in 90 days
    p.add_argument("--no-yield", action="store_true", help="I3: do not wait for the company-subreddit snowball (smoke tests only)")
    q = sp.add_parser("drain"); q.add_argument("--run", required=True); q.add_argument("--loop", required=True)
    s = sp.add_parser("status"); s.add_argument("--run", required=True)
    a = ap.parse_args()
    if a.cmd == "run":
        a.spacing = max(1.5, a.spacing)
        run(a)
    elif a.cmd == "drain":
        print(json.dumps(drain(a.run, a.loop)))
    else:
        print(json.dumps(summary(jload(os.path.join(os.path.abspath(a.run), "sweep", "state.json"), {}) or {})))
