"""U.S. headquarters (hard gate 6), from SEC EDGAR company records (deterministic). Copied into the plugin from the workspace tool
(tools/us_companies.py) in C1, with a live lookup that verify_leads.py uses for companies the list does not cover.

Rule (requirements.md gate 6): U.S.-based = business address (headquarters) in a U.S. state, DC or PR, per the company's SEC EDGAR
record; when the record has no business address, incorporated in a U.S. state and not a foreign private issuer (files 20-F / 40-F).

Refresh the shipped list (<plugin>/data/non_us.json), monthly or with the activism list:
  1. python skills/leads-universe/scripts/universe.py --out <work>/universe_full.json
  2. python skills/leads-activism/scripts/activism.py scan --universe <work>/universe_full.json --work <work>     (caches EDGAR submissions)
  3. python skills/leads-verify/scripts/us_companies.py --universe <work>/universe_full.json --cache <work>/cache --fetch-missing
         [--out <plugin>/data/non_us.json]
  Step 3 alone works too (--fetch-missing reads every company's EDGAR record live at <= 7 requests/second with a contact User-Agent).
Output: {rule, asof, us, non_us, no_sec_record, us_tickers, companies:[{ticker, name, hq, hq_desc, incorporated, foreign_private_issuer}]}
(the workspace format plus asof and us_tickers, so verify_leads.py can pass covered U.S. companies without a request).
"""
import argparse, json, os, re, sys, threading, time, urllib.error, urllib.request
from datetime import date

US = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR".split())
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "leads-activism", "scripts"))
from request_identity import sec_user_agent  # noqa: E402

DEFAULT_OUT = os.path.abspath(os.path.join(HERE, "..", "..", "..", "data", "non_us.json"))
RULE = "U.S.-based = business address (headquarters) in a U.S. state, DC or PR, per SEC EDGAR"
_lock, _last, _tickers = threading.Lock(), [0.0], {}


def classify(sub):
    """(is_us, info) from a data.sec.gov submissions record."""
    biz = ((sub.get("addresses") or {}).get("business") or {})
    hq = (biz.get("stateOrCountry") or "").upper()
    inc = (sub.get("stateOfIncorporation") or "").upper()
    forms = set((sub.get("filings") or {}).get("recent", {}).get("form", [])[:200])
    fpi = bool(forms & {"20-F", "40-F", "20-F/A"})
    is_us = hq in US or (not hq and inc in US and not fpi)
    return is_us, {"hq": hq or "?", "hq_desc": biz.get("stateOrCountryDescription"), "incorporated": inc or "?", "foreign_private_issuer": fpi}


def _cache_name(url):
    return re.sub(r"[^A-Za-z0-9._-]", "_", url.split("://", 1)[1])[-180:]     # same key as activism.py's cache


def sec_get(url, cache=None, rps=7.0):
    """GET JSON from SEC with a contact UA, <= rps requests/second; a throttle (403/429) is waited out (<= 20 s, 3 tries), never bypassed."""
    if cache:
        cf = os.path.join(cache, _cache_name(url))
        if os.path.exists(cf):
            raw = open(cf, encoding="utf-8").read()
            return json.loads(raw) if raw else None
    user_agent = sec_user_agent()
    for attempt in range(3):
        with _lock:
            wait = 1.0 / min(rps, 8.0) - (time.time() - _last[0])
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": user_agent}), timeout=30) as r:
                raw = r.read().decode("utf-8", "replace")
            if cache:
                os.makedirs(cache, exist_ok=True)
                open(os.path.join(cache, _cache_name(url)), "w", encoding="utf-8").write(raw)
            return json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(min(20, 5 * (attempt + 1)) if e.code in (403, 429) else 2)
        except Exception:
            time.sleep(2)
    raise RuntimeError(f"SEC unreachable: {url}")


def cik_of(ticker, cache=None):
    if not _tickers:
        d = sec_get("https://www.sec.gov/files/company_tickers.json", cache) or {}
        for v in d.values():
            _tickers.setdefault(str(v.get("ticker", "")).upper(), int(v["cik_str"]))
    return _tickers.get(ticker.upper())


def live_lookup(ticker, cache=None):
    """(True|False, info) from the live EDGAR record; (None, reason) when there is no record or SEC cannot be reached."""
    try:
        cik = cik_of(ticker, cache)
        if not cik:
            return None, "no SEC record for the ticker"
        sub = sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", cache)
        if not sub:
            return None, "no SEC submissions record"
        ok, info = classify(sub)
        return ok, {**info, "cik": cik}
    except Exception as e:
        return None, f"lookup failed: {type(e).__name__}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", required=True, help="any {rows:[{ticker,name}]} file, normally the full screener universe")
    ap.add_argument("--cache", default="", help="EDGAR cache dir (activism.py scan's <work>/cache); records missing there need --fetch-missing")
    ap.add_argument("--fetch-missing", action="store_true", help="read companies missing from the cache live from SEC (<= 7 req/s)")
    ap.add_argument("--out", default=DEFAULT_OUT)
    a = ap.parse_args()
    by_t = {}
    if a.cache and os.path.isdir(a.cache):
        for f in os.listdir(a.cache):
            if f.startswith("data.sec.gov_submissions_CIK") and f.endswith(".json"):
                try:
                    d = json.load(open(os.path.join(a.cache, f), encoding="utf-8"))
                except Exception:
                    continue
                for t in d.get("tickers") or []:
                    by_t.setdefault(t.upper(), d)
    uni = json.load(open(a.universe, encoding="utf-8"))["rows"]
    out, unknown, us_t, fetched = [], [], [], 0
    for r in uni:
        t = r["ticker"].upper()
        d = by_t.get(t)
        if d is not None:
            ok, info = classify(d)
        elif a.fetch_missing:
            fetched += 1
            ok, info = live_lookup(t, a.cache or None)
            if ok is None:
                unknown.append(r["ticker"]); continue
        else:
            unknown.append(r["ticker"]); continue
        if ok:
            us_t.append(r["ticker"]); continue
        out.append({"ticker": r["ticker"], "name": r["name"], **{k: info[k] for k in ("hq", "hq_desc", "incorporated", "foreign_private_issuer")}})
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump({"rule": RULE, "asof": date.today().isoformat(), "us": len(us_t), "non_us": len(out), "no_sec_record": unknown, "us_tickers": sorted(us_t),
               "companies": sorted(out, key=lambda x: x["ticker"])}, open(a.out, "w", encoding="utf-8"), indent=1)
    print(json.dumps({"universe": len(uni), "us": len(us_t), "non_us": len(out), "no_sec_record": len(unknown), "fetched_live": fetched, "out": a.out}))


if __name__ == "__main__":
    main()
