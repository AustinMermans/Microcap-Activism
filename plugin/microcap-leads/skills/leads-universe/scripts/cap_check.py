"""Deterministic market-cap check for specific tickers, straight from yfinance, with source and timestamp. Used by leads-verify as hard gate 1.

usage: python cap_check.py EXMP DEMO ... [--cap-max 3e8] [--cap-min 0] ; prints JSON lines.
A ticker passes only if yfinance returns a positive number inside the band. Nothing here is model-written.
"""
import argparse, json, sys, warnings
from datetime import datetime, timezone

warnings.filterwarnings("ignore")
import yfinance as yf

def check(ticker, cap_min=0.0, cap_max=3e8):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        cap = yf.Ticker(ticker).fast_info["market_cap"]
    except Exception as e:  # network, delisted, unknown symbol
        return {"ticker": ticker, "ok": False, "reason": f"lookup failed: {type(e).__name__}", "source": "yfinance-fast_info", "asof": now}
    if cap is None or not (cap > 0):
        return {"ticker": ticker, "ok": False, "reason": "market cap missing", "source": "yfinance-fast_info", "asof": now}
    ok = cap_min <= cap <= cap_max
    return {"ticker": ticker, "ok": ok, "market_cap_usd": float(cap), "reason": "in band" if ok else f"outside band ({cap:,.0f})", "source": "yfinance-fast_info", "asof": now}

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("tickers", nargs="+"); ap.add_argument("--cap-min", type=float, default=0.0); ap.add_argument("--cap-max", type=float, default=3e8)
    a = ap.parse_args()
    for t in a.tickers:
        print(json.dumps(check(t.upper().lstrip("$"), a.cap_min, a.cap_max)))
