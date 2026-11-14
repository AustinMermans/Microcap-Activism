"""Build the company universe: U.S.-listed equities in a market-cap band, from Yahoo's screener through yfinance.

Adapted from Ruben's src_capstone/universe.py (same screener query), made standalone: no package imports, JSON output, slicing for
parallel agents, and a few free filters (SPAC-style names, warrant/unit tickers). Market cap and its date come from the tool, never from a model.

usage: python universe.py --out universe.json [--cap-min 5e6] [--cap-max 3e8] [--slice 0/4] [--sectors "Healthcare,Technology"]
"""
import argparse, json, logging, re, sys, warnings
from datetime import date

warnings.filterwarnings("ignore")
import yfinance as yf
from yfinance import EquityQuery

logging.getLogger("yfinance").setLevel(logging.CRITICAL)
US_EXCHANGES = ["NMS", "NGM", "NCM", "NYQ", "ASE"]   # Nasdaq tiers, NYSE, NYSE American
PAGE_SIZE = 250
SHELL = re.compile(r"\b(acquisition (corp|co)|blank check|trust$|warrant|unit(s)?$|rights?$)\b", re.I)

def fetch(cap_min, cap_max):
    q = EquityQuery("and", [
        EquityQuery("eq", ["region", "us"]),
        EquityQuery("is-in", ["exchange", *US_EXCHANGES]),
        EquityQuery("btwn", ["intradaymarketcap", cap_min, cap_max]),
    ])
    today, rows, offset = date.today().isoformat(), [], 0
    while True:
        res = yf.screen(q, offset=offset, size=PAGE_SIZE, sortField="intradaymarketcap", sortAsc=True)
        quotes = res.get("quotes", [])
        for x in quotes:
            cap = x.get("marketCap")
            if x.get("quoteType") != "EQUITY" or not cap or not (cap_min <= float(cap) <= cap_max):
                continue
            rows.append({
                "ticker": x["symbol"], "name": x.get("longName") or x.get("shortName", ""),
                "market_cap_usd": float(cap), "market_cap_asof": today, "market_cap_source": "yfinance-screener",
                "exchange": x.get("fullExchangeName") or x.get("exchange"), "sector": x.get("sector"), "industry": x.get("industry"),
            })
        offset += len(quotes)
        if not quotes or offset >= res.get("total", 0):
            break
    return rows

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--cap-min", type=float, default=5e6)
    ap.add_argument("--cap-max", type=float, default=3e8)
    ap.add_argument("--slice", default="0/1", help="i/n: keep every n-th ticker starting at i, so parallel agents get disjoint slices")
    ap.add_argument("--sectors", default="", help="comma list; keep only these sectors (empty = all)")
    a = ap.parse_args()
    rows = sorted(fetch(a.cap_min, a.cap_max), key=lambda r: r["ticker"])
    before = len(rows)
    rows = [r for r in rows if not SHELL.search(r["name"]) and not re.search(r"[-.](W|WS|WT|U|R)$", r["ticker"])]
    if a.sectors:
        keep = {s.strip().lower() for s in a.sectors.split(",")}
        rows = [r for r in rows if (r.get("sector") or "").lower() in keep]
    i, n = (int(x) for x in a.slice.split("/"))
    rows = [r for k, r in enumerate(rows) if k % n == i]
    json.dump({"asof": date.today().isoformat(), "cap_min": a.cap_min, "cap_max": a.cap_max, "source": "yfinance-screener", "slice": a.slice,
               "screened": before, "rows": rows}, open(a.out, "w", encoding="utf-8"), indent=1)
    print(f"universe: {before} screened, {len(rows)} kept (slice {a.slice}) -> {a.out}")

if __name__ == "__main__":
    main()
