"""Collectors: pull posts from public venues into one record format. Bulk work is code, not a model.

Record (one JSON per line): id, venue, url, text, author, date (ISO UTC), ticker_hint, name_hint, fetched_at.
Venues:
  stocktwits      public API, per ticker, newest first, pages back to the window start. Rate limit about 800 requests/hour, then HTTP 429.
  reddit_archive  Arctic Shift (public Reddit archive API): comments of whole subreddits by date, matched to the universe locally.
  company_subs    snowball: company subreddits (r/<TICKER>, r/<TICKER>stock, r/<Name>, I1: sibling subreddits such as r/MVIS2_0) via
                  Arctic Shift, comments + submissions (records use venue reddit_archive; submissions have ids reddit:t3_<id> and are
                  re-fetched for the gates from Arctic Shift); the full-window read uses the I1 depth recipe (reddit_depth.py)
  I1: every Arctic Shift request goes through one machine-wide stream (as_pace). I3: one request every 1.5 s by default
  (MICROCAP_AS_GAP), slowed down for every process together on HTTP 429 or the API's timeout answer and recovered after.
  I3: robots.txt is checked before every request when the process enforces it (robots.enforce; collectors, snowball, sweep).
  (C1) The PullPush venue (reddit_search) is removed: it was slow and rate limited. Reddit = Arctic Shift subreddit pulls only.
Time budgets (C1, budget.py): a stats dict carrying "_deadline" stops the collector at that time (search.py keeps what was written);
HTTP 429 waits at most 20 s, at most 3 tries per request, then the request is given up and counted (rate_limited, rate_limit_gave_up).
  ihub, tradingview, stockhouse, bluesky: per-ticker public boards, see boards.py (collectors and live re-fetch for the gates).

usage: python collect.py --venue stocktwits|reddit_archive|company_subs --universe universe.json --out candidates.jsonl --cache DIR [--pages 6] [--max-tickers N] [--days 90]
Appends to <out> and prints one JSON stats line (requests, blocked, items) for the stage-survival ledger.
"""
import argparse, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

UA_BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
UA_SCRIPT = "script:microcap-leads:v0.4 (research; contact: amermans@ucsd.edu)"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "leads-verify", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from match_company import name_variants  # noqa: E402
import budget  # noqa: E402
import robots  # noqa: E402  (I3, as O6/E3: robots.txt compliance for automated collection)
from budget import Deadline, nap  # noqa: E402,F401


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


AS_HOST = "https://arctic-shift.photon-reddit.com/"
AS_DEFAULT_GAP = 1.5      # I3: H1's spacing (H1 live: 0 rate limits at 1.5 s); I1's 5 s single stream starved the snowball (65 requests in 1,147 s)
AS_FLOOR_GAP = 1.5        # never closer than this (Arctic Shift asks for 1-4 s between requests)
AS_MAX_GAP = 12.0         # adaptive slow-down ceiling


def _gap():
    try:
        return max(AS_FLOOR_GAP, float(os.environ.get("MICROCAP_AS_GAP") or AS_DEFAULT_GAP))
    except ValueError:
        return AS_DEFAULT_GAP


# ONE Arctic Shift request stream per machine across the sweep, the background snowball, the loop's reddit collectors and the gates'
# re-fetches (venue probe 2026-10-23: two unpaced parallel streams drew HTTP 429 and "Timeout. Maybe slow down a bit").
# I3: base spacing AS_MIN_GAP = 1.5 s (MICROCAP_AS_GAP may raise it; never below 1.5 s). ADAPTIVE: an HTTP 429 or the API's timeout
# answer doubles the shared spacing (<= AS_MAX_GAP, kept in AS_GAP_FILE so every process slows down together); after AS_RECOVER_S
# seconds without trouble each successful request takes a quarter off again, back down to the base spacing.
# The slot file keeps I1's format (one float), so a process of an older node on the same machine still shares the same stream.
AS_MIN_GAP = _gap()
AS_PACE_FILE = os.path.join(__import__("tempfile").gettempdir(), "microcap-leads-arctic-shift.pace")
AS_GAP_FILE = AS_PACE_FILE + ".gap"
AS_RECOVER_S = 20.0
AS_GAP_TTL = 900.0        # a slow-down older than this is forgotten (a crashed run leaves no lasting penalty)


def _lock_acquire(lock, wait=30):
    t_end = time.time() + wait
    while True:
        try:
            return os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > 5:       # a crashed holder (the lock is held for milliseconds)
                    os.remove(lock)
                    continue
            except OSError:
                pass
            if time.time() > t_end:
                return None
            time.sleep(0.02)
        except OSError:
            return None


def _lock_release(fd, lock):
    if fd is not None:
        os.close(fd)
        try:
            os.remove(lock)
        except OSError:
            pass


def _read_gap():
    """(current shared spacing, time of its last change); the base spacing when no fresh slow-down is stored."""
    try:
        d = json.load(open(AS_GAP_FILE, encoding="utf-8"))
        g, at = float(d.get("gap") or 0), float(d.get("at") or 0)
        if time.time() - at < AS_GAP_TTL and g > AS_MIN_GAP:
            return min(AS_MAX_GAP, g), at
    except Exception:
        pass
    return AS_MIN_GAP, 0.0


def as_gap():
    return _read_gap()[0]


def _write_gap(g):
    try:
        tmp = AS_GAP_FILE + f".{os.getpid()}.tmp"
        json.dump({"gap": round(g, 3), "at": time.time(), "base": AS_MIN_GAP}, open(tmp, "w", encoding="utf-8"))
        os.replace(tmp, AS_GAP_FILE)
    except Exception:
        pass


def as_feedback(ok, stats=None):
    """I3 adaptive pacing. ok=False (HTTP 429, the timeout answer): double the shared spacing. ok=True: once AS_RECOVER_S seconds
    passed since the last change, take a quarter off (not below the base). Counted in stats as_slowdowns, as_recoveries, as_gap_max."""
    g, at = _read_gap()
    if ok and (g <= AS_MIN_GAP or time.time() - at < AS_RECOVER_S):
        return                                      # the common case: nothing to change, no lock taken
    lock = AS_GAP_FILE + ".lock"
    fd = _lock_acquire(lock, 5)
    try:
        g, at = _read_gap()
        if not ok:
            ng = min(AS_MAX_GAP, max(g, AS_MIN_GAP) * 2)
            _write_gap(ng)
            budget.bump(stats, "as_slowdowns")
            if stats is not None:
                stats["as_gap_max"] = max(float(stats.get("as_gap_max") or 0), ng)
        elif g > AS_MIN_GAP and time.time() - at >= AS_RECOVER_S:
            ng = g * 0.75
            _write_gap(ng if ng > AS_MIN_GAP + 0.01 else AS_MIN_GAP)
            budget.bump(stats, "as_recoveries")
    finally:
        _lock_release(fd, lock)


def as_pace(stats=None):
    """One Arctic Shift request stream shared by every process of the run. I1: each request reserves the next free slot (the last
    reserved slot + the spacing) under a short lock and then sleeps until its slot outside the lock, so waiting processes queue in
    order. I3: the spacing is the shared adaptive one (as_gap(): 1.5 s, more after a 429 or a timeout answer)."""
    lock = AS_PACE_FILE + ".lock"
    fd = _lock_acquire(lock, 30)
    slot = time.time()
    gap = as_gap()
    try:
        try:
            last = float(open(AS_PACE_FILE, encoding="utf-8").read().strip() or 0)
        except Exception:
            last = 0.0
        if last > slot + 600:                                       # a clock jump or a corrupt file: start afresh
            last = 0.0
        slot = max(slot, last + gap)
        try:
            open(AS_PACE_FILE, "w", encoding="utf-8").write(f"{slot:.3f}")
        except Exception:
            pass
    finally:
        _lock_release(fd, lock)
    wait = slot - time.time()
    if wait > 0:
        if stats is not None:
            stats["as_pace_waits"] = stats.get("as_pace_waits", 0) + 1
            stats["as_pace_wait_s"] = round(stats.get("as_pace_wait_s", 0) + wait, 1)
        dl = (stats or {}).get("_deadline")
        if dl and time.time() + wait > dl:
            time.sleep(max(0.0, dl - time.time()))
            budget.check(stats)
        time.sleep(wait)


def get_json(url, ua, retries=3, stats=None, sleep429=20):
    """GET JSON with an honest UA. 429: back off <= 20 s, at most 3 tries (budget.py). Checks the venue deadline before every request.
    A request that still fails after its retries (5xx, network) counts as failed; several in a row stop the venue (budget.VenueDown).
    H1: Arctic Shift requests also keep the machine-wide spacing (as_pace); the last HTTP error code is kept in stats last_http_error."""
    n429 = 0
    ok, _why = robots.check(url, stats)      # I3 (O6/E3): robots.txt, enforced in collection processes; a disallowed URL is never requested
    if not ok:
        return None
    is_as = url.startswith(AS_HOST)
    for _ in range(retries):
        budget.check(stats)
        if is_as:
            as_pace(stats)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}), timeout=40) as r:
                if stats is not None:
                    stats["requests"] = stats.get("requests", 0) + 1
                    stats["_consec_fail"] = 0
                d = json.loads(r.read().decode("utf-8", "replace"))
            # I1: Arctic Shift answers an overloaded query with {"error": "Timeout. Maybe slow down a bit"} and no data; that is a
            # failure to back off from, not an empty result (an empty page would end a stream as if the window were read)
            if is_as and isinstance(d, dict) and d.get("error") and not d.get("data"):
                budget.bump(stats, "as_timeout")
                if stats is not None:
                    stats["last_http_error"] = "as_timeout"
                as_feedback(False, stats)            # I3: every process slows down together
                nap(10, stats)
                continue
            if is_as:
                as_feedback(True, stats)             # I3: recover towards the base spacing
            if stats is not None and isinstance(d, dict):
                # Raw post/comment occurrences returned by successful source pages, before any
                # date, company, keyword, or duplicate filter. Discovery and live-check calls
                # have different endpoints and are deliberately excluded.
                items = None
                if is_as and ("/api/posts/search" in url or "/api/comments/search" in url):
                    items = d.get("data")
                elif "/api/2/streams/symbol/" in url:
                    items = d.get("messages")
                if isinstance(items, list):
                    stats["raw_items_seen"] = stats.get("raw_items_seen", 0) + len(items)
                    stats["raw_item_pages"] = stats.get("raw_item_pages", 0) + 1
            return d
        except urllib.error.HTTPError as e:
            if stats is not None:
                stats["requests"] = stats.get("requests", 0) + 1
                budget.bump(stats, f"http_{e.code}")
                stats["last_http_error"] = e.code
            e.close()
            if e.code == 429:
                n429 += 1
                if is_as:
                    as_feedback(False, stats)        # I3: every process slows down together
                if not budget.backoff_429(stats, n429):
                    return None
            elif e.code == 422 and is_as:
                # Arctic Shift sometimes returns 422 for an otherwise valid
                # query and serves the same request on retry. Treating it as
                # an empty page falsely marks a subreddit stream complete.
                # Retry the identical public query; the normal retry count
                # and venue deadline still apply.
                budget.bump(stats, "as_422_retries")
                nap(2, stats)
            elif e.code in (403, 404, 422):
                if stats is not None and e.code == 403:
                    stats["blocked"] = stats.get("blocked", 0) + 1
                return None
            else:
                nap(3, stats)
        except Deadline:
            raise
        except Exception:
            budget.bump(stats, "network_errors")
            nap(3, stats)
    budget.failed(stats)
    return None


# ---------------------------------------------------------------- StockTwits
def stocktwits(rows, out, cache, pages, cutoff_iso, stats, cache_only=False):
    os.makedirs(os.path.join(cache, "stocktwits"), exist_ok=True)
    for r in rows:
        t, stop = r["ticker"], None
        cf = os.path.join(cache, "stocktwits", t + ".json")
        if os.path.exists(cf) and time.time() - os.path.getmtime(cf) < 12 * 3600:
            msgs = json.load(open(cf, encoding="utf-8"))
            stats["cache_hits"] = stats.get("cache_hits", 0) + 1
        elif cache_only:
            stats["skipped_uncached"] = stats.get("skipped_uncached", 0) + 1
            continue
        else:
            msgs, maxid = [], None
            try:
                for _ in range(pages):
                    d = get_json(f"https://api.stocktwits.com/api/2/streams/symbol/{t}.json" + (f"?max={maxid}" if maxid else ""), UA_SCRIPT, stats=stats)     # V1: honest UA (served normally)
                    if not d or not d.get("messages"):
                        break
                    for m in d["messages"]:
                        u = m.get("user", {})
                        msgs.append({"id": m["id"], "text": m["body"], "author": u.get("username"), "date": m["created_at"], "followers": u.get("followers")})
                    maxid = d["messages"][-1]["id"] - 1
                    if d["messages"][-1]["created_at"] < cutoff_iso or not d.get("cursor", {}).get("more"):
                        break
                    nap(0.4, stats)
            except Deadline as e:
                stop = e             # keep the pages already read for this ticker, then stop the venue
            if not stop:
                json.dump(msgs, open(cf, "w", encoding="utf-8"))
        for m in msgs:
            if m["date"] >= cutoff_iso:
                out.write(json.dumps({"id": f"stocktwits:{m['id']}", "venue": "stocktwits", "url": f"https://stocktwits.com/{m['author']}/message/{m['id']}",
                                      "text": m["text"], "author": m["author"], "date": m["date"], "followers": m.get("followers"),
                                      "ticker_hint": t, "name_hint": r["name"], "fetched_at": now_iso()}, ensure_ascii=False) + "\n")
                stats["items"] = stats.get("items", 0) + 1
        stats["tickers"] = stats.get("tickers", 0) + 1
        if stop:
            raise stop


# ---------------------------------------------------------------- Reddit via Arctic Shift
MARKET_SUBS = ["pennystocks", "stocks", "investing", "ValueInvesting", "StockMarket", "Shortsqueeze", "RobinHoodPennyStocks", "smallcapstocks", "wallstreetbets", "SecurityAnalysis"]
GENERIC = {"global", "united", "american", "first", "digital", "energy", "capital", "bank", "health", "medical", "systems", "solutions", "network", "networks"}


def build_matcher(rows):
    """Map lowercase name variants and tickers to universe rows, so a comment can be matched to a company without a model."""
    by_name, by_ticker = {}, {}
    for r in rows:
        by_ticker[r["ticker"].upper()] = r
        # Reddit has no per-company query, so a loose fragment ("international", "ready", "arrive") matches unrelated chat.
        # Keep only the full company name (with and without the legal suffix), and only when it is two words or a long distinctive single word.
        base, core = name_variants(r["name"])[:2] if len(name_variants(r["name"])) >= 2 else (r["name"], r["name"])
        for v in {base, core}:
            k = re.sub(r"[^a-z0-9&' ]+", " ", v.lower()).strip()
            k = re.sub(r"\s+", " ", k)
            if k and k not in GENERIC and (len(k.split()) >= 2 or len(k) >= 9):
                by_name.setdefault(k, r)
    return by_name, by_ticker


def match_comment(text, by_name, by_ticker):
    hits = {}
    for c in re.findall(r"\$([A-Za-z]{1,5})\b", text):
        r = by_ticker.get(c.upper())
        if r:
            hits[r["ticker"]] = r
    words = re.findall(r"[a-z0-9&']+", text.lower())
    for n in (1, 2, 3):
        for i in range(len(words) - n + 1):
            key = " ".join(words[i:i + n])
            r = by_name.get(key)
            if r and (n > 1 or re.search(r"(?<![A-Za-z])" + key[0].upper() + re.escape(key[1:]) + r"(?![A-Za-z])", text)):   # a one-word name must be capitalized, or it is just a word
                hits[r["ticker"]] = r
    return list(hits.values())


def reddit_archive(rows, out, days, stats, subs, pages_per_sub, start_before=None):
    """Whole market subreddits newest first, matched to the universe locally. C1: with a deadline in stats, each subreddit gets an equal
    share of the remaining time, so a slow subreddit cannot starve the others. start_before {sub: created_utc} resumes below a point
    (the snowball starts where the seed search stopped). Records per_sub_oldest {sub: created_utc} for that."""
    by_name, by_ticker = build_matcher(rows)
    after = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    # O0: pages_per_sub may be a dict {sub: pages} (the source register's allocation); time is shared in proportion to pages
    pps = pages_per_sub if isinstance(pages_per_sub, dict) else {s: pages_per_sub for s in subs}
    for idx, sub in enumerate(subs):
        before, n = (start_before or {}).get(sub), 0
        dl = stats.get("_deadline")
        left_pages = sum(int(pps.get(x, 0)) for x in subs[idx:]) or 1
        sub_end = time.time() + (dl - time.time()) * int(pps.get(sub, 0)) / left_pages if dl else None
        snap = {k: stats.get(k, 0) for k in ("requests", "blocked", "rate_limited", "items")}
        try:
            _reddit_sub_pages(sub, int(pps.get(sub, 0)), before, sub_end, after, by_name, by_ticker, out, stats)
        finally:
            ps = stats.setdefault("per_sub_stats", {}).setdefault(sub, {"requests": 0, "blocked": 0, "rate_limited": 0, "posts": 0})
            for k, kk in (("requests", "requests"), ("blocked", "blocked"), ("rate_limited", "rate_limited"), ("items", "posts")):
                ps[kk] += stats.get(k, 0) - snap[k]


def _reddit_sub_pages(sub, npages, before, sub_end, after, by_name, by_ticker, out, stats):
        n = 0
        for _ in range(npages):
            if sub_end and time.time() >= sub_end:
                stats.setdefault("subs_time_share_used", []).append(sub)
                break
            url = f"https://arctic-shift.photon-reddit.com/api/comments/search?subreddit={sub}&after={after}&limit=100&sort=desc" + (f"&before={before}" if before else "")
            d = get_json(url, UA_SCRIPT, stats=stats, sleep429=20)
            if d is None:
                stats.setdefault("subs_fetch_failed", []).append({"sub": sub, "kind": "comment", "before": before,
                                                                  "error": stats.get("last_http_error")})
                break
            data = (d or {}).get("data") or []
            if not data:
                break
            for c in data:
                body = c.get("body") or ""
                if len(body) < 40 or body in ("[removed]", "[deleted]"):
                    continue
                for r in match_comment(body, by_name, by_ticker)[:2]:
                    out.write(json.dumps({"id": f"reddit:{c['id']}", "venue": "reddit_archive", "url": "https://www.reddit.com" + c.get("permalink", ""),
                                          "text": body, "author": c.get("author"),
                                          "date": datetime.fromtimestamp(c["created_utc"], timezone.utc).isoformat(timespec="seconds"),
                                          "subreddit": sub, "ticker_hint": r["ticker"], "name_hint": r["name"], "fetched_at": now_iso()}, ensure_ascii=False) + "\n")
                    stats["items"] = stats.get("items", 0) + 1
                n += 1
            before = data[-1]["created_utc"]
            stats.setdefault("per_sub_oldest", {})[sub] = int(before)
            nap(1.1, stats)
        stats.setdefault("per_sub", {})[sub] = stats.get("per_sub", {}).get(sub, 0) + n


# ---------------------------------------------------------------- Snowball venues (deep pulls on a few companies)
# Only posts that already show evidence of the queried company (the gate-4 matcher) are kept, so the judge never reads unrelated chat.
# (C1) PullPush cross-subreddit search removed: slow and rate limited; Arctic Shift subreddit pulls only.
AS = "https://arctic-shift.photon-reddit.com/api"


def _reddit_rec(kind, c, r, search, stats, out, seen):
    if kind == "comment":
        text, rid = c.get("body") or "", c["id"]
    else:
        title, body = c.get("title") or "", c.get("selftext") or ""
        if body in ("[removed]", "[deleted]"):
            body = ""
        text, rid = (title + "\n\n" + body).strip(), "t3_" + c["id"]
    if len(text) < 40 or text in ("[removed]", "[deleted]") or rid in seen:
        return
    from match_company import match_company
    if not match_company(text, r["ticker"], r["name"])[0] and not search.startswith("sub:"):   # G2: a checked company subreddit is company context
        stats["no_company_evidence"] = stats.get("no_company_evidence", 0) + 1
        return
    seen.add(rid)
    pl = c.get("permalink") or ""
    if not pl and c.get("subreddit"):       # I1: built from ids when the archive row has no permalink (venue probe)
        pl = (f"/r/{c['subreddit']}/comments/{str(c.get('link_id') or '').replace('t3_', '')}/_/{c['id']}/" if kind == "comment"
              else f"/r/{c['subreddit']}/comments/{c['id']}/")
    out.write(json.dumps({"id": f"reddit:{rid}", "venue": "reddit_archive", "url": "https://www.reddit.com" + pl,
                          "text": text, "author": c.get("author"), "date": datetime.fromtimestamp(int(c["created_utc"]), timezone.utc).isoformat(timespec="seconds"),
                          "subreddit": c.get("subreddit"), "search": search, "ticker_hint": r["ticker"], "name_hint": r["name"], "fetched_at": now_iso(),
                          **({"sub_checked": True} if search.startswith("sub:") else {})}, ensure_ascii=False) + "\n")
    stats["items"] = stats.get("items", 0) + 1


LEGAL = re.compile(r"\b(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|llc|l\.?p|n\.?v|s\.?a|class [a-z]|common stock)\b\.?", re.I)
STOCK_CONTEXT = re.compile(r"\b(stock|stocks|shares?|shareholders?|investors?|ticker|earnings|offering|dilution|reverse split|ceo|board|nasdaq|nyse|otc|market cap|sec filing)\b", re.I)
FINANCE_CONTEXT = re.compile(r"\b(stock|stocks|shares?|shareholders?|investors?|ticker|earnings|offering|dilution|reverse split|ceo|nasdaq|nyse|otc|market cap|sec filing)\b", re.I)
COLLISION_CHECK_VERSION = 2  # Bare ticker mentions in sibling subs now require finance context.
AS_SPACING = 1.5      # G1: Arctic Shift wants 1-4 s between requests; 429 backs off (budget.backoff_429). I3: as_pace holds the spacing


def full_name(name):
    """The company name without legal suffixes only ('Coffee Holding', 'Tonix Pharmaceuticals Holding', 'Ocugen')."""
    s = re.sub(r"[,()]", " ", name or "")
    s = LEGAL.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip(" .")


def mentions_company(text, r, sub):
    """G1 collision check unit: does this text mention the ticker (cashtag or standalone uppercase) or the full company name? A name that
    is just the subreddit's own name (r/Ocugen for 'Ocugen') counts only next to a stock word; r/Coffee needs 'Coffee Holding'."""
    from match_company import COMMON
    t = r["ticker"].upper()
    if re.search(r"\$" + re.escape(t) + r"\b", text, re.I):
        return True
    if t not in COMMON and len(t) >= 2 and re.search(r"(?<![A-Za-z0-9$])" + re.escape(t) + r"(?![A-Za-z0-9])", text):
        # A capitalized place or name can collide with a ticker in a sibling
        # subreddit (e.g. MAIA in r/Maia_City). An exact ticker/stock sub is
        # strong context; other subreddits need a finance word nearby.
        sub_l = (sub or "").lower()
        direct = sub_l in (t.lower(), t.lower() + "stock", t.lower() + "stocks")
        if direct or FINANCE_CONTEXT.search(text):
            return True
    fn = full_name(r["name"])
    if len(fn) >= 4 and re.search(r"(?<![A-Za-z0-9])" + re.escape(fn) + r"(?![A-Za-z0-9])", text, re.I):
        same_as_sub = re.sub(r"[^a-z0-9]", "", fn.lower()) == re.sub(r"[^a-z0-9]", "", (sub or "").lower())
        return (not same_as_sub) or bool(STOCK_CONTEXT.search(text))
    return False


def collision_check(sub, r, stats, need=2):
    """G1: accept a company subreddit only if at least `need` of its recent posts/comments mention the ticker or the full company name
    (stops r/Coffee-style name collisions). Reads the newest 100 posts, then the newest 100 comments if needed. -> (ok, hits, read);
    ok None = the subreddit could not be read (undecided, not remembered)."""
    hits, read = 0, 0
    for ep, kind in (("posts", "submission"), ("comments", "comment")):
        d = get_json(f"{AS}/{ep}/search?subreddit={urllib.parse.quote(sub)}&limit=100&sort=desc", UA_SCRIPT, stats=stats, sleep429=20, retries=3)
        nap(max(0.0, AS_SPACING - AS_MIN_GAP), stats)
        if d is None:
            return None, hits, read
        for c in d.get("data") or []:
            read += 1
            text = (c.get("body") or "") if kind == "comment" else ((c.get("title") or "") + "\n" + (c.get("selftext") or ""))
            if mentions_company(text, r, sub):
                hits += 1
        if hits >= need:
            return True, hits, read
    return False, hits, read


SIBLING_SUFFIX = {"stock", "stocks", "investor", "investors", "holders", "shareholders", "bagholders", "longs", "long", "bulls", "dd",
                  "official", "news", "uncensored", "unfiltered", "discussion", "discussions", "community", "apes", "army", "gang", "nation",
                  "owners", "forum", "talk", "chat", "trading", "traders", "real", "true", "free", "inc", "corp"}
MAX_SIBLINGS = 8


def sibling_of(name, prefix):
    """I1: a subreddit name that extends a ticker or company-name prefix the way holders name spillover subreddits: r/MVIS2_0,
    r/MVIS_, r/MVIS2025, r/MvisInvestors, r/MVISBagholders, r/SRXH_Health_Solutions (a digit or '_' right after the prefix, or a
    known suffix such as investors/holders/longs/dd). r/mviso or r/Mvisuals do not count. The collision check still decides."""
    n, p = name.lower(), prefix.lower()
    if not n.startswith(p) or n == p:
        return False
    rem = n[len(p):]
    if rem[0] in "_-0123456789":
        return True
    return rem in SIBLING_SUFFIX or rem.rstrip("s") in SIBLING_SUFFIX


def discover_subs(r, stats):
    """r/<TICKER>, r/<TICKER>stock(s) and r/<Name> found through Arctic Shift's subreddit search (exact names), plus (I1) sibling
    subreddits on the ticker (3+ letters) and company-name prefixes (5+ letters): r/MVIS2_0 next to r/MVIS, at most MAX_SIBLINGS a
    company, in the search's order. Prefixes searched: the ticker, the short name ('Ocean Power' -> OceanPower, 'MicroVision') and
    the name's first word when it is distinctive (6+ letters, e.g. 'Ocugen', 'Tonix' is too short and is the short name already).
    Every subreddit found still has to pass the collision check before it is read."""
    from match_company import name_variants, COMMON
    t = r["ticker"].upper()
    v = name_variants(r["name"])
    names = {re.sub(r"[^a-z0-9]", "", x.lower()) for x in ([v[1]] if len(v) > 1 else []) + [full_name(r["name"])]}
    want = {t.lower(), t.lower() + "stock", t.lower() + "stocks"} | {x for x in names if len(x) >= 3}
    want |= {x + s for x in names if len(x) >= 4 for s in ("stock", "stocks")}       # H1: r/OcugenStock-style names too
    first = re.sub(r"[^A-Za-z0-9]", "", (full_name(r["name"]).split() or [""])[0])
    prefixes = {t} | {re.sub(r"[^A-Za-z0-9]", "", x) for x in ([v[1]] if len(v) > 1 else [])}
    if len(first) >= 6 and first.lower() not in GENERIC:
        prefixes.add(first)
    sib_prefixes = ({t.lower()} if len(t) >= 3 and t not in COMMON else set()) | {p.lower() for p in prefixes if len(p) >= 5 and p.lower() not in GENERIC}
    subs, sibs = set(), []
    if stats is not None:
        stats.pop("_discover_incomplete", None)
    for prefix in sorted(prefixes):
        if len(prefix) < 2:
            continue
        d = None
        for attempt in range(2):          # H1: a failed search is retried once; still failing -> marked incomplete (not cached)
            d = get_json(f"{AS}/subreddits/search?subreddit_prefix={urllib.parse.quote(prefix)}&limit=25", UA_SCRIPT, stats=stats, sleep429=20, retries=3)
            nap(max(0.0, AS_SPACING - AS_MIN_GAP) if d is not None else 10, stats)
            if d is not None:
                break
        if d is None and stats is not None:
            stats["_discover_incomplete"] = True
        for x in (d or {}).get("data") or []:
            dn = x.get("display_name") or ""
            if dn.lower() in want:
                subs.add(dn)
            elif any(sibling_of(dn, p) for p in sib_prefixes) and dn not in sibs:
                sibs.append(dn)
    sibs = [s for s in sibs if s not in subs][:MAX_SIBLINGS]
    if stats is not None and sibs:
        stats.setdefault("subs_siblings", {})[t] = sibs
    return sorted(subs) + sibs


FULL_COMMENT_PAGES, FULL_POST_PAGES = 60, 20     # G1 snowball: up to 6,000 comments and 2,000 posts per subreddit (the window ends it first)


def company_subs(rows, out, days, stats, pages, skip=None, checked=None, full=False, found=None, depth_state=None):
    """Company subreddits (r/<TICKER>, r/<TICKER>stock, r/<Name>) found through Arctic Shift, read back to the window start.
    O0: subreddits in skip (retired in the source register, e.g. name collisions) are not read; per-sub requests and posts in
    stats per_sub_stats for the register.
    G1: every discovered subreddit must pass the collision check (collision_check: >= 2 of its newest posts/comments mention the ticker
    or the full company name); results are remembered in `checked` {sub_lower: {ok, hits, read, ticker, sub}} (the run's cursor) and
    rejects are listed in stats subs_rejected_collision for the source register. full=True (the ticker-subreddit snowball) reads the
    whole 90-day window, comments and posts, date-paged. `found` {ticker: [subs]} caches discovery for the run."""
    skip = {x.lower() for x in (skip or ())}
    checked = checked if checked is not None else {}
    found = found if found is not None else {}
    after = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    after_ts = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    for r in rows:
        t = r["ticker"].upper()
        if t not in found:
            subs = discover_subs(r, stats)
            if stats.pop("_discover_incomplete", None):      # H1: a failed search is not remembered (cursor or register)
                stats.setdefault("subs_discovery_incomplete", []).append(t)
            else:
                found[t] = subs
        else:
            subs = found[t]
        stats.setdefault("subs", {})[t] = list(subs)
        skipped = sorted(x for x in subs if x.lower() in skip)
        if skipped:
            stats.setdefault("subs_skipped_retired", {})[t] = skipped
        seen = set()
        for sub in [x for x in subs if x.lower() not in skip]:
            ck = checked.get(sub.lower())
            if ck is None or (ck.get("ok") and int(ck.get("v") or 1) < COLLISION_CHECK_VERSION):
                ok, hits, read = collision_check(sub, r, stats)
                if ok is None:
                    stats.setdefault("subs_check_failed", {}).setdefault(t, []).append(sub)
                    continue
                ck = checked[sub.lower()] = {"ok": ok, "hits": hits, "read": read, "ticker": t, "sub": sub,
                                             "v": COLLISION_CHECK_VERSION}
            elif ck.get("cached") and ck["ok"]:      # H1: accepted by an earlier run (source register), no check request
                ru = stats.setdefault("subs_reused_from_register", {}).setdefault(t, [])
                if sub not in ru:
                    ru.append(sub)
            if not ck["ok"]:
                rej = stats.setdefault("subs_rejected_collision", {}).setdefault(t, [])
                if sub not in rej:
                    rej.append(sub)
                stats.setdefault("subs_rejected_detail", {})[sub] = {"ticker": t, "hits": ck["hits"], "read": ck["read"]}
                continue
            rd = stats.setdefault("subs_read", {}).setdefault(t, [])
            if sub not in rd:
                rd.append(sub)
            snap = {k: stats.get(k, 0) for k in ("requests", "blocked", "rate_limited", "items")}
            try:
                if full:      # I1: the depth recipe (all posts; every comment, or keyword searches + hot thread trees when large)
                    import reddit_depth
                    ds = depth_state.setdefault(sub, reddit_depth.new_state()) if depth_state is not None else reddit_depth.new_state()
                    try:
                        reddit_depth.read_sub(sub, after_ts, ds, stats, AS_SPACING,
                                              lambda kind, c, sub=sub: _reddit_rec(kind, c, r, f"sub:{sub}", stats, out, seen))
                    finally:
                        stats.setdefault("depth", {})[sub] = reddit_depth.summary(ds, after_ts)
                else:
                    _company_sub_pages(sub, pages, after, r, stats, out, seen)
            finally:
                ps = stats.setdefault("per_sub_stats", {}).setdefault(sub, {"requests": 0, "blocked": 0, "rate_limited": 0, "posts": 0, "ticker": t})
                for k, kk in (("requests", "requests"), ("blocked", "blocked"), ("rate_limited", "rate_limited"), ("items", "posts")):
                    ps[kk] += stats.get(k, 0) - snap[k]
        stats["tickers"] = stats.get("tickers", 0) + 1


def _company_sub_pages(sub, pages, after, r, stats, out, seen, post_pages=None):
            for kind, ep, npages in (("comment", "comments", pages), ("submission", "posts", post_pages or max(1, pages // 3))):
                before = None
                for _ in range(npages):
                    d = get_json(f"{AS}/{ep}/search?subreddit={sub}&after={after}&limit=100&sort=desc" + (f"&before={before}" if before else ""), UA_SCRIPT, stats=stats, sleep429=20, retries=3)
                    if d is None:
                        stats.setdefault("subs_fetch_failed", []).append({"sub": sub, "kind": kind, "before": before,
                                                                          "error": stats.get("last_http_error")})
                        break
                    data = (d or {}).get("data") or []
                    for c in data:
                        _reddit_rec(kind, c, r, f"sub:{sub}", stats, out, seen)
                    nap(max(0.0, AS_SPACING - AS_MIN_GAP), stats)
                    if len(data) < 100:
                        break
                    before = int(data[-1]["created_utc"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--venue", required=True, choices=["stocktwits", "reddit_archive", "company_subs"])
    ap.add_argument("--universe", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--pages", type=int, default=6)
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--max-tickers", type=int, default=0)
    ap.add_argument("--subs", default=",".join(MARKET_SUBS))
    ap.add_argument("--pages-per-sub", type=int, default=40)
    ap.add_argument("--cache-only", action="store_true", help="StockTwits: use cached tickers only and never call the API (for evaluation runs, to avoid rate-limit waits)")
    a = ap.parse_args()
    robots.enforce()          # I3: the command-line collector is a collection process too (StockTwits symbol streams: team exception)
    rows = json.load(open(a.universe, encoding="utf-8"))["rows"]
    if a.max_tickers:
        rows = rows[: a.max_tickers]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=a.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    os.makedirs(a.cache, exist_ok=True)
    stats = {"venue": a.venue, "started": now_iso()}
    t0 = time.time()
    with open(a.out, "a", encoding="utf-8") as out:
        if a.venue == "stocktwits":
            stocktwits(rows, out, a.cache, a.pages, cutoff, stats, a.cache_only)
        elif a.venue == "reddit_archive":
            reddit_archive(rows, out, a.days, stats, [s for s in a.subs.split(",") if s], a.pages_per_sub)
        elif a.venue == "company_subs":
            company_subs(rows, out, a.days, stats, a.pages)
    stats["seconds"] = round(time.time() - t0, 1)
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
