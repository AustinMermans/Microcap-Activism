"""O0 (OSINT base): the two files a run keeps beside itself so later runs start from what earlier runs learned.

1. DELIVERY HISTORY  ./microcap-leads-history.jsonl (state.py init --history PATH)
   One JSON per delivered person: {person: "venue:author" lowercased, venue, author, ticker, post_id, post_date, delivered_in}.
   A person is an author on one site (no identity resolution: the same handle on another site is a different person, and nothing
   ever tries to link a handle to a real name or to accounts elsewhere). state.py init loads it; the run excludes those people
   (prefilter drops their posts, final.py drops any that slip through, check_output.py checks it) unless --include-history-repeats.
   deliver.py appends the newly delivered people.

2. SOURCE REGISTER  ./microcap-leads-sources.json (state.py init --sources PATH)
   {"version": 1, "method": ..., "sources": {key: entry}} with one entry per site ("stocktwits", "ihub", ...) and per sub-site
   ("reddit:r/<sub>" for a market subreddit, "company_subs:r/<sub>" for a company subreddit found by the company pivot).
   Company streams and boards (a StockTwits stream, an iHub board) stay implicit per company (companies.json).
   entry: kind (site|subsite), site, name, access {open, rate_limited, blocked} (shares of requests) and access_rating
   (open | rate_limited | blocked: the largest non-open share above 20 percent), requests, posts, keeps (judge keeps), leads,
   yield (leads per 100 requests), state (candidate | trial | active | cooling | retired), first_seen, origin (seed | explorer | pivot),
   runs, last_seen, dry_runs.
   Allocation (state.py pick, market subreddits): THOMPSON SAMPLING on a Gamma-Poisson model. Reward per request = leads + 0.25 x
   judge keeps (keeps are frequent enough to learn from; leads are what we want). Posterior rate ~ Gamma(a0 + reward, b0 + requests/100)
   with a0 = 1, b0 = 1 (an untried subreddit samples from a wide prior, so it gets pages: the exploration bonus). 80 percent of the
   page budget goes by the samples (proportional, at least 2 pages for each sampled sub), and 20 percent is set aside for EXPLORATION:
   split over the least-tried subreddits (candidate and trial, fewest requests first). Retired subreddits get no pages.
   States: candidate -> trial after its first requests; trial/cooling -> active once it gives a keep or a lead; trial -> cooling after
   >= 20 requests with no keep; active -> cooling after 2 dry runs (requests but no keep); cooling -> retired after >= 40 requests in
   cooling with no keep, or access blocked >= 80 percent of >= 10 requests. A retired company subreddit is skipped by the company pivot.
   H1 cache: "company_subs_discovery" {TICKER: {subs, at}} keeps each company's subreddit search result (30 days) and each company
   subreddit entry keeps its collision check under "check" {ok, hits, read, ticker, at} (accepted: 60 days; rejected: retired), so a
   later run reads known subreddits at once (sub_cache, merge_sub_cache). Writers take the register lock (locked).
   I1: discovery entries carry "v" (DISCOVERY_VERSION 2 = with sibling subreddits such as r/MVIS2_0); older lists are searched again.
"""
import contextlib, json, math, os, random, time
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(os.path.join(HERE, "..", "..", "..", "data"))
SEED_FILE = os.path.join(DATA, "subreddit_seed.json")
HISTORY_DEFAULT = "microcap-leads-history.jsonl"
SOURCES_DEFAULT = "microcap-leads-sources.json"
METHOD = ("thompson sampling (Gamma-Poisson; reward = leads + 0.25 x judge keeps per 100 requests; prior Gamma(1, 1)); "
          "80 percent of pages by sampled rate, 20 percent explicit exploration of the least-tried candidate/trial subreddits")
KEEP_WEIGHT = 0.25
PRIOR_A, PRIOR_B = 1.0, 1.0
EXPLORE_SHARE = 0.2
MIN_PAGES = 2
SITE_KEYS = ("stocktwits", "reddit_archive", "company_subs", "ihub", "stockhouse", "tradingview", "bluesky")
VENUE_OF_PREFIX = {"stocktwits": "stocktwits", "reddit": "reddit_archive", "ihub": "ihub", "stockhouse": "stockhouse",
                   "tradingview": "tradingview", "bluesky": "bluesky",
                   "substack": "substack", "changeorg": "changeorg", "wallstreet_online": "wallstreet_online"}   # I2


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _jload(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def _jsave(p, obj):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    tmp = p + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, p)


# ---------------------------------------------------------------- persons and history
def norm_venue(venue, post_id=None):
    v = (venue or "").strip().lower()
    if v in ("reddit_submission", "company_subs", "reddit"):
        v = "reddit_archive"
    if not v and post_id and ":" in str(post_id):
        v = VENUE_OF_PREFIX.get(str(post_id).split(":", 1)[0].lower(), "")
    return v


def person_key(venue, author, post_id=None):
    """'venue:author' lowercased; the same handle on another site is another person (no cross-platform linking)."""
    return f"{norm_venue(venue, post_id)}:{(author or '').strip()}".lower()


def load_history(path):
    """-> (rows, set of person keys). Rows with a missing venue get it from the post id prefix."""
    rows, keys = [], set()
    if not path or not os.path.exists(path):
        return rows, keys
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if not r.get("author"):
            continue
        k = person_key(r.get("venue"), r.get("author"), r.get("post_id"))
        rows.append(r)
        keys.add(k)
    return rows, keys


def import_run_histories(runs, destination):
    """Carry forward histories stored beside individual engines by older ZIPs."""
    with locked(destination):
        _, known = load_history(destination)
        additions = []
        for old in sorted(runs.glob("*/" + HISTORY_DEFAULT)):
            rows, _ = load_history(old)
            for row in rows:
                key = person_key(row.get("venue"), row["author"], row.get("post_id"))
                if key in known:
                    continue
                known.add(key)
                origin = row.get("delivered_in")
                if origin and not os.path.isabs(origin):
                    row["delivered_in"] = os.path.relpath(old.parent / origin, Path(destination).parent)
                additions.append(row)
        if additions:
            with open(destination, "a", encoding="utf-8") as stream:
                for row in additions:
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def append_history(path, leads, delivered_in, *, exclude_repeats=False):
    """Append the leads' people not yet in the file. Returns the number appended."""
    with locked(path):
        if exclude_repeats:
            rows, _ = load_history(path)
            other_runs = {person_key(r.get("venue"), r["author"], r.get("post_id"))
                          for r in rows if r.get("delivered_in") != delivered_in}
            if any(person_key(l.get("venue"), l.get("author"), l.get("id")) in other_runs for l in leads):
                raise ValueError("Another run already delivered a selected person. Refresh the run exclusions and repeat selection.")
        return _append_new_history(path, leads, delivered_in)


def _append_new_history(path, leads, delivered_in):
    _, have = load_history(path)
    n = 0
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for l in leads:
            k = person_key(l.get("venue"), l.get("author"), l.get("id"))
            if not l.get("author") or k in have:
                continue
            have.add(k)
            f.write(json.dumps({"person": k, "venue": norm_venue(l.get("venue"), l.get("id")), "author": l.get("author"), "ticker": l.get("ticker"),
                                "post_id": l.get("id"), "post_date": l.get("post_date"), "delivered_in": delivered_in}, ensure_ascii=False) + "\n")
            n += 1
    return n


# ---------------------------------------------------------------- source register
def sub_key(kind, sub):
    return f"{'reddit' if kind == 'reddit_archive' else kind}:r/{sub}"


def new_entry(kind, site, name, origin, state="candidate"):
    return {"kind": kind, "site": site, "name": name, "access": {"open": 1.0, "rate_limited": 0.0, "blocked": 0.0}, "access_rating": "open",
            "requests": 0, "rate_limited": 0, "blocked": 0, "posts": 0, "keeps": 0, "leads": 0, "yield": 0.0, "state": state,
            "first_seen": now_iso(), "last_seen": None, "origin": origin, "runs": 0, "dry_runs": 0, "cooling_requests": 0, "history": []}


def seed_subs():
    d = _jload(SEED_FILE, {}) or {}
    return d.get("market_subs") or [], d.get("candidate_subs") or []


def load_register(path, probe=None):
    """Load the register, seeding it when missing: every site, the market subreddits the earlier versions used (state trial: they ran
    before) and the shipped candidate list (state candidate), plus any subreddit in a probe file ({subs:[{sub,...}]} or [{sub}])."""
    reg = _jload(path, None) if path else None
    created = False
    if not isinstance(reg, dict) or "sources" not in reg:
        reg, created = {"version": 1, "created": now_iso(), "method": METHOD, "sources": {}, "applied": []}, True
    src = reg["sources"]
    for s in SITE_KEYS:
        src.setdefault(s, new_entry("site", s, s, "seed"))
    market, cands = seed_subs()
    for sub in market:
        src.setdefault(sub_key("reddit_archive", sub), new_entry("subsite", "reddit_archive", sub, "seed", "trial"))
    for sub in cands:
        src.setdefault(sub_key("reddit_archive", sub), new_entry("subsite", "reddit_archive", sub, "seed"))
    if probe and os.path.exists(probe):
        p = _jload(probe, {}) or {}
        rows = p.get("subs") if isinstance(p, dict) else p
        for r in rows or []:
            sub = r.get("sub") if isinstance(r, dict) else r
            if sub:
                src.setdefault(sub_key("reddit_archive", sub), new_entry("subsite", "reddit_archive", sub, "seed"))
    reg["method"] = METHOD
    reg.setdefault("applied", [])
    return reg, created


def save_register(path, reg):
    reg["updated"] = now_iso()
    _jsave(path, reg)


def add_source(reg, kind, sub, origin):
    k = sub_key(kind, sub)
    if k not in reg["sources"]:
        reg["sources"][k] = new_entry("subsite", kind, sub, origin)
        return k, True
    return k, False


def market_subs(reg):
    return [e for k, e in reg["sources"].items() if e["kind"] == "subsite" and e["site"] == "reddit_archive"]


def allocate(reg, total_pages, seed, max_pages_per_sub=60):
    """Thompson sampling page allocation over the market subreddits that are not retired. Returns (pages_by_sub, explore_subs, samples)."""
    rng = random.Random(seed)
    subs = [e for e in market_subs(reg) if e["state"] != "retired"]
    if not subs or total_pages <= 0:
        return {}, [], {}
    explore_budget = int(round(total_pages * EXPLORE_SHARE))
    exploit_budget = total_pages - explore_budget
    samples = {}
    for e in subs:
        reward = e["leads"] + KEEP_WEIGHT * e["keeps"]
        samples[e["name"]] = rng.gammavariate(PRIOR_A + reward, 1.0) / (PRIOR_B + e["requests"] / 100.0)
    pages = {}
    # exploitation: proportional to the sampled rate over the top subs that can take >= MIN_PAGES each
    ranked = sorted(subs, key=lambda e: -samples[e["name"]])
    top = ranked[:max(1, exploit_budget // MIN_PAGES)]
    tot = sum(samples[e["name"]] for e in top) or 1.0
    for e in top:
        pages[e["name"]] = max(MIN_PAGES, int(round(exploit_budget * samples[e["name"]] / tot)))
    # exploration: least-tried candidate/trial subs, fewest requests first (ties broken at random)
    fresh = sorted([e for e in subs if e["state"] in ("candidate", "trial")], key=lambda e: (e["requests"], rng.random()))
    explore = []
    if fresh and explore_budget > 0:
        k = max(1, min(len(fresh), explore_budget // MIN_PAGES))
        per = max(MIN_PAGES, explore_budget // k)
        for e in fresh[:k]:
            pages[e["name"]] = pages.get(e["name"], 0) + per
            explore.append(e["name"])
    pages = {s: min(max_pages_per_sub, p) for s, p in pages.items() if p > 0}
    # Minimums and rounding can oversubscribe small exploratory budgets.
    while sum(pages.values()) > total_pages:
        shrinkable = [s for s, p in pages.items() if p > MIN_PAGES]
        if shrinkable:
            s = max(shrinkable, key=lambda name: (pages[name], -samples[name]))
            pages[s] -= 1
        else:
            removable = [s for s in pages if s not in explore] or list(pages)
            s = min(removable, key=lambda name: samples[name])
            del pages[s]
            if s in explore:
                explore.remove(s)
    return dict(sorted(pages.items(), key=lambda kv: -kv[1])), explore, {k: round(v, 4) for k, v in samples.items()}


def _rate(e):
    req = e["requests"]
    if req:
        e["access"] = {"open": round(1 - (e["rate_limited"] + e["blocked"]) / req, 3), "rate_limited": round(e["rate_limited"] / req, 3),
                       "blocked": round(e["blocked"] / req, 3)}
        worst = max(("rate_limited", "blocked"), key=lambda x: e["access"][x])
        e["access_rating"] = worst if e["access"][worst] > 0.2 else "open"
    e["yield"] = round(100.0 * e["leads"] / req, 3) if req else 0.0


def apply_outcome(e, requests, rate_limited, blocked, posts, keeps, leads, run_id, loop):
    """One loop's outcome for one source; moves its state (see module doc)."""
    if not (requests or posts or keeps or leads):
        return
    old = e["state"]
    e["requests"] += requests; e["rate_limited"] += rate_limited; e["blocked"] += blocked
    e["posts"] += posts; e["keeps"] += keeps; e["leads"] += leads
    e["last_seen"] = now_iso()
    if run_id not in (e.get("run_ids") or []):
        e.setdefault("run_ids", []).append(run_id)
        e["run_ids"] = e["run_ids"][-20:]
        e["runs"] += 1
    _rate(e)
    dry = not keeps and not leads
    if e["kind"] == "subsite":
        if old == "cooling":
            e["cooling_requests"] += requests
        if not dry:
            e["state"] = "active"; e["dry_runs"] = 0; e["cooling_requests"] = 0
        elif e["requests"] >= 10 and e["access"]["blocked"] >= 0.8:
            e["state"] = "retired"; e["retired_why"] = f"blocked {e['access']['blocked']:.0%} of {e['requests']} requests"
        elif old == "candidate":
            e["state"] = "trial"
        elif old == "trial" and e["requests"] >= 20 and not e["keeps"]:
            e["state"] = "cooling"
        elif old == "active":
            e["dry_runs"] += 1
            if e["dry_runs"] >= 2:
                e["state"] = "cooling"
        elif old == "cooling" and e["cooling_requests"] >= 40:
            e["state"] = "retired"; e["retired_why"] = f"no judge keep in {e['cooling_requests']} requests while cooling"
    e["history"] = (e.get("history") or [])[-30:] + [{"run": run_id, "loop": loop, "requests": requests, "posts": posts, "keeps": keeps,
                                                      "leads": leads, "blocked": blocked, "rate_limited": rate_limited, "state": f"{old}->{e['state']}"}]


def site_state_for_run(e):
    """A site's starting state in a new run from the register (sites keep the per-run state machine of V3)."""
    return {"active": "active", "cooling": "cooling", "retired": "cooling"}.get(e.get("state"), "candidate")


# ---------------------------------------------------------------- H1: register lock and company-subreddit cache
@contextlib.contextmanager
def locked(path, timeout=30, stale=60):
    """H1: the register is written by state.py update and, at the same time, by the background subreddit snowball; a lock file beside
    it serialises load-modify-save. A lock older than `stale` seconds is taken over; a caller that times out must retry."""
    lock = os.path.abspath(path) + ".lock"
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    fd, t_end = None, time.time() + timeout
    while fd is None and time.time() < t_end:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > stale:
                    os.remove(lock)
                    continue
            except OSError:
                pass
            time.sleep(0.1)
        except OSError:
            break
    if fd is None:
        raise TimeoutError(f"Could not acquire the workspace lock: {lock}")
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
            try:
                os.remove(lock)
            except OSError:
                pass


DISCOVERY_TTL_DAYS = 30     # H1: a company's subreddit list found by Arctic Shift's subreddit search is reused for 30 days
DISCOVERY_VERSION = 2       # I1: lists found before sibling-subreddit discovery (no "v") are not reused
CHECK_TTL_DAYS = 60         # H1: an accepted collision check is reused for 60 days (a rejected subreddit stays retired)
COLLISION_CHECK_VERSION = 3  # Match collect.py: exact-name subreddits also need finance evidence.


def _age_days(iso):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() / 86400.0
    except Exception:
        return 1e9


def sub_cache(reg):
    """H1: (found {TICKER: [subs]}, checked {sub_lower: {ok, hits, read, ticker, sub}}) from the register, so a run skips the subreddit
    search and the collision check for companies and subreddits an earlier run already resolved. Retired company subreddits come back
    as ok False (they are never read)."""
    found = {t: list(d.get("subs") or []) for t, d in (reg.get("company_subs_discovery") or {}).items()
             if _age_days(d.get("at") or "") <= DISCOVERY_TTL_DAYS and int(d.get("v") or 1) >= DISCOVERY_VERSION}
    checked = {}
    for k, e in reg["sources"].items():
        if e.get("kind") != "subsite" or e.get("site") != "company_subs":
            continue
        ck = e.get("check") or {}
        if e.get("state") == "retired":
            checked[e["name"].lower()] = {"ok": False, "hits": ck.get("hits", 0), "read": ck.get("read", 0), "ticker": ck.get("ticker"), "sub": e["name"], "cached": True, "v": ck.get("v", 1)}
        elif ck.get("ok") and _age_days(ck.get("at") or "") <= CHECK_TTL_DAYS and int(ck.get("v") or 1) >= COLLISION_CHECK_VERSION:
            checked[e["name"].lower()] = {"ok": True, "hits": ck.get("hits", 0), "read": ck.get("read", 0), "ticker": ck.get("ticker"), "sub": e["name"], "cached": True, "v": ck.get("v")}
    return found, checked


def merge_sub_cache(path, found=None, checked=None):
    """H1: write newly discovered subreddit lists and new collision-check results into the register (under the lock). A rejected
    subreddit is retired with its reason. Entries already cached (ck['cached']) are left alone. Returns (discoveries, checks) written."""
    nd = nc = 0
    with locked(path):
        reg, _ = load_register(path)
        disc = reg.setdefault("company_subs_discovery", {})
        for t, subs in (found or {}).items():
            cur = disc.get(t) or {}
            if cur.get("subs") == list(subs) and _age_days(cur.get("at") or "") <= DISCOVERY_TTL_DAYS and int(cur.get("v") or 1) >= DISCOVERY_VERSION:
                continue
            disc[t] = {"subs": list(subs), "at": now_iso(), "v": DISCOVERY_VERSION}
            nd += 1
        for sl, ck in (checked or {}).items():
            if ck.get("cached") or ck.get("ok") is None:
                continue
            k, _ = add_source(reg, "company_subs", ck.get("sub") or sl, "pivot")
            e = reg["sources"][k]
            old = e.get("check") or {}
            if old.get("ok") == ck["ok"] and _age_days(old.get("at") or "") <= CHECK_TTL_DAYS and int(old.get("v") or 1) >= COLLISION_CHECK_VERSION:
                continue
            e["check"] = {"ok": bool(ck["ok"]), "hits": ck.get("hits", 0), "read": ck.get("read", 0), "ticker": ck.get("ticker"), "at": now_iso(), "v": COLLISION_CHECK_VERSION}
            if not ck["ok"] and e["state"] != "retired":
                e["state"] = "retired"
                e["retired_why"] = f"name collision: {ck.get('hits', 0)} of {ck.get('read', 0)} newest posts/comments mention {ck.get('ticker')} or its full name (< 2)"
            nc += 1
        if nd or nc:
            save_register(path, reg)
    return nd, nc


def summary(reg, kinds=("site", "subsite")):
    out = {}
    for k, e in reg["sources"].items():
        if e["kind"] in kinds and (e["requests"] or e["posts"] or e["state"] != "candidate"):
            out[k] = {x: e[x] for x in ("state", "origin", "requests", "posts", "keeps", "leads", "yield", "access_rating")}
    return out
