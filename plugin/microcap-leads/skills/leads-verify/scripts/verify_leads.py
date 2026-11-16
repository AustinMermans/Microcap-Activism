"""Apply the hard gates to judged candidates and write the delivered leads. Pure code except the live re-fetch of each post.

Gates (all must pass; failures are recorded with reasons for the stage-survival ledger):
  1 cap      market cap <= cap_max, from yfinance (deterministic tool), with source and date; the screener value must agree it is in band
  2 window   post date inside the lookback window, taken from the LIVE copy of the post
  3 quote    the judge's quote appears verbatim in the LIVE copy of the post (live = the venue's own API; for Reddit, the archive, labelled)
  4 company  the post contains evidence of the assigned company (cashtag, ticker, name or a typo-tolerant name match)
  5 activism the company is not marked activist=true in the activism list passed with --activism (Schedule 13D Item 4 or contested proxy,
             built by leads-activism). Default (C1): the plugin's snapshot <plugin>/data/activism.json; a missing list or 'none' stops
             the run (fails closed); this gate cannot be skipped.
             G1: the snapshot ages, so every lead company the snapshot does not exclude is also checked LIVE on SEC EDGAR
             (edgar_live.py, submissions cached per run in --edgar-cache): any contested-proxy filing (PREC14A, DEFC14A, DFAN14A,
             PRRN14A, PREC14C, DEFC14C) in the last 24 months fails; any Schedule 13D/13D/A filed after the snapshot's asof date (every
             13D in the window for a company the snapshot does not list) is read and its Item 4 classified with leads-activism's rules:
             activist or ambiguous fails, passive passes. If EDGAR cannot be read the gate fails closed. verify_stats.gate5_live counts
             checked, failed_contest, failed_new_13d, edgar_errors.
  6 us_hq    (C1) the company is headquartered in the U.S. (requirements.md gate 6): a company in the --non-us list (format of the
             workspace's shared/exclude/non_us.json; default <plugin>/data/non_us.json) fails; one in its us_tickers passes; any other
             company is looked up live in SEC EDGAR (us_companies.live_lookup: business address in a U.S. state, DC or PR; with no
             address, U.S. incorporation and not a foreign private issuer). No record or SEC unreachable = fail (cannot confirm).
             This gate cannot be skipped.

Live copies: StockTwits API; Reddit comments and submissions from the Arctic Shift archive (labelled); iHub, TradingView, Bluesky and Stockhouse
through boards.live_copy (the same text extraction as their collectors, so verbatim quotes survive). I2: Substack (reader/comment API for Notes
and comments, posts/<slug> for posts), change.org (the petition page's inline JSON) and wallstreet-online.de (the 500-post thread page that
holds the post) through snowvenues.live_copy, robots.txt checked for every re-fetch; optional X candidates through official Post lookup
with X_BEARER_TOKEN. All other gates are unchanged.
Rubric v1: owner_evidence (explicit|implied|weak), strength (1-3) and sincerity (1-2) come from the judge; the tier is recomputed here from
requirements.md (A: explicit and strength >= 2; B: implied and strength >= 2, or explicit and strength 1; C: the rest); the judge's tier is kept too.

usage: python verify_leads.py --judged judged.jsonl --universe universe.json --out-dir DIR [--max-leads 100] [--days 90] [--cap-max 3e8]
                             [--activism LIST] [--non-us LIST] [--x-lookup-max-usd 0]
Writes DIR/leads.json, DIR/gate_results.jsonl, DIR/verify_stats.json.
"""
import argparse, json, os, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "leads-universe", "scripts"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "leads-collect", "scripts"))
import boards  # noqa: E402
import snowvenues  # noqa: E402  (I2: Substack, change.org, wallstreet-online.de live copies)
import x_api  # noqa: E402  (opt-in X API original-post re-fetch; fails closed without a token)
from gates import cap_in_range, date_in_window, quote_in_text, ticker_in_universe, normalize  # noqa: E402
from match_company import match_company, other_cashtags  # noqa: E402
from cap_check import check as cap_check  # noqa: E402
import us_companies  # noqa: E402
import edgar_live  # noqa: E402  (G1: live gate-5 check)

DATA = os.path.abspath(os.path.join(HERE, "..", "..", "..", "data"))
DEFAULT_ACTIVISM = os.path.join(DATA, "activism.json")
DEFAULT_NON_US = os.path.join(DATA, "non_us.json")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
UA_SCRIPT = "script:microcap-leads:v0.4 (research; contact: amermans@ucsd.edu)"


def _get(url, ua):
    for _ in range(3):
        if url.startswith("https://arctic-shift.photon-reddit.com/"):
            try:            # I1: the gates' Arctic Shift re-fetches join the run's one paced request stream (collect.as_pace)
                import collect
                collect.as_pace()
            except Exception:
                time.sleep(5)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}), timeout=30) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(60)
            elif e.code in (403, 404):
                return None
            else:
                time.sleep(2)
        except Exception:
            time.sleep(2)
    return None


def live_copy(rec):
    """Re-fetch the post from its source. Returns (text, date_iso, author, route) or None."""
    venue, pid = rec["venue"], rec["id"].split(":", 1)[1]
    if venue == "stocktwits":
        d = _get(f"https://api.stocktwits.com/api/2/messages/show/{pid}.json", UA_SCRIPT)     # V1: honest UA
        if d and d.get("message"):
            m = d["message"]
            return m["body"], m["created_at"], m["user"]["username"], "live: StockTwits API"
    elif venue == "x":
        return x_api.live_copy(rec)
    elif venue == "reddit_archive" and pid.startswith("t3_"):   # a submission (snowball): title + body, the same text the collector stored
        d = _get(f"https://arctic-shift.photon-reddit.com/api/posts/ids?ids={pid[3:]}", UA_SCRIPT)
        rows = (d or {}).get("data") or []
        if rows:
            c = rows[0]
            body = c.get("selftext") or ""
            body = "" if body in ("[removed]", "[deleted]") else body
            return (((c.get("title") or "") + "\n\n" + body).strip(), datetime.fromtimestamp(int(c["created_utc"]), timezone.utc).isoformat(timespec="seconds"),
                    c.get("author"), "archive: Arctic Shift submission (Reddit pages are not reachable from here)")
    elif venue == "reddit_archive":
        d = _get(f"https://arctic-shift.photon-reddit.com/api/comments/ids?ids={pid}", UA_SCRIPT)
        rows = (d or {}).get("data") or []
        if rows:
            c = rows[0]
            return c["body"], datetime.fromtimestamp(c["created_utc"], timezone.utc).isoformat(timespec="seconds"), c.get("author"), "archive: Arctic Shift (Reddit pages are not reachable from here)"
    elif venue in boards.VENUES:
        return boards.live_copy(rec)
    elif venue in snowvenues.VENUES:          # I2: new snowball venues (re-fetch, verbatim text, date)
        return snowvenues.live_copy(rec)
    return None


OWNER_ALIAS = {"explicit": "explicit", "implied": "implied", "strong": "implied", "weak": "weak"}
OWNER_RANK = {"explicit": 2, "implied": 1, "weak": 0}
TIER_RANK = {"A": 2, "B": 1, "C": 0}


def rubric(j):
    """Normalize the judge's graded fields (rubric v1; older ownership/complaint names accepted) and compute the tier by rule."""
    owner = OWNER_ALIAS.get(str(j.get("owner_evidence") or j.get("ownership") or "weak").lower(), "weak")
    try:
        strength = int(j.get("strength"))
    except (TypeError, ValueError):
        strength = 2 if j.get("complaint") == "specific" else 1
    strength = min(3, max(1, strength))
    try:
        sincerity = min(2, max(1, int(j.get("sincerity"))))
    except (TypeError, ValueError):
        sincerity = None
    if owner == "explicit" and strength >= 2:
        tier = "A"
    elif (owner == "implied" and strength >= 2) or (owner == "explicit" and strength == 1):
        tier = "B"
    else:
        tier = "C"
    return owner, strength, sincerity, tier


def load_activism(path):
    path = path or DEFAULT_ACTIVISM          # C1: the plugin's snapshot by default
    # gate 5 is a hard gate: like gate 6 it refuses to run without its list rather than silently passing every lead
    if path == "none" or not os.path.exists(path):
        raise SystemExit(f"gate 5 (no existing activist) needs the activism list; not found: {path}")
    doc = json.load(open(path, encoding="utf-8-sig"))
    rows = doc.get("companies", []) if isinstance(doc, dict) else doc
    return path, {c["ticker"].upper(): c for c in rows if isinstance(c, dict) and c.get("activist")}


def load_non_us(path):
    """Gate 6 list. Returns (source, {ticker: row} for non-U.S. companies, set of tickers known U.S.). Missing list = error (no skipping)."""
    path = path or DEFAULT_NON_US
    if path == "none" or not os.path.exists(path):
        raise SystemExit(f"gate 6 (U.S. headquarters) needs the non-U.S. list; not found: {path}")
    doc = json.load(open(path, encoding="utf-8-sig"))
    nus = {c["ticker"].upper(): c for c in doc.get("companies", []) if isinstance(c, dict) and c.get("ticker")}
    return path, nus, {t.upper() for t in doc.get("us_tickers") or []}


def us_hq(t, non_us, us_known, cache):
    """(ok, reason, evidence) for hard gate 6; memoized per ticker in cache."""
    if t not in cache:
        if t in non_us:
            c = non_us[t]
            cache[t] = (False, f"us_hq: headquartered outside the U.S. ({c.get('hq_desc') or c.get('hq')}; incorporated {c.get('incorporated')}) per SEC EDGAR (list)",
                        {"source": "non-U.S. list", "hq": c.get("hq"), "hq_desc": c.get("hq_desc")})
        elif t in us_known:
            cache[t] = (True, "", {"source": "list (us_tickers)"})
        else:
            ok, info = us_companies.live_lookup(t)
            if ok:
                cache[t] = (True, "", {"source": "live SEC EDGAR", "hq": info.get("hq"), "cik": info.get("cik")})
            elif ok is False:
                cache[t] = (False, f"us_hq: headquartered outside the U.S. ({info.get('hq_desc') or info.get('hq')}) per live SEC EDGAR record",
                            {"source": "live SEC EDGAR", "hq": info.get("hq"), "hq_desc": info.get("hq_desc")})
            else:
                cache[t] = (False, f"us_hq: cannot confirm U.S. headquarters ({info})", {"source": "live SEC EDGAR"})
    return cache[t]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judged", required=True); ap.add_argument("--universe", required=True); ap.add_argument("--out-dir", required=True)
    ap.add_argument("--max-leads", type=int, default=100); ap.add_argument("--days", type=int, default=90); ap.add_argument("--cap-max", type=float, default=3e8)
    ap.add_argument("--activism", default="", help="activism list (leads-activism output); default <plugin>/data/activism.json; cannot be skipped (missing list stops the run)")
    ap.add_argument("--non-us", default="", help="gate 6 list of non-U.S. companies; default <plugin>/data/non_us.json (cannot be skipped)")
    ap.add_argument("--edgar-cache", default="", help="G1: cache for the live gate-5 EDGAR check (default: RUN/edgar_gate5_cache when --out-dir is a loop of a run, else OUT/edgar_gate5_cache)")
    ap.add_argument("--x-lookup-max-usd", type=float, default=0.0, help="explicit additional estimated X Post-lookup cap; default zero fails closed")
    a = ap.parse_args()
    if a.x_lookup_max_usd < 0:
        ap.error("x-lookup-max-usd must be nonnegative")
    act_src, activist = load_activism(a.activism)
    run_dir = os.path.dirname(os.path.abspath(a.out_dir))
    ecache = a.edgar_cache or os.path.join(run_dir if os.path.exists(os.path.join(run_dir, "run.json")) else os.path.abspath(a.out_dir), "edgar_gate5_cache")
    g5 = edgar_live.from_snapshot(act_src, ecache)
    nus_src, non_us, us_known = load_non_us(a.non_us)
    hq_cache = {}
    os.makedirs(a.out_dir, exist_ok=True)
    uni_doc = json.load(open(a.universe, encoding="utf-8"))
    uni = {r["ticker"].upper(): r for r in uni_doc["rows"]}
    now = datetime.now(timezone.utc)
    stats = {"in": 0, "gate_fail": {"universe": 0, "activism": 0, "us_hq": 0, "cap": 0, "live_fetch": 0, "x_lookup_budget": 0, "window": 0, "quote": 0, "company": 0},
             "two_companies_flagged": 0, "routes": {}, "activism_list": act_src, "activist_companies": len(activist),
             "non_us_list": nus_src, "non_us_companies": len(non_us), "us_hq_sources": {},
             "x_api_lookup_attempts": 0, "x_api_lookup_estimated_max_usd": 0.0}
    leads, results = [], []
    cap_cache = {}
    for line in open(a.judged, encoding="utf-8"):
        r = json.loads(line); stats["in"] += 1
        t = r["ticker_hint"].upper(); res = {"id": r["id"], "ticker": t, "failures": []}
        ok, why = ticker_in_universe(t, set(uni))
        row = uni.get(t)
        if not ok:
            res["failures"].append(f"universe: {why}"); stats["gate_fail"]["universe"] += 1
        elif t in activist:
            res["failures"].append("activism: existing activist (13D Item 4 or contested proxy)")
            res["activism"] = {k: activist[t].get(k) for k in ("filer", "form", "filed", "url")}
            stats["gate_fail"]["activism"] += 1
        elif not g5.check(t)[0]:
            _, why5, ev5 = g5.check(t)
            res["failures"].append(why5); res["activism"] = ev5
            stats["gate_fail"]["activism"] += 1
        elif not us_hq(t, non_us, us_known, hq_cache)[0]:
            _, whyh, evh = us_hq(t, non_us, us_known, hq_cache)
            res["failures"].append(whyh); res["us_hq"] = evh
            stats["gate_fail"]["us_hq"] += 1
        else:
            if t not in cap_cache:
                cap_cache[t] = cap_check(t, 0.0, a.cap_max)
            c = cap_cache[t]
            ok1, why1 = cap_in_range(c.get("market_cap_usd"), 0.0, a.cap_max)
            if not ok1 or not c["ok"]:
                res["failures"].append(f"cap: {why1}"); stats["gate_fail"]["cap"] += 1
        if not res["failures"] and r.get("venue") == "x":
            if not os.environ.get("X_BEARER_TOKEN"):
                res["failures"].append("live: X API token missing")
                stats["gate_fail"]["live_fetch"] += 1
            elif not x_api.permitted_lookup(stats["x_api_lookup_attempts"], a.x_lookup_max_usd):
                res["failures"].append("live: X lookup budget not authorized or exhausted")
                stats["gate_fail"]["x_lookup_budget"] += 1
            else:
                stats["x_api_lookup_attempts"] += 1
        live = live_copy(r) if not res["failures"] else None
        if not res["failures"] and live is None:
            res["failures"].append("live: post could not be re-fetched"); stats["gate_fail"]["live_fetch"] += 1
        if live:
            ltext, ldate, lauthor, route = live
            stats["routes"][route] = stats["routes"].get(route, 0) + 1
            okd, whyd = date_in_window(ldate, now, a.days)
            if not okd:
                res["failures"].append(f"window: {whyd}"); stats["gate_fail"]["window"] += 1
            okq, whyq = quote_in_text(r["judge"]["quote"], ltext)
            if not okq:
                res["failures"].append(f"quote: {whyq}"); stats["gate_fail"]["quote"] += 1
            okm, method, evidence = match_company(ltext, t, row["name"])
            if not okm and r.get("sub_checked") and r.get("subreddit") and f"/r/{r['subreddit']}/".lower() in (r.get("url") or "").lower():
                okm, method, evidence = True, "company_subreddit", f"posted in r/{r['subreddit']} (passed the subreddit check for {t})"   # G2
            if not okm:
                res["failures"].append("company: no evidence of the assigned company in the post"); stats["gate_fail"]["company"] += 1
            others = other_cashtags(ltext, t)
            if not res["failures"]:
                jd = r["judge"]
                two = bool(others) or int(jd.get("companies") or 1) >= 2
                if two:
                    stats["two_companies_flagged"] += 1
                owner, strength, sincerity, tier = rubric(jd)
                leads.append({
                    "id": r["id"], "venue": r["venue"], "site": r["venue"], "url": r["url"], "ticker": t, "company": row["name"],
                    "market_cap_usd": cap_cache[t]["market_cap_usd"], "market_cap_source": cap_cache[t]["source"], "market_cap_asof": cap_cache[t]["asof"],
                    "author": lauthor, "post_date": ldate, "text": ltext, "quote": jd["quote"],
                    "owner_evidence": owner, "strength": strength, "sincerity": sincerity, "tier": tier, "judge_tier": jd.get("tier"),
                    "ownership": {"implied": "strong"}.get(owner, owner), "complaint": "specific" if strength >= 2 else "general",
                    "tags": jd.get("tags") or [], "why": jd.get("why"), "verified_via": route, "company_match": method, "other_cashtags": others,
                    "us_hq": hq_cache[t][2],
                    "flags": (["two companies"] if two else []) + (["sold"] if jd.get("sold") == "partial" else []),
                })
            res.update({"verified_via": route, "company_match": method})
        results.append(res)
    # one lead per person (site + author); ranked by tier, owner evidence, strength, unflagged, recency (requirements section 5); capped at max-leads
    best = {}
    for l in leads:
        k = (l["venue"] + ":" + (l["author"] or "")).lower()
        score = (TIER_RANK[l["tier"]], OWNER_RANK[l["owner_evidence"]], l["strength"], not l["flags"], l["post_date"])
        if k not in best or score > best[k][0]:
            best[k] = (score, l)
    final = [l for _, l in sorted(best.values(), key=lambda x: x[0], reverse=True)][: a.max_leads]
    for ok_, _, ev in hq_cache.values():
        k = ev["source"] + (": pass" if ok_ else ": fail")
        stats["us_hq_sources"][k] = stats["us_hq_sources"].get(k, 0) + 1
    stats["gate5_live"] = {k: g5.stats[k] for k in ("checked", "failed_contest", "failed_new_13d", "edgar_errors", "requests", "throttled", "failed_tickers")}
    stats["gate5_live"]["snapshot_asof"] = g5.asof
    stats["x_api_lookup_estimated_max_usd"] = round(stats["x_api_lookup_attempts"] * x_api.LOOKUP_RESERVE_USD, 4)
    stats.update({"gates_passed": len(leads), "distinct_people": len(best), "delivered": len(final), "companies": len({l["ticker"] for l in final}),
                  "tiers": {k: sum(1 for l in final if l["tier"] == k) for k in "ABC"},
                  "sites": {v: sum(1 for l in final if l["venue"] == v) for v in sorted({l["venue"] for l in final})}})
    json.dump(final, open(os.path.join(a.out_dir, "leads.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(a.out_dir, "gate_results.jsonl"), "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")
    json.dump(stats, open(os.path.join(a.out_dir, "verify_stats.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in stats.items() if k not in ("routes", "activism_list", "non_us_list")}))


if __name__ == "__main__":
    main()
