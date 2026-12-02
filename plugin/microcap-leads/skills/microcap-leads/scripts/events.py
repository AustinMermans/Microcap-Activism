"""O2 EVENT PIVOT: SEC EDGAR filings of the last 30 days that tend to anger holders, for the run's U.S. universe companies.

  python events.py scan --run RUN [--days 30] [--max-requests 120] [--max-seconds 180] [--rps 6]
  python events.py show --run RUN [--top 10]

The EVENTS step of the state graph, between init and the first pick. Pure code, no model tokens. Reads only public SEC pages with an
honest User-Agent that carries a contact address, at most --rps requests per second (hard cap 8, below SEC's fair-access limit of 10);
HTTP 403/429 is waited out briefly (<= 20 s, 3 tries) and then given up and counted, never worked around. Filings are cached for this
run only (RUN/events_cache/; nothing is kept between runs).

Sources (about 22 + 7..30 requests for 30 days):
  1. ticker -> CIK map: https://www.sec.gov/files/company_tickers.json (1 request)
  2. EDGAR DAILY FORM INDEX, one file per business day (daily-index/<year>/QTR<q>/form.<yyyymmdd>.idx): every filing's form, CIK, date and
     path. Gives the form-level events: 424B1/B2/B4/B5/B7 prospectuses and S-1/S-3 registrations (dilutive offering), 424B3 (resale
     registration), PRE 14A / PRE 14C (a preliminary proxy is required only for non-routine proposals), NT 10-K / NT 10-Q (late filing).
  3. EDGAR FULL-TEXT SEARCH (efts.sec.gov/LATEST/search-index, the JSON behind sec.gov's full-text search), one phrase query per text
     event over the same window, up to --max-pages pages of 100 hits each; 8-K hits are kept only when the filing's item list carries the
     item the event needs (or the list is empty):
       going_concern        "substantial doubt" + "going concern"                10-Q, 10-K
       restatement          "Non-Reliance on Previously Issued Financial ..."    8-K item 4.02
       deficiency_notice    "Notice of Delisting or Failure to Satisfy"         8-K item 3.01 (Nasdaq/NYSE continued-listing notices)
       reverse_split        "reverse stock split"                                8-K item 3.03/5.03, DEF 14A, PRE 14A, DEF 14C, PRE 14C
       share_authorization  "increase the number of authorized shares"          DEF 14A, PRE 14A
       pay_plan             "increase the number of shares" + "incentive plan"  DEF 14A, PRE 14A (more shares for insiders' equity plan)
       atm_offering         "at-the-market"                                      424B5, 424B3, S-3
Each event: {type, label, form, date, url, adsh, weight, source}. Search-priority weights under the current qualification rule:
restatement 5, going_concern 4, deficiency_notice 4, late_filing 3, pay_plan 3, atm_offering 1, dilutive_offering 1,
share_authorization 1, reverse_split 0.5, resale_registration 0.5, preliminary_proxy 0.5. Split or financing alone is not a
qualifying complaint, so it remains visible as event context without dominating search order. Company score sums distinct event types,
x 1.0 when the newest such filing is <= 10 days old, else x 0.75. The company's TOP event (highest weight, then newest) is attached as context to each lead by final.py.

Writes RUN/events.json: {asof, window, method, requests, throttled, errors, seconds, stopped, sources{daily_index_days, daily_index_missing,
text_queries{type: {total, hits, pages, in_universe}}}, companies_scanned, companies_with_events, by_type{type: companies}, order[tickers by
score], events{TICKER: {score, top, events[<= 8]}}} and records the requests in the source register as the pivot source
"pivot:sec_events" (state.py update adds the judge keeps and leads at event companies there each loop). Prints one line.
state.py pick reads RUN/events.json: companies with events are searched first (strongest score first) on every per-company site.
"""
import argparse, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

sys.path.insert(0, os.path.join(HERE, "..", "..", "leads-activism", "scripts"))
from request_identity import PROJECT_USER_AGENT, sec_user_agent  # noqa: E402

RPS_CAP = 8.0
REGISTER_KEY = "pivot:sec_events"

WEIGHT = {"restatement": 5, "going_concern": 4, "deficiency_notice": 4, "reverse_split": 0.5, "atm_offering": 1, "dilutive_offering": 1,
          "late_filing": 3, "share_authorization": 1, "pay_plan": 3, "resale_registration": 0.5, "preliminary_proxy": 0.5}
LABEL = {"restatement": "Restatement: earlier financial statements can no longer be relied on",
         "going_concern": "Going-concern doubt in the latest financial report",
         "deficiency_notice": "Exchange deficiency / delisting notice",
         "reverse_split": "Reverse stock split (proposed or effected)",
         "atm_offering": "At-the-market share offering (ongoing dilution)",
         "dilutive_offering": "Share offering / registration (dilution)",
         "late_filing": "Late periodic report (notification of late filing)",
         "share_authorization": "Proxy proposal to increase authorized shares",
         "pay_plan": "Proxy proposal to add shares to the equity incentive plan",
         "resale_registration": "Resale registration of shares (selling holders, often from a financing)",
         "preliminary_proxy": "Preliminary proxy (non-routine proposals)"}
INDEX_FORMS = {"424B1": "dilutive_offering", "424B2": "dilutive_offering", "424B4": "dilutive_offering", "424B5": "dilutive_offering",
               "424B7": "dilutive_offering", "S-1": "dilutive_offering", "S-1/A": "dilutive_offering", "S-3": "dilutive_offering",
               "S-3/A": "dilutive_offering", "424B3": "resale_registration", "PRE 14A": "preliminary_proxy", "PRE 14C": "preliminary_proxy",
               "NT 10-K": "late_filing", "NT 10-Q": "late_filing"}
# (type, phrase query, forms, 8-K items that qualify the hit; None = any)
TEXT_QUERIES = [
    # efts: amended forms (".../A") in the forms list break the filter (V: "8-K,8-K/A" returned 1 hit where "8-K" returned 104), so none
    ("going_concern", '"substantial doubt" "going concern"', "10-Q,10-K", None),
    ("restatement", '"Non-Reliance on Previously Issued Financial Statements"', "8-K", {"4.02"}),
    ("deficiency_notice", '"Notice of Delisting or Failure to Satisfy"', "8-K", {"3.01"}),
    ("reverse_split", '"reverse stock split"', "8-K,DEF 14A,PRE 14A,DEF 14C,PRE 14C", {"3.03", "5.03"}),
    ("share_authorization", '"increase the number of authorized shares"', "DEF 14A,PRE 14A", None),
    ("pay_plan", '"increase the number of shares" "incentive plan"', "DEF 14A,PRE 14A", None),
    ("atm_offering", '"at-the-market"', "424B5,424B3,S-3", None),
]
IDX_LINE = re.compile(r"^(\S+(?: \S+)*?)\s{2,}(.*?)\s+(\d{1,10})\s+(\d{8})\s+(edgar/\S+)\s*$")


class Sec:
    """Polite SEC client: contact UA, <= rps, per-run cache, request/time budget, throttles counted and never bypassed."""

    def __init__(self, cache, rps, max_requests, deadline):
        self.cache, self.gap = cache, 1.0 / min(max(rps, 0.5), RPS_CAP)
        self.max_requests, self.deadline = max_requests, deadline
        self.last, self.requests, self.throttled, self.errors, self.cached, self.stopped = 0.0, 0, 0, 0, 0, None
        os.makedirs(cache, exist_ok=True)

    def _cf(self, url):
        return os.path.join(self.cache, re.sub(r"[^A-Za-z0-9._-]", "_", url.split("://", 1)[1])[-180:])

    def get(self, url):
        """Text of the URL; '' for 404; None when the budget ran out or SEC refused (counted)."""
        cf = self._cf(url)
        if os.path.exists(cf):
            self.cached += 1
            return open(cf, encoding="utf-8").read()
        for attempt in range(3):
            if self.requests >= self.max_requests:
                self.stopped = self.stopped or "request budget"
                return None
            if time.time() >= self.deadline:
                self.stopped = self.stopped or "time budget"
                return None
            user_agent = sec_user_agent()
            wait = self.gap - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            self.requests += 1
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept-Encoding": "identity"}), timeout=40) as r:
                    raw = r.read().decode("utf-8", "replace")
                open(cf, "w", encoding="utf-8").write(raw)
                return raw
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    open(cf, "w", encoding="utf-8").write("")
                    return ""
                body = ""
                try:
                    body = e.read().decode("utf-8", "replace")[:4000]
                except Exception:
                    pass
                if e.code == 403 and "/Archives/" in url and "Threshold" not in body:
                    # sec.gov answers a missing Archives file (a daily index not yet published, a holiday) with 403, not 404
                    open(cf, "w", encoding="utf-8").write("")
                    return ""
                if e.code in (403, 429):
                    self.throttled += 1
                    ra = e.headers.get("Retry-After") if e.headers else None
                    time.sleep(min(20.0, float(ra)) if ra and ra.isdigit() else min(20.0, 5.0 * (attempt + 1)))
                else:
                    self.errors += 1; time.sleep(2)
            except Exception:
                self.errors += 1; time.sleep(2)
        return None


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def jsave(p, obj):
    tmp = p + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def business_days(end, days):
    d, out = end, []
    start = end - timedelta(days=days)
    while d > start:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out


def adsh_of(path):
    m = re.search(r"(\d{10}-\d{2}-\d{6})", path)
    return m.group(1) if m else ""


def index_url(cik, adsh):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{adsh}-index.htm"


def scan(a):
    R = os.path.abspath(a.run)
    t0 = time.time()
    uni = jload(os.path.join(R, "universe.json"), {}) or {}
    tickers = {r["ticker"].upper() for r in uni.get("rows") or []}
    if not tickers:
        raise SystemExit("no RUN/universe.json rows: run state.py init first")
    sec = Sec(os.path.join(R, "events_cache"), a.rps, a.max_requests, t0 + a.max_seconds)
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=a.days)
    out = {"asof": today.isoformat(), "window": {"start": start.isoformat(), "end": today.isoformat(), "days": a.days},
           "method": "EDGAR daily form index (form-level events) + EDGAR full-text search (text events), last --days days; see events.py",
           "user_agent": PROJECT_USER_AGENT, "sources": {"daily_index_days": 0, "daily_index_missing": 0, "text_queries": {}}}
    # 1. ticker <-> CIK
    raw = sec.get("https://www.sec.gov/files/company_tickers.json")
    t_of_cik = {}
    try:
        for v in (json.loads(raw) if raw else {}).values():
            t = str(v.get("ticker", "")).upper()
            if t in tickers:
                t_of_cik.setdefault(int(v["cik_str"]), set()).add(t)
    except Exception:
        pass
    ev = {}                                   # ticker -> {(type, adsh): event}

    def add(cik, typ, form, d, url, adsh, source):
        for t in t_of_cik.get(int(cik), ()):
            ev.setdefault(t, {})[(typ, adsh or url)] = {"type": typ, "label": LABEL[typ], "form": form, "date": d, "url": url, "adsh": adsh,
                                                        "weight": WEIGHT[typ], "source": source}
    if not t_of_cik:
        out["sources"]["error"] = "ticker->CIK map unavailable"
    else:
        # 2. daily form index
        for d in business_days(today, a.days):
            q = (d.month - 1) // 3 + 1
            txt = sec.get(f"https://www.sec.gov/Archives/edgar/daily-index/{d.year}/QTR{q}/form.{d.strftime('%Y%m%d')}.idx")
            if txt is None:
                break
            if not txt:
                out["sources"]["daily_index_missing"] += 1     # holiday or not published yet
                continue
            out["sources"]["daily_index_days"] += 1
            for line in txt.splitlines():
                m = IDX_LINE.match(line)
                if not m:
                    continue
                form, _, cik, ds, path = m.groups()
                typ = INDEX_FORMS.get(form)
                if typ and int(cik) in t_of_cik:
                    adsh = adsh_of(path)
                    add(cik, typ, form, f"{ds[:4]}-{ds[4:6]}-{ds[6:]}", index_url(cik, adsh), adsh, "daily_index")
        # 3. full-text search
        for typ, qtext, forms, items in TEXT_QUERIES:
            st = {"total": None, "hits": 0, "pages": 0, "in_universe": 0}
            frm = 0
            while st["pages"] < a.max_pages:
                url = ("https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode(
                    {"q": qtext, "dateRange": "custom", "startdt": start.isoformat(), "enddt": today.isoformat(), "forms": forms, "from": frm},
                    safe=",", quote_via=urllib.parse.quote))     # the forms list needs literal commas (%2C is not split)
                raw = sec.get(url)
                if not raw:
                    break
                try:
                    h = json.loads(raw)["hits"]
                except Exception:
                    sec.errors += 1
                    break
                st["pages"] += 1
                st["total"] = (h.get("total") or {}).get("value")
                rows = h.get("hits") or []
                for x in rows:
                    s = x.get("_source") or {}
                    form = s.get("form") or s.get("file_type") or ""
                    its = set(s.get("items") or [])
                    if form.startswith("8-K") and items and its and not (its & items):
                        continue
                    adsh = s.get("adsh") or adsh_of(x.get("_id", ""))
                    doc = (x.get("_id") or "").split(":", 1)[1] if ":" in (x.get("_id") or "") else ""
                    for c in s.get("ciks") or []:
                        cik = int(c)
                        if cik not in t_of_cik:
                            continue
                        st["in_universe"] += 1
                        url_d = f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{doc}" if doc else index_url(cik, adsh)
                        add(cik, typ, form, s.get("file_date") or "", url_d, adsh, "full_text_search")
                st["hits"] += len(rows)
                frm += len(rows)
                if not rows or len(rows) < 100 or (st["total"] is not None and frm >= st["total"]):
                    break
            out["sources"]["text_queries"][typ] = st
            if sec.stopped:
                break
    # score companies
    comp = {}
    for t, d in ev.items():
        evs = sorted(d.values(), key=lambda e: (e["weight"], e["date"]), reverse=True)
        by_t = {}
        for e in evs:
            by_t.setdefault(e["type"], e)                     # the strongest, newest filing of each type
        score = 0.0
        for typ, e in by_t.items():
            try:
                age = (today - date.fromisoformat(e["date"][:10])).days if e["date"] else 99
            except ValueError:
                age = 99                                       # malformed filing date: score as old, never crash the step
            score += WEIGHT[typ] * (1.0 if age <= 10 else 0.75)
        top = evs[0]
        comp[t] = {"score": round(score, 2), "types": sorted(by_t, key=lambda x: -WEIGHT[x]),
                   "top": {k: top[k] for k in ("type", "label", "form", "date", "url")}, "events": [{k: e[k] for k in ("type", "form", "date", "url")} for e in evs[:8]]}
    order = sorted(comp, key=lambda t: (-comp[t]["score"], t))
    by_type = Counter(x for c in comp.values() for x in c["types"])
    prev = jload(os.path.join(R, "events.json"), {}) or {}
    out.update({"requests": sec.requests, "requests_total_this_run": int(prev.get("requests_total_this_run") or prev.get("requests") or 0) + sec.requests,
                "cached_reads": sec.cached, "throttled": sec.throttled, "errors": sec.errors, "stopped": sec.stopped,
                "seconds": round(time.time() - t0, 1), "companies_scanned": len(tickers), "companies_with_cik": sum(len(v) for v in t_of_cik.values()),
                "companies_with_events": len(comp), "by_type": dict(by_type.most_common()), "order": order, "events": comp})
    jsave(os.path.join(R, "events.json"), out)
    # source register: the SEC pivot's requests (state.py update adds keeps and leads at event companies per loop)
    try:
        import registry
        cfg = jload(os.path.join(R, "run.json"), {}) or {}
        srcp = cfg.get("sources") or os.path.join(os.path.dirname(R), registry.SOURCES_DEFAULT)
        reg, _ = registry.load_register(srcp)
        e = reg["sources"].setdefault(REGISTER_KEY, registry.new_entry("pivot", "sec_edgar", "sec_events", "pivot", "active"))
        if sec.requests:      # only real requests (cache reads are free); a re-scan adds just its new requests
            registry.apply_outcome(e, sec.requests, sec.throttled, 0, sum(len(c["events"]) for c in comp.values()) if not prev else 0, 0, 0, cfg.get("run_id") or R, 0)
        registry.save_register(srcp, reg)
    except Exception:
        pass
    print(json.dumps({"companies_scanned": len(tickers), "companies_with_events": len(comp), "by_type": dict(by_type.most_common()),
                      "top": [f"{t}:{comp[t]['top']['type']}:{comp[t]['top']['date']}" for t in order[:5]],
                      "requests": sec.requests, "throttled": sec.throttled, "errors": sec.errors, "stopped": sec.stopped,
                      "seconds": out["seconds"], "next": f"state.py pick --run {R}"}))


def show(a):
    d = jload(os.path.join(os.path.abspath(a.run), "events.json"), {}) or {}
    for t in (d.get("order") or [])[: a.top]:
        c = d["events"][t]
        print(json.dumps({"t": t, "score": c["score"], "types": c["types"], "top": c["top"]["form"] + " " + c["top"]["date"]}))


def event_map(R):
    """ticker -> company event record, from RUN/events.json ({} when the step did not run)."""
    return (jload(os.path.join(R, "events.json"), {}) or {}).get("events") or {}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("scan"); p.add_argument("--run", required=True); p.add_argument("--days", type=int, default=30)
    p.add_argument("--max-requests", type=int, default=120); p.add_argument("--max-seconds", type=int, default=180)
    p.add_argument("--max-pages", type=int, default=8, help="full-text search pages (100 hits each) per event query")
    p.add_argument("--rps", type=float, default=6.0, help="SEC requests per second (capped at 8)")
    p = sp.add_parser("show"); p.add_argument("--run", required=True); p.add_argument("--top", type=int, default=10)
    a = ap.parse_args()
    {"scan": scan, "show": show}[a.cmd](a)
