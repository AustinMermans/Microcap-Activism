"""Shared core of the collector tool scripts (V1). One thin CLI per venue imports main(site) from here.

Every post a collector keeps goes through these functions into <loop>/cand_<site>.jsonl in the standard record format (the same
fields and text extraction as leads-collect, so the gates' live re-fetch finds the quote verbatim). A model never types a post.

Common CLI (every venue script):
  python <venue>.py --loop LOOP_DIR [--tickers T1,T2 | --plan] [--pages N] [--max-requests N] [--max-seconds S] [--peek K] [--from-start]
    --plan          use the tickers the orchestrator assigned to this site in LOOP_DIR/plan.json (broad pass; snowball tickers get deep pages, or the plan's pages_by_ticker)
    --tickers       go deeper or try specific companies (any ticker in the run's universe)
    --pages         pages per ticker (default: the plan's pages for this site); StockTwits, iHub and TradingView resume where the last
                    pull of that ticker in this run stopped (--from-start re-reads from the newest page)
    --max-requests  stop this call after N requests; the plan's per-site request budget for the loop is also enforced
    --max-seconds   stop this call after S seconds; the plan's deadline for the family always applies
    --peek K        also print up to K short snippets (140 chars) of posts that carry complaint words, to decide where to dig
  reddit_subs.py also takes --subs a,b and --pages-per-sub N (whole market subreddits, matched to the run's universe locally); without
  them it reads the plan's pages_by_sub (O0: the source register's allocation per subreddit).
Output: one short JSON line per ticker that produced posts (sorted by complaint signal, at most 25) and one totals line.
Writes: LOOP/cand_<site>.jsonl (records), LOOP/collect_stats/<site>.json (requests, blocked, rate_limited, ...),
        LOOP/searched_<site>.jsonl (one row per ticker searched: pages, new, signal), RUN/cursors/<site>.json (resume points, dead boards).
"""
import argparse, glob, json, os, sys, time, urllib.parse
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(SK, "leads-collect", "scripts"))
sys.path.insert(0, os.path.join(SK, "leads-verify", "scripts"))
sys.path.append(os.path.join(SK, "microcap-leads", "scripts"))     # H1: registry (company-subreddit cache)
import boards, budget, collect, robots  # noqa: E402  (I3, as O6/E3: robots.txt enforced for every collector request)
from budget import Deadline  # noqa: E402
from keywords import MG, OWN, CONC  # noqa: E402

SITES = ("stocktwits", "reddit_archive", "company_subs", "ihub", "stockhouse", "tradingview", "bluesky")
VENUE = {"company_subs": "reddit_archive"}
UA_SCRIPT = collect.UA_SCRIPT


class Stop(Exception):
    """This call's own request or time limit is reached (not the family deadline)."""


def signal(text):
    return bool(MG.search(text or "")) and bool(OWN.search(text or "") or CONC.search(text or ""))


def jload(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def jsave(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, p)


class Ctx:
    """Loop context: plan, universe rows, the site's sink (dedupe, window, counters), stats with the deadline."""

    def __init__(self, loop, site, max_requests=0, max_seconds=0):
        self.loop, self.site = os.path.abspath(loop), site
        self.run = os.path.dirname(self.loop)
        robots.enforce(self.run)          # I3 (O6/E3): robots.txt read once per host per run (RUN/robots_cache.json); disallowed paths never fetched
        self.plan = jload(os.path.join(self.loop, "plan.json"), {})
        if not self.plan:
            raise SystemExit(f"no plan.json in {self.loop} (run state.py pick first)")
        runcfg = jload(os.path.join(self.run, "run.json"), {})
        self.days = int(runcfg.get("days", 90))
        self.cutoff = (datetime.now(timezone.utc) - timedelta(days=self.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        uni = jload(os.path.join(self.run, "universe.json"), {"rows": []})
        self.rows = {r["ticker"].upper(): r for r in uni["rows"]}
        sp = self.plan.get("sites", {}).get(site, {})
        self.site_plan = sp
        fam = sp.get("family")
        dl = (self.plan.get("families", {}).get(fam) or {}).get("deadline") or self.plan.get("deadline")
        self.stats_path = os.path.join(self.loop, "collect_stats", f"{site}.json")
        self.stats = jload(self.stats_path, {"venue": site, "started": collect.now_iso()})
        if "raw_items_seen" not in self.stats:
            if self.stats.get("requests"):
                self.stats["raw_item_count_incomplete"] = True
            self.stats["raw_items_seen"] = 0
            self.stats["raw_item_pages"] = 0
        self.call_start_requests = self.stats.get("requests", 0)
        self.req_cap_site = int(sp.get("max_requests") or 0)
        self.req_cap_call = int(max_requests or 0)
        if max_seconds:
            dl = min(dl, time.time() + max_seconds) if dl else time.time() + max_seconds
        if dl:
            self.stats["_deadline"] = dl
        self.deadline = dl
        self.cursor_path = os.path.join(self.run, "cursors", f"{site}.json")
        self.cursors = jload(self.cursor_path, {})
        self.out_path = os.path.join(self.loop, f"cand_{site}.jsonl")
        self.seen = set()
        for f in glob.glob(os.path.join(self.run, "loop_*", f"cand_{site}.jsonl")):
            for line in open(f, encoding="utf-8"):
                try:
                    r = json.loads(line); self.seen.add((r["id"], r.get("ticker_hint")))
                except Exception:
                    pass
        self.fh = open(self.out_path, "a", encoding="utf-8")
        self.per = {}
        self.peeks = []
        self.searched = []

    # ---- limits
    def left(self):
        if self.deadline and time.time() >= self.deadline:
            return "deadline"
        # Stockhouse sometimes challenges every request. Two independent
        # blocked probes with no served page are enough to cool this venue for
        # the loop; other venue threads continue normally.
        if self.site == "stockhouse" and self.stats.get("blocked", 0) >= 2 and not self.stats.get("ok", 0):
            return "venue_blocked"
        if self.req_cap_site and self.stats.get("requests", 0) >= self.req_cap_site:
            return "site_request_budget"
        if self.req_cap_call and self.stats.get("requests", 0) - self.call_start_requests >= self.req_cap_call:
            return "call_request_budget"
        return None

    # ---- records
    def tick(self, t):
        return self.per.setdefault(t, {"t": t, "fetched": 0, "new": 0, "sig": 0, "oldest": None})

    def write(self, rec):
        rec["collector"] = self.site
        t = (rec.get("ticker_hint") or "").upper()
        p = self.tick(t)
        p["fetched"] += 1
        d = (rec.get("date") or "")[:19]
        if d and (p["oldest"] is None or d < p["oldest"]):
            p["oldest"] = d
        if d < self.cutoff[:19]:
            self.stats["older_than_window"] = self.stats.get("older_than_window", 0) + 1
            return
        key = (rec["id"], rec.get("ticker_hint"))
        if key in self.seen:
            self.stats["duplicates"] = self.stats.get("duplicates", 0) + 1
            return
        self.seen.add(key)
        self.fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.stats["written"] = self.stats.get("written", 0) + 1
        # Let a read-only early-review snapshot see complete batches while
        # this collector continues. Each venue still owns its output file.
        if self.stats["written"] % 30 == 0:
            self.fh.flush()
        p["new"] += 1
        if signal(rec.get("text")):
            p["sig"] += 1
            if len(self.peeks) < 200:
                self.peeks.append((t, (rec.get("text") or "").replace("\n", " ")[:140]))

    def line_writer(self):
        ctx = self

        class LW:
            def write(self, s):
                for ln in s.splitlines():
                    if ln.strip():
                        ctx.write(json.loads(ln))
        return LW()

    def mark(self, t, pages, more=None, note=None):
        row = {"t": t, "pages": pages, **{k: v for k, v in self.tick(t).items() if k != "t"}, "more": more}
        if note:
            row["note"] = note
        self.searched.append(row)
        self.per[t].update({"more": more, **({"note": note} if note else {})})

    def close(self, stopped=None, peek=0, out=None):
        self.fh.close()
        if stopped:
            self.stats.setdefault("stops", []).append(stopped)
        st = {k: v for k, v in self.stats.items() if not k.startswith("_")}
        st["block_rate"] = round(st.get("blocked", 0) / st["requests"], 3) if st.get("requests") else 0.0
        jsave(self.stats_path, st)
        jsave(self.cursor_path, self.cursors)
        with open(os.path.join(self.loop, f"searched_{self.site}.jsonl"), "a", encoding="utf-8") as f:
            for r in self.searched:
                f.write(json.dumps({**r, "at": collect.now_iso()}) + "\n")
        rows = sorted((p for p in self.per.values() if p["fetched"]), key=lambda p: (-p["sig"], -p["new"]))
        for p in rows[:25]:
            print(json.dumps({k: v for k, v in p.items() if v not in (None, 0) or k in ("t", "new")}, ensure_ascii=False), file=out)
        if peek:
            for t, s in self.peeks[:peek]:
                print(f"peek {t}| {s}", file=out)
        print(json.dumps({"site": self.site, "tickers": len(self.searched), "with_posts": len(rows), "new": sum(p["new"] for p in self.per.values()),
                          "signal": sum(p["sig"] for p in self.per.values()), "requests": self.stats.get("requests", 0) - self.call_start_requests,
                          "blocked": self.stats.get("blocked", 0), **({"rate_limited": self.stats["rate_limited"]} if self.stats.get("rate_limited") else {}),
                          "stopped": stopped, "seconds_left": round(self.deadline - time.time()) if self.deadline else None}), file=out)


# ---------------------------------------------------------------- per-venue pulls (one ticker each; Deadline propagates)
def row_of(ctx, t):
    r = ctx.rows.get(t.upper())
    if not r:
        raise KeyError(t)
    return r


def pull_stocktwits(ctx, r, pages, from_start):
    t = r["ticker"].upper()
    cur = ctx.cursors.setdefault("maxid", {})
    maxid = None if from_start else cur.get(t)
    if maxid == "end":
        ctx.mark(t, 0, False, "window start already reached"); return
    n, more, note = 0, True, None
    try:
        for _ in range(pages):
            rb = ctx.stats.get("robots_disallowed", 0)
            d = collect.get_json(f"https://api.stocktwits.com/api/2/streams/symbol/{t}.json" + (f"?max={maxid}" if maxid else ""), collect.UA_SCRIPT, stats=ctx.stats)
            if ctx.stats.get("robots_disallowed", 0) > rb:
                # I3 (O6/E3): only symbol streams and single messages are covered by the API exception; anything else robots.txt refuses
                more = False; note = "disallowed by robots.txt"; break
            n += 1
            if not d or not d.get("messages"):
                more = False; break
            for m in d["messages"]:
                u = m.get("user", {})
                ctx.write({"id": f"stocktwits:{m['id']}", "venue": "stocktwits", "url": f"https://stocktwits.com/{u.get('username')}/message/{m['id']}",
                           "text": m["body"], "author": u.get("username"), "date": m["created_at"], "followers": u.get("followers"),
                           "ticker_hint": t, "name_hint": r["name"], "fetched_at": collect.now_iso()})
            maxid = d["messages"][-1]["id"] - 1
            if d["messages"][-1]["created_at"] < ctx.cutoff or not d.get("cursor", {}).get("more"):
                more = False; break
            budget.nap(0.4, ctx.stats)
    finally:
        cur[t] = maxid if more else "end"
        ctx.mark(t, n, more, note)


def pull_ihub(ctx, r, pages, from_start):
    t = r["ticker"].upper()
    b = ctx.cursors.setdefault("board", {})
    nx = ctx.cursors.setdefault("next", {})
    if getattr(ctx, "board_override", None) and t in ctx.board_override:
        b[t] = [ctx.board_override[t], "", 0]     # I3 (O6): a board URL found by a web search (iHub's own board search is disallowed by robots.txt)
    if t not in b:
        board, why = boards.ihub_find_board(r, ctx.stats)
        if why == "robots":
            ctx.mark(t, 0, None, "board search disallowed by robots.txt: pass --board <board URL> from a search result"); return
        if board:
            b[t] = list(board)
        elif why == "no board":
            b[t] = None                       # dead: skipped in later loops
        else:
            ctx.mark(t, 0, None, f"board lookup failed ({why})"); return     # not stored: may be retried
    if b[t] is None:
        ctx.mark(t, 0, False, "no iHub board"); return
    start = None if from_start else nx.get(t)
    if start == "end":
        ctx.mark(t, 0, False, "window start already reached"); return
    posts = boards.ihub_board_posts(r, b[t][0], ctx.cutoff, pages, ctx.stats, start=start)
    for p in posts:
        ctx.write(p)
    nxt = ctx.stats.pop("_ihub_next", None)
    nx[t] = nxt if nxt else "end"
    ctx.mark(t, pages, bool(nxt))
    stop = ctx.stats.pop("_stop", None)
    if stop:
        raise stop


def pull_tradingview(ctx, r, pages, from_start):
    t = r["ticker"].upper()
    cur = ctx.cursors.setdefault("prev", {})
    ex = boards.EXCH.get(r.get("exchange") or "", "NASDAQ")
    url = None if from_start else cur.get(t)
    if url == "end":
        ctx.mark(t, 0, False, "window start already reached"); return
    url = url or f"{boards.TV}/api/v1/minds/?symbol={urllib.parse.quote(ex + ':' + t)}"
    n, more = 0, True
    try:
        for _ in range(pages):
            code, body = boards.fetch(url, "tradingview", ctx.stats)
            n += 1
            if code != 200:
                more = code not in (404, 403); break
            d = json.loads(body)
            res = d.get("results") or []
            boards._raw(ctx.stats, len(res))
            for m in res:
                if m.get("hidden") or m.get("access") != "public":
                    continue
                ctx.write(boards._rec("tradingview", m["uid"], m["url"], m.get("text") or "", (m.get("author") or {}).get("username"), m["created"], r))
            if not res or res[-1]["created"] < ctx.cutoff or not d.get("prev"):
                more = False; break
            url = boards.TV + d["prev"]
    finally:
        cur[t] = url if more else "end"
        ctx.mark(t, n, more)


def pull_board_once(ctx, r, fn, note_empty):
    """Stockhouse (first page only is public) and Bluesky (newest 100 only without login): one pull per ticker per run."""
    t = r["ticker"].upper()
    done = ctx.cursors.setdefault("done", {})
    if done.get(t):
        ctx.mark(t, 0, False, "already read (no deeper pages without login)"); return
    terminal = ("ok", "http_400", "http_404", "http_410")
    before = {key: ctx.stats.get(key, 0) for key in terminal}
    fn([r], ctx.write, ctx.cutoff, 1, ctx.stats)
    served_or_absent = any(ctx.stats.get(key, 0) > before[key] for key in terminal)
    if served_or_absent:
        done[t] = collect.now_iso()
    ctx.mark(t, 1, not served_or_absent,
             (None if ctx.tick(t)["fetched"] else note_empty) if served_or_absent else "board page not served; retry later")


def pull_company_subs(ctx, r, pages, from_start):
    t = r["ticker"].upper()
    # G1: the ticker-subreddit snowball (plan snowball_full) reads each verified subreddit over the whole window once per run; every
    # discovered subreddit passes the collision check first (results remembered in the run's cursor, rejects go to the register)
    full = t in set(ctx.site_plan.get("snowball_full") or [])
    done = ctx.cursors.setdefault("full_done", {})
    if full and done.get(t):
        ctx.mark(t, 0, False, "ticker subreddits already read over the window in this run"); return
    checked, found = ctx.cursors.setdefault("checked", {}), ctx.cursors.setdefault("found", {})
    depth_state = ctx.cursors.setdefault("depth", {})
    # H1: subreddit lists and collision checks resolved by earlier runs (or by this run's background snowball) come from the
    # source register, so they cost no request; new results go back into it
    reg_path = (jload(os.path.join(ctx.run, "run.json"), {}) or {}).get("sources")
    if reg_path:
        try:
            import registry
            rf, rc = registry.sub_cache(registry.load_register(reg_path)[0])
            for k, v in rf.items():
                found.setdefault(k, v)
            for k, v in rc.items():
                checked.setdefault(k, v)
        except Exception:
            reg_path = None
    failed_checks_before = len((ctx.stats.get("subs_check_failed") or {}).get(t) or [])
    failed_discovery_before = len(ctx.stats.get("subs_discovery_incomplete") or [])
    collect.company_subs([r], ctx.line_writer(), ctx.days, ctx.stats, pages, skip=ctx.site_plan.get("skip_subs") or (),   # O0: retired in the register
                         checked=checked, full=full, found=found, depth_state=depth_state if full else None)
    if reg_path:
        try:
            registry.merge_sub_cache(reg_path, {t: found[t]} if t in found else {}, {k: v for k, v in checked.items() if v.get("ticker") == t})
        except Exception:
            pass
    read_subs = (ctx.stats.get("subs_read") or {}).get(t) or []
    incomplete = (len((ctx.stats.get("subs_check_failed") or {}).get(t) or []) > failed_checks_before
                  or len(ctx.stats.get("subs_discovery_incomplete") or []) > failed_discovery_before
                  or any(not (depth_state.get(sub) or {}).get("complete") for sub in read_subs))
    if full and not incomplete:
        done[t] = collect.now_iso()
        ctx.stats.setdefault("snowball_full_done", []).append(t)
    note = "company subreddit read incomplete; resume next pull" if full and incomplete else (
        None if read_subs else ("no company subreddit" if not (ctx.stats.get("subs") or {}).get(t) else "only name-collision subreddits"))
    ctx.mark(t, collect.FULL_COMMENT_PAGES if full else pages, incomplete if full else None, note)


def pull_reddit_subs(ctx, subs, pages_per_sub, from_start):
    rows = list(ctx.rows.values())
    start = {} if from_start else ctx.cursors.get("per_sub_oldest", {})
    try:
        collect.reddit_archive(rows, ctx.line_writer(), ctx.days, ctx.stats, subs, pages_per_sub, start)
    finally:
        ctx.cursors["per_sub_oldest"] = {**ctx.cursors.get("per_sub_oldest", {}), **(ctx.stats.get("per_sub_oldest") or {})}
        for t, p in ctx.per.items():
            ctx.searched.append({"t": t, "pages": 0, **{k: v for k, v in p.items() if k != "t"}, "via": "market_subs"})


PULL = {"stocktwits": pull_stocktwits, "ihub": pull_ihub, "tradingview": pull_tradingview, "company_subs": pull_company_subs,
        "stockhouse": lambda c, r, p, f: pull_board_once(c, r, boards.stockhouse, "no U.S. bullboard"),
        "bluesky": lambda c, r, p, f: pull_board_once(c, r, boards.bluesky, "no posts")}


def run_pull(site, loop, tickers=None, use_plan=False, pages=0, max_requests=0, max_seconds=0, peek=0, from_start=False, subs="", pages_per_sub=0, out=None,
             board=""):
    """Pull one site for some tickers. Returns nothing; prints the short summary. Safe to call repeatedly (dedupe, resume).
    I3 (O6): board (iHub only) = a board URL or path for the single ticker given (iHub's board search is disallowed by robots.txt)."""
    ctx = Ctx(loop, site, max_requests, max_seconds)
    if board and site == "ihub":
        path = urllib.parse.urlparse(board).path if board.startswith("http") else board
        path = "/" + path.strip("/") + "/"
        ctx.board_override = {t.strip().upper(): path for t in (tickers or "").split(",") if t.strip()}
    sp = ctx.site_plan
    stopped = None
    try:
        if site == "reddit_archive":
            # O0: the subreddits and their pages come from the source register's allocation (plan pages_by_sub, Thompson sampling);
            # --subs / --pages-per-sub override it; collect.MARKET_SUBS is only the fallback when a plan has neither
            pbs = sp.get("pages_by_sub") or {}
            if subs:
                ss = [s for s in subs.split(",") if s]
                pp = pages_per_sub or {s: int(pbs.get(s) or sp.get("pages") or 40) for s in ss}
            elif pbs:
                ss = list(pbs)
                pp = {s: pages_per_sub or int(n) for s, n in pbs.items()}
            else:
                ss = list(sp.get("subs") or collect.MARKET_SUBS)
                pp = pages_per_sub or int(sp.get("pages") or 40)
            pull_reddit_subs(ctx, ss, pp, from_start)
        else:
            if use_plan:
                deep = set(sp.get("deep") or [])
                pbt = sp.get("pages_by_ticker") or {}      # V3: snowball lead companies' StockTwits pages (back to the window, <= 25 in all)
                todo = [(t, int(pbt.get(t) or (sp.get("deep_pages") or sp.get("pages") or 3) if t in deep else int(sp.get("pages") or 3))) for t in (sp.get("tickers") or [])]
                if pages:
                    todo = [(t, pages) for t, _ in todo]
            else:
                todo = [(t.strip().upper(), pages or int(sp.get("pages") or 3)) for t in (tickers or "").split(",") if t.strip()]
            done_now = set()
            for t, pg in todo:
                if t in done_now:
                    continue
                why = ctx.left()
                if why:
                    stopped = why; break
                try:
                    r = row_of(ctx, t)
                except KeyError:
                    ctx.searched.append({"t": t, "pages": 0, "note": "not in the run's universe (activist, non-U.S. or over the cap)"}); continue
                done_now.add(t)
                PULL[site](ctx, r, pg, from_start)
    except budget.VenueDown:
        stopped = "venue_down"; ctx.stats["venue_down"] = True
    except Deadline:
        stopped = "deadline"
    except Exception as e:  # recorded, never fatal for the loop
        stopped = f"error: {type(e).__name__}: {str(e)[:120]}"
        ctx.stats["error"] = stopped
    ctx.close(stopped, peek, out)


def main(site):
    ap = argparse.ArgumentParser(description=f"collector tool: {site}")
    ap.add_argument("--loop", required=True)
    ap.add_argument("--tickers", default="")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--pages", type=int, default=0)
    ap.add_argument("--max-requests", type=int, default=0)
    ap.add_argument("--max-seconds", type=int, default=0)
    ap.add_argument("--peek", type=int, default=0)
    ap.add_argument("--from-start", action="store_true")
    if site == "reddit_archive":
        ap.add_argument("--subs", default="")
        ap.add_argument("--pages-per-sub", type=int, default=0)
    if site == "ihub":
        ap.add_argument("--board", default="", help="I3 (O6): iHub board URL for the one ticker given (the board search is disallowed by robots.txt)")
    a = ap.parse_args()
    if site != "reddit_archive" and not a.plan and not a.tickers:
        ap.error("give --plan or --tickers")
    run_pull(site, a.loop, a.tickers, a.plan, a.pages, a.max_requests, a.max_seconds, a.peek, a.from_start,
             getattr(a, "subs", ""), getattr(a, "pages_per_sub", 0), board=getattr(a, "board", ""))
