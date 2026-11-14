"""I1: REDDIT DEPTH. How one accepted company subreddit is read over the run's window through Arctic Shift (venue probe 2026-10-23,
results/venue_probe/reddit-depth.md). H1 paged every comment back to the window start; r/MVIS has about 13,500 comments in 90 days,
so H1's 600 s reached only 2026-08-24 and missed the August offering/reverse-split days where most complaints sit.

Recipe per subreddit (state in a resumable dict, so a start stopped by its time budget continues where it stopped):
  1. posts: every post in the window (paged back until the oldest post read is at or before the window start); the sum of their
     num_comments estimates the subreddit's comment volume in the window.
  2. method:
       full    (estimated comments < FULL_MAX = 2,000, e.g. r/OceanPower): every comment, paged back to the window start;
       keyword (larger, e.g. r/MVIS, r/MVIS2_0): in-subreddit comment body searches for KEYWORDS (about a dozen: dilution, reverse
               split, offering, warrants, CEO, management, board, vote, compensation, shareholders, lied, misleading, proxy), each
               paged back to the window start; then the full comment trees (link_id) of the threads with >= 3 keyword-hit comments
               and of financing / vote-day threads (post title names an offering, reverse split, vote, proxy, meeting, warrants...),
               at most MAX_TREES threads, TREE_PAGES pages each, so replies that agree without repeating a keyword are read too.
  3. coverage: per stream (posts, full comments, each keyword) the oldest date reached and whether it reached the window start;
     a subreddit's window coverage is the share of the window its least-covered stream reached (1.0 = window start reached).
General subreddits (I1): company-driven ticker searches in r/pennystocks, r/Shortsqueeze and r/smallcapstocks (posts query= and
comment body= the ticker), each paged back to the window start or TICKER_PAGES pages; records need company evidence in the text.

I3 FIRST PASS: read_sub(first_pass_requests=N) caps one start's work on a subreddit at N requests and reads each keyword stream only
KW_FIRST_PAGES pages deep (newest first; thread trees wait for the second pass), so one large subreddit cannot stall the queue; the
caller comes back for the rest (read_sub without the cap) when every company had its first pass. A stream stopped by the cap is
'paused' (neither complete nor stalled).
Conduct: Arctic Shift only (reddit.com pages are never fetched); every request goes through collect.get_json, which keeps the one
machine-wide Arctic Shift request stream (collect.as_pace; I3: one request every 1.5 s across all of the run's Reddit processes,
doubled for everyone after an HTTP 429 or the API's timeout answer and recovered after; I1 used 5 s). HTTP 422 and the API's
"Timeout. Maybe slow down" answer are retried after a backoff (15, 30, 45 s), then the stream is left incomplete for the next start;
never worked around. I3: no extra sleep after a request beyond the shared spacing (spacing above the base adds the difference).
A keyword search the archive times out on (422, e.g. r/MVIS 'compensation' unbounded) is asked again, after the backoff, for a
smaller range with the API's own date parameters: bounded to the window, then 30-day slices (same pace, same stream). A keyword
stream still failing in two starts is given up and reported (coverage shows it short of the window start).
No identity work: records carry the handle the archive shows and nothing else.
"""
import re, time, urllib.parse
from collections import Counter
from datetime import datetime, timezone

import budget, collect

FULL_MAX = 2000
KEYWORDS = ("dilution", "reverse split", "offering", "warrants", "CEO", "management", "board", "vote", "compensation",
            "shareholders", "lied", "misleading", "proxy")
FIN_TITLE = re.compile(r"\b(offering|reverse[ -]?split|r/s|vote[sd]?|voting|proxy|annual meeting|special meeting|shareholder meeting|"
                       r"dilut\w*|warrants?|atm|at[- ]the[- ]market|registered direct|private placement|8-k|s-3|424b\d?|financing|"
                       r"capital raise|priced)\b", re.I)
MIN_TREE_HITS = 3
MAX_TREES = 12
TREE_PAGES = 5
GENERAL_SUBS = ("pennystocks", "Shortsqueeze", "smallcapstocks")
TICKER_PAGES = 5
SLICE_S = 30 * 86400      # I1: date slice for a search the archive times out on (HTTP 422) even when bounded to the window
FIRST_PASS_REQUESTS = 40  # I3: requests per subreddit in its first pass (r/MVIS: posts ~4 pages + 13 keywords x 2 pages ~ 30)
KW_FIRST_PAGES = 2        # I3: pages per keyword stream in the first pass (the newest comments first)
SKIP_AUTHORS = {"AutoModerator"}


def iso(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).isoformat(timespec="seconds") if ts else None


def _ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def new_cursor():
    return {"before": None, "pages": 0, "items": 0, "in_window": 0, "matches": 0, "newest": None, "oldest": None, "complete": False,
            "exhausted": False, "errors": 0, "last_error": None, "stalled": False, "capped": False}


def _after_request(spacing, stats):
    """I3: collect.as_pace already spaces every Arctic Shift request machine-wide (1.5 s base, adaptive); a caller's spacing above
    that base adds only the difference (I1 slept the full spacing after every request on top of the pace)."""
    extra = float(spacing or 0) - collect.AS_MIN_GAP
    if extra > 0:
        budget.nap(extra, stats)
    else:
        budget.check(stats)


def _bad(d):
    """None, or an Arctic Shift error answer ({"error": "Timeout. Maybe slow down a bit"}) that carries no data."""
    return d is None or (isinstance(d, dict) and d.get("error") and not d.get("data"))


def page_back(sub, kind, cur, after, stats, spacing, on_item, save=None, extra="", max_pages=0, retries=3, stop=None):
    """Page one subreddit's posts (kind submission) or comments newest first through Arctic Shift, resuming at cur['before'], until
    an item at or before the window start `after` (epoch seconds) has been read. No `after` filter is sent, so reaching the window
    start is proven by an item, not inferred from a short page. extra: more query parameters ("&body=dilution", "&query=MVIS").
    complete = the oldest item read is at or before the window start, or the archive has nothing older (exhausted). A failing page
    (HTTP error, 429 given up, the API's timeout answer) is retried `retries` times (15, 30, 45 s), then the stream is left
    incomplete (stalled) for the next start. max_pages > 0 stops after that many pages (capped, incomplete). Items inside the window
    go to on_item(c). Deadline/VenueDown propagate. I3: stop() -> True pauses the stream before the next request (cur paused)."""
    ep = "posts" if kind == "submission" else "comments"
    tries = 0
    cur["stalled"] = False
    cur.pop("paused", None)
    for k, v in new_cursor().items():
        cur.setdefault(k, v)
    while not cur["complete"]:
        if max_pages and cur["pages"] >= max_pages:
            cur["capped"] = True
            break
        if stop and stop():
            cur["paused"] = True
            break
        mode = cur.get("mode")
        lo = None
        if mode == "bounded":
            lo = int(after)
        elif mode == "sliced":
            lo = max(int(after), int(cur["before"] or time.time()) - SLICE_S)
        url = (f"{collect.AS}/{ep}/search?subreddit={urllib.parse.quote(sub)}&limit=100&sort=desc" + extra
               + (f"&after={lo}" if lo is not None else "") + (f"&before={cur['before']}" if cur["before"] else ""))
        stats.pop("last_http_error", None)
        d = collect.get_json(url, collect.UA_SCRIPT, stats=stats)
        _after_request(spacing, stats)
        if _bad(d):
            cur["errors"] += 1
            cur["last_error"] = stats.get("last_http_error") or ((d or {}).get("error") if isinstance(d, dict) else None) or "network/5xx/429"
            # I1: HTTP 422 on a full-text search is the archive's query timeout (probe: intermittent in big subreddits; r/MVIS
            # 'compensation' and 'misleading' failed every time unbounded). After a backoff the same search is asked for a smaller
            # range, which the API supports: bounded to the window (after=window start), then 30-day slices. Same pace, same stream.
            # I3: at once on the first 422 (it is the archive's query timeout, not a rate limit), after a 5 s pause (I1: a 15 s
            # backoff and a retry first; in the I3 smoke six such 422s on r/MVIS cost about 150 s of a 300 s budget)
            if extra and cur["last_error"] in (422, "as_timeout") and mode != "sliced":
                cur["mode"] = "bounded" if mode is None else "sliced"
                budget.nap(5, stats)
                tries = 0
                continue
            if tries < retries:
                tries += 1
                budget.nap(15 * tries, stats)      # wait longer, then the same page again (never worked around)
                continue
            cur["stalled"] = True
            break
        tries = 0
        data = d.get("data") or []
        cur["pages"] += 1
        for c in data:
            cur["items"] += 1
            if int(c.get("created_utc") or 0) >= after:
                cur["in_window"] += 1
                on_item(c)
        if data and cur["newest"] is None:
            cur["newest"] = iso(data[0]["created_utc"])
        if lo is not None and len(data) < 100:
            # a bounded query answered in full: everything down to lo has been read (proven by the 200 answer, not inferred)
            cur["before"] = lo
            cur["oldest"] = iso(lo)
            if lo <= after:
                cur["complete"] = True
            if save:
                save()
            continue
        if not data:
            cur["exhausted"] = cur["complete"] = True
            break
        last = int(data[-1]["created_utc"])
        if cur["before"] is not None and last >= int(cur["before"]):
            last = int(cur["before"]) - 1             # a page of one second's items: step past it rather than loop
        cur["before"] = last
        cur["oldest"] = iso(last)
        if last <= after:
            cur["complete"] = True
        if save:
            save()
    return cur


def read_tree(link, cur, after, stats, spacing, on_item, save=None, pages=TREE_PAGES, retries=2, stop=None):
    """One thread's comments (link_id) oldest first, at most `pages` pages; items inside the window go to on_item."""
    tries = 0
    cur.pop("paused", None)
    while not cur.get("complete") and cur.get("pages", 0) < pages:
        if stop and stop():
            cur["paused"] = True
            break
        url = f"{collect.AS}/comments/search?link_id=t3_{link}&limit=100&sort=asc" + (f"&after={cur['after']}" if cur.get("after") else "")
        stats.pop("last_http_error", None)
        d = collect.get_json(url, collect.UA_SCRIPT, stats=stats)
        _after_request(spacing, stats)
        if _bad(d):
            cur["errors"] = cur.get("errors", 0) + 1
            if tries < retries:
                tries += 1
                budget.nap(15 * tries, stats)
                continue
            cur["stalled"] = True
            break
        tries = 0
        data = d.get("data") or []
        cur["pages"] = cur.get("pages", 0) + 1
        for c in data:
            cur["items"] = cur.get("items", 0) + 1
            if int(c.get("created_utc") or 0) >= after:
                on_item(c)
        if len(data) < 100:
            cur["complete"] = True
            break
        nxt = int(data[-1]["created_utc"])
        cur["after"] = nxt if nxt != cur.get("after") else nxt + 1
        if save:
            save()
    if cur.get("pages", 0) >= pages and not cur.get("complete"):
        cur["capped"] = True
    return cur


def new_state():
    return {"posts": new_cursor(), "est_comments": 0, "method": None, "full": None, "kw": {}, "hits": {}, "fin_posts": {},
            "tree_plan": None, "trees": {}, "read_ids": [], "comments_read": 0, "posts_read": 0, "complete": False}


def coverage(ds, after):
    """Window coverage of a subreddit read: per stream oldest date and complete; pct = share of the window the least-covered stream
    reached (1.0 = every stream reached the window start)."""
    m = ds.get("method")
    streams = {"posts": ds.get("posts") or {}}
    if m == "full":
        streams["comments"] = ds.get("full") or {}
    elif m == "keyword":
        for k in KEYWORDS:
            streams[f"kw:{k}"] = (ds.get("kw") or {}).get(k) or {}
    now = time.time()
    span = max(1.0, now - after)
    worst, oldest = 1.0, None
    for cur in streams.values():
        if cur.get("complete"):
            continue
        o = _ts(cur.get("oldest")) if cur.get("oldest") else now       # a stream not started yet covers nothing
        worst = min(worst, max(0.0, (now - o) / span))
        oldest = o if oldest is None else max(oldest, o)
    if m is None:
        worst = 0.0
    reached = m is not None and worst >= 1.0
    return {"window_start": iso(after), "reached_window_start": reached, "pct": round(worst, 3),
            "oldest_reached": iso(after) if reached else (iso(oldest) if oldest else None),
            "streams_complete": f"{sum(1 for c in streams.values() if c.get('complete'))}/{len(streams) if m else 2}"}


def read_sub(sub, after, ds, stats, spacing, emit, save=None, full_max=FULL_MAX, max_trees=MAX_TREES, tree_pages=TREE_PAGES,
             keywords=KEYWORDS, first_pass_requests=0, kw_first_pages=KW_FIRST_PAGES):
    """Read one accepted company subreddit by the I1 recipe into the resumable state ds (new_state()). emit(kind, item) is called once
    per post/comment id inside the window (AutoModerator skipped). Returns True when the subreddit is complete.
    I3: first_pass_requests > 0 = the FIRST PASS: at most that many requests in this call, keyword streams at most kw_first_pages
    pages each, no thread trees; ds first_pass_done is set when the pass ended (cap reached or everything it may read was read),
    ds first_pass_requests counts its requests. A later call without the cap reads the rest."""
    seen = set(ds.get("read_ids") or [])
    fp = int(first_pass_requests or 0) > 0
    r0 = int(stats.get("requests", 0) or 0)
    stop = (lambda: int(stats.get("requests", 0) or 0) - r0 >= int(first_pass_requests)) if fp else None
    if not fp:
        for cur in list((ds.get("kw") or {}).values()) + [ds.get("posts") or {}, ds.get("full") or {}]:
            if cur.get("capped") and not cur.get("complete"):
                cur["capped"] = False           # the first pass's page cap is lifted for the rest

    def take(kind, c):
        rid = ("t3_" if kind == "submission" else "") + str(c.get("id"))
        if rid in seen:
            return False
        seen.add(rid)
        if kind == "submission":
            ds["posts_read"] = ds.get("posts_read", 0) + 1
        else:
            ds["comments_read"] = ds.get("comments_read", 0) + 1
        if (c.get("author") or "") not in SKIP_AUTHORS:
            emit(kind, c)
        return True

    def sv():
        ds["read_ids"] = sorted(seen)
        if save:
            save()

    def on_post(c):
        ds["est_comments"] = ds.get("est_comments", 0) + int(c.get("num_comments") or 0)
        if FIN_TITLE.search(c.get("title") or ""):
            ds["fin_posts"][str(c["id"])] = {"title": (c.get("title") or "")[:140], "num_comments": int(c.get("num_comments") or 0),
                                            "date": iso(c.get("created_utc"))}
        take("submission", c)

    def end_first_pass():
        if fp:
            ds["first_pass_done"] = True
            ds["first_pass_requests"] = int(stats.get("requests", 0) or 0) - r0
            sv()

    try:
        page_back(sub, "submission", ds["posts"], after, stats, spacing, on_post, sv, stop=stop)
        if not ds["posts"]["complete"]:
            if ds["posts"].get("paused"):
                end_first_pass()
            return False
        if ds.get("method") is None:
            ds["method"] = "full" if ds.get("est_comments", 0) < full_max else "keyword"
            sv()
        if ds["method"] == "full":
            ds["full"] = ds.get("full") or new_cursor()
            page_back(sub, "comment", ds["full"], after, stats, spacing, lambda c: take("comment", c), sv, stop=stop)
            ds["complete"] = bool(ds["full"]["complete"])
            if not ds["complete"] and ds["full"].get("paused"):
                end_first_pass()
            return ds["complete"]
        # keyword method
        for kw in keywords:
            # I3: a keyword stream starts bounded to the window (after=window start, the same items; the unbounded full-text
            # search is what the archive times out on with HTTP 422)
            cur = ds["kw"].setdefault(kw, {**new_cursor(), "mode": "bounded"})
            if cur["complete"] or cur.get("gave_up"):
                continue
            if fp and stop():
                break

            def on_kw(c, cur=cur):
                if take("comment", c):
                    lk = str(c.get("link_id") or "").replace("t3_", "")
                    if lk:
                        ds["hits"][lk] = ds["hits"].get(lk, 0) + 1
                    cur["matches"] += 1
            page_back(sub, "comment", cur, after, stats, spacing, on_kw, sv, extra="&body=" + urllib.parse.quote(kw),
                      max_pages=kw_first_pages if fp else 0, stop=stop)
            if cur.get("stalled"):          # failing in two starts even sliced: left (reported as not reaching the window start)
                cur["stalled_starts"] = cur.get("stalled_starts", 0) + 1
                cur["gave_up"] = cur["stalled_starts"] >= 2
        if fp:                               # I3: thread trees and deeper keyword pages wait for the second pass
            end_first_pass()
            ds["complete"] = all(c.get("complete") or c.get("gave_up") for c in ds["kw"].values()) and len(ds["kw"]) >= len(keywords) and not ds["fin_posts"] and not any(
                v >= MIN_TREE_HITS for v in ds["hits"].values())
            return ds["complete"]
        if ds["tree_plan"] is None:
            hot = {k: v for k, v in ds["hits"].items() if v >= MIN_TREE_HITS}
            cands = set(hot) | set(ds["fin_posts"])
            nc = {k: (ds["fin_posts"].get(k) or {}).get("num_comments", 0) for k in cands}
            ds["tree_plan"] = sorted(cands, key=lambda k: (-ds["hits"].get(k, 0), -nc[k], k))[:max_trees]
            ds["tree_reasons"] = {k: ([f"{ds['hits'][k]} keyword hits"] if k in hot else []) + (["financing/vote thread"] if k in ds["fin_posts"] else [])
                                  for k in ds["tree_plan"]}
            sv()
        for lk in ds["tree_plan"]:
            cur = ds["trees"].setdefault(lk, {"pages": 0, "items": 0, "complete": False})
            if cur.get("complete") or cur.get("capped"):
                continue
            read_tree(lk, cur, after, stats, spacing, lambda c: take("comment", c), sv, pages=tree_pages)       # (second pass: no cap)
        ds["complete"] = all(c.get("complete") or c.get("gave_up") for c in ds["kw"].values()) and len(ds["kw"]) >= len(keywords) and all(
            (ds["trees"].get(k) or {}).get("complete") or (ds["trees"].get(k) or {}).get("capped") for k in ds["tree_plan"])
        return ds["complete"]
    finally:
        ds["read_ids"] = sorted(seen)


def summary(ds, after):
    """Per-subreddit report: method, posts and comments read, estimated comments, window coverage, keyword streams, threads read."""
    out = {"method": ds.get("method"), "posts_read": ds.get("posts_read", 0), "comments_read": ds.get("comments_read", 0),
           "est_comments_in_window": ds.get("est_comments", 0), "coverage": coverage(ds, after), "complete": ds.get("complete", False),
           **({"first_pass_requests": ds["first_pass_requests"]} if ds.get("first_pass_done") else {})}
    if ds.get("method") == "keyword":
        out["keywords"] = {k: {"matches": v.get("matches", 0), "oldest": v.get("oldest"), "complete": v.get("complete"),
                               **({"query": v["mode"]} if v.get("mode") else {}), **({"gave_up": True} if v.get("gave_up") else {})} for k, v in (ds.get("kw") or {}).items()}
        out["threads_read"] = {k: {"pages": v.get("pages", 0), "complete": v.get("complete"), "why": (ds.get("tree_reasons") or {}).get(k)}
                               for k, v in (ds.get("trees") or {}).items()}
        out["threads_with_3plus_hits"] = sum(1 for v in (ds.get("hits") or {}).values() if v >= MIN_TREE_HITS)
    return out


def ticker_search(r, after, gs, stats, spacing, emit, save=None, subs=GENERAL_SUBS, pages=TICKER_PAGES):
    """I1: company-driven ticker searches in the general subreddits (posts query=, comments body=), each paged back to the window
    start or `pages` pages; one retry on 422/timeout (the probe saw intermittent 422s there). gs: resumable state {sub: {kind:
    cursor}}. Short or common-word tickers are skipped (a body search for them returns unrelated chat). Returns True when done."""
    from match_company import COMMON
    t = (r.get("ticker") or "").upper()
    if len(t) < 3 or t in COMMON:
        gs["skipped"] = "short or common-word ticker"
        return True
    done = True
    for sub in subs:
        for kind, param in (("submission", "query"), ("comment", "body")):
            cur = gs.setdefault(sub, {}).setdefault(kind, new_cursor())
            if cur.get("complete") or cur.get("capped") or cur.get("gave_up"):
                continue
            snap = {k: stats.get(k, 0) for k in ("requests", "rate_limited", "blocked")}
            try:
                page_back(sub, kind, cur, after, stats, spacing, lambda c, kind=kind, sub=sub: emit(sub, kind, c), save,
                          extra=f"&{param}={urllib.parse.quote(t)}", max_pages=pages, retries=1)
            finally:
                for k in snap:
                    cur[k] = cur.get(k, 0) + stats.get(k, 0) - snap[k]
            if cur.get("stalled"):
                cur["stalled_starts"] = cur.get("stalled_starts", 0) + 1
                cur["gave_up"] = cur["stalled_starts"] >= 2         # 422 twice in two starts: leave it, counted, never worked around
                done = done and cur["gave_up"]
    return done


def ticker_summary(gs, after):
    out = {}
    for sub, kinds in (gs or {}).items():
        if not isinstance(kinds, dict):
            continue
        out[sub] = {k: {x: v.get(x) for x in ("pages", "in_window", "matches", "oldest", "complete", "capped", "errors", "last_error", "requests")}
                    for k, v in kinds.items() if isinstance(v, dict)}
    return out
