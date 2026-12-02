"""G1: live SEC EDGAR check behind hard gate 5 (no existing activist). verify_leads.py calls it for every lead company that the stored
activism snapshot does not already exclude, because the snapshot ages (V11: BARK had a contested proxy in Jan/Feb 2026 and was
marked not activist; CTNT filed a 13D and a contested proxy and was missing from the snapshot).

For one ticker:
  1. CIK from sec.gov/files/company_tickers.json (or the snapshot row), submissions from data.sec.gov/submissions/CIK##########.json
     (older submission pages too when the recent block does not reach back to the window start).
  2. CONTEST: any PREC14A, DEFC14A, DFAN14A, PRRN14A, PREC14C or DEFC14C filed in the last 24 months fails the gate.
  3. NEW 13D: every Schedule 13D / 13D/A filed after the snapshot's asof date (or, for a company the snapshot does not list at all, every
     13D in the 24-month window, at most 6 read, newest first) is fetched and its Item 4 classified with leads-activism's rules
     (activism.classify): 'activist' fails; 'ambiguous' fails too (only a reader can clear it, so the gate fails closed); 'passive' and
     'unknown' (an amendment that does not restate Item 4) pass.
  4. FAIL CLOSED: if the CIK map, the submissions or a 13D document cannot be read, the gate fails ("cannot confirm").
SEC fair access: User-Agent with a contact address, at most 5 requests per second here, 403/429 backed off and never bypassed.
Every response is cached in the given directory for the run (one directory per run; nothing is shared across runs).

CLI (smoke test): python edgar_live.py --tickers BARK,CTNT,OPTT --cache DIR [--asof 2026-10-21] [--activism LIST]
"""
import argparse, json, os, re, sys, time, urllib.error, urllib.request
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "leads-activism", "scripts"))
import activism as act  # noqa: E402  (classify, parse_filing, FORMS)

from request_identity import sec_user_agent  # noqa: E402

CONTEST_FORMS = {"PREC14A", "DEFC14A", "DFAN14A", "PRRN14A", "PREC14C", "DEFC14C"}
MONTHS = 24
RPS = 5.0


class EdgarError(Exception):
    pass


class Gate5Live:
    def __init__(self, cache_dir, asof=None, snapshot_tickers=None, snapshot_cik=None, months=MONTHS, rps=RPS):
        self.cache = os.path.abspath(cache_dir)
        os.makedirs(os.path.join(self.cache, "docs"), exist_ok=True)
        self.asof = asof or "0000-00-00"
        self.snap = {t.upper() for t in (snapshot_tickers or ())}
        self.snap_cik = {k.upper(): v for k, v in (snapshot_cik or {}).items() if v}
        self.cutoff = (date.today() - timedelta(days=int(months * 30.44))).isoformat()
        self.rps = rps
        self.memo = {}
        self.tmap = None
        self.stats = {"checked": 0, "passed": 0, "failed_contest": 0, "failed_new_13d": 0, "edgar_errors": 0, "requests": 0, "cache_hits": 0,
                      "throttled": 0, "failed_tickers": {}}
        self._last = 0.0

    # ---- HTTP (cached for the run; 404 = no such record; anything else after retries = EdgarError)
    def get(self, url, as_json=True):
        key = re.sub(r"[^A-Za-z0-9._-]", "_", url.split("://", 1)[1])[-180:]
        cf = os.path.join(self.cache, key)
        if os.path.exists(cf):
            self.stats["cache_hits"] += 1
            raw = open(cf, encoding="utf-8").read()
            if raw == "":
                return None
            return json.loads(raw) if as_json else raw
        user_agent = sec_user_agent()
        for attempt in range(4):
            wait = 1.0 / self.rps - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept-Encoding": "identity"}), timeout=40) as r:
                    self.stats["requests"] += 1
                    raw = r.read().decode("utf-8", "replace")
                open(cf, "w", encoding="utf-8").write(raw)
                return json.loads(raw) if as_json else raw
            except urllib.error.HTTPError as e:
                self.stats["requests"] += 1
                if e.code == 404:
                    open(cf, "w", encoding="utf-8").write("")
                    return None
                if e.code in (403, 429):        # SEC throttle: back off, never bypass
                    self.stats["throttled"] += 1
                    time.sleep(10 * (attempt + 1))
                else:
                    time.sleep(2)
            except Exception:
                time.sleep(2)
        raise EdgarError(f"SEC EDGAR unreachable: {url}")

    def cik(self, t):
        if t in self.snap_cik:
            return int(self.snap_cik[t])
        if self.tmap is None:
            ct = self.get("https://www.sec.gov/files/company_tickers.json")
            if not ct:
                raise EdgarError("SEC ticker map unavailable")
            self.tmap = {v["ticker"].upper(): int(v["cik_str"]) for v in ct.values()}
        return self.tmap.get(t) or self.tmap.get(t.replace("-", ".")) or self.tmap.get(t.replace(".", "-"))

    def filings(self, cik):
        sub = self.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        if not sub:
            raise EdgarError(f"no submissions record for CIK {cik}")
        rec = sub["filings"]["recent"]
        fl = [(rec["form"][i], rec["filingDate"][i], rec["accessionNumber"][i], rec["primaryDocument"][i]) for i in range(len(rec["form"]))]
        oldest = rec["filingDate"][-1] if rec["filingDate"] else "9999"
        if oldest > self.cutoff:
            for f in sub["filings"].get("files", []):
                if f.get("filingTo", "0") >= self.cutoff:
                    d = self.get("https://data.sec.gov/submissions/" + f["name"])
                    if d is None:
                        raise EdgarError(f"older submissions page missing: {f['name']}")
                    fl += [(d["form"][i], d["filingDate"][i], d["accessionNumber"][i], d["primaryDocument"][i]) for i in range(len(d["form"]))]
        return fl

    # ---- the check
    def check(self, ticker):
        """-> (ok, reason, evidence). ok False = gate 5 fails (activist, contest, or cannot confirm)."""
        t = ticker.upper()
        if t in self.memo:
            return self.memo[t]
        self.stats["checked"] += 1
        try:
            res = self._check(t)
        except EdgarError as e:
            self.stats["edgar_errors"] += 1
            res = (False, f"activism: cannot confirm on live SEC EDGAR ({e}); gate 5 fails closed", {"source": "live SEC EDGAR", "error": str(e)})
        if res[0]:
            self.stats["passed"] += 1
        else:
            self.stats["failed_tickers"][t] = res[2].get("kind", "error")
        self.memo[t] = res
        return res

    def _check(self, t):
        cik = self.cik(t)
        if not cik:
            raise EdgarError(f"no CIK for {t}")
        fl = self.filings(cik)
        contest = sorted({x for x in fl if x[0].upper() in CONTEST_FORMS and x[1] >= self.cutoff}, key=lambda x: x[1], reverse=True)
        if contest:
            form, filed, acc, prim = contest[0]
            self.stats["failed_contest"] += 1
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{prim}"
            return (False, f"activism: contested-proxy filing {form} on {filed} (live SEC EDGAR)",
                    {"source": "live SEC EDGAR", "kind": "contest", "form": form, "filed": filed, "url": url, "contest_filings": len(contest)})
        in_snap = t in self.snap
        d13 = sorted({x for x in fl if x[0].upper() in act.FORMS and x[1] >= self.cutoff}, key=lambda x: x[1], reverse=True)
        todo = [x for x in d13 if x[1] > self.asof] if in_snap else d13[:6]
        read = []
        for form, filed, acc, prim in todo:
            e0 = act.STATS["errors"]
            p = act.parse_filing(cik, acc, prim, os.path.join(self.cache, "docs"), self.rps)
            if act.STATS["errors"] > e0 or not (p["item4"] or p["filer"] or p["context"]):   # a 404 on a listed 13D is unreadable too
                raise EdgarError(f"13D document unreadable: {acc}")
            kind, tags, why = act.classify(p["item4"], p["context"])
            read.append({"form": form, "filed": filed, "url": p["doc"], "filer": p["filer"], "kind13d": kind, "why": why})
            if kind in ("activist", "ambiguous"):
                self.stats["failed_new_13d"] += 1
                return (False, f"activism: {form} filed {filed} by {p['filer'][:80] or 'a holder'}: Item 4 {kind} ({why}) (live SEC EDGAR"
                        + (", after the snapshot" if in_snap else ", company not in the snapshot") + ")",
                        {"source": "live SEC EDGAR", "kind": "new_13d", "form": form, "filed": filed, "url": p["doc"], "item4_class": kind, "why": why})
        return (True, "", {"source": "live SEC EDGAR", "kind": "pass", "cik": cik, "contest_window_from": self.cutoff,
                           "new_13d_read": len(read), "snapshot_asof": self.asof, "in_snapshot": in_snap})


def from_snapshot(path, cache_dir):
    """Gate5Live configured from an activism list (its asof date, its tickers and CIKs)."""
    doc = json.load(open(path, encoding="utf-8-sig"))
    rows = doc.get("companies", []) if isinstance(doc, dict) else doc
    asof = doc.get("asof") if isinstance(doc, dict) else None
    return Gate5Live(cache_dir, asof, [r["ticker"] for r in rows if isinstance(r, dict) and r.get("ticker")],
                     {r["ticker"]: r.get("cik") for r in rows if isinstance(r, dict) and r.get("ticker")})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", required=True); ap.add_argument("--cache", required=True)
    ap.add_argument("--activism", default=os.path.abspath(os.path.join(HERE, "..", "..", "..", "data", "activism.json")))
    a = ap.parse_args()
    g = from_snapshot(a.activism, a.cache)
    for t in [x.strip().upper() for x in a.tickers.split(",") if x.strip()]:
        ok, why, ev = g.check(t)
        print(json.dumps({"ticker": t, "pass": ok, "why": why, **{k: ev.get(k) for k in ("form", "filed", "url", "kind") if ev.get(k)}}))
    print(json.dumps({k: v for k, v in g.stats.items()}))
