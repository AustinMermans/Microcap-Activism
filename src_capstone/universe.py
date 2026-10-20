"""Universe: U.S.-listed equities in the market-cap band, pulled from Yahoo's screener via yfinance.

Refreshed every run. Ticker is the join key.
"""

from __future__ import annotations

import logging
from datetime import date

import yfinance as yf
from yfinance import EquityQuery

from src_capstone.config import RunConfig
from src_capstone.gates import cap_in_range
from src_capstone.schema import UniverseRow
from src_capstone.state import stub_hit
from src_capstone.store import audit

logging.getLogger("yfinance").setLevel(logging.CRITICAL)

US_EXCHANGES = ["NMS", "NGM", "NCM", "NYQ", "ASE"]  # Nasdaq tiers, NYSE, NYSE American
PAGE_SIZE = 250


def fetch_universe(cfg: RunConfig) -> list[UniverseRow]:
    """All U.S.-listed equities with market cap in [cap_min, cap_max]."""
    q = EquityQuery("and", [
        EquityQuery("eq", ["region", "us"]),
        EquityQuery("is-in", ["exchange", *US_EXCHANGES]),
        EquityQuery("btwn", ["intradaymarketcap", cfg.cap_min, cfg.cap_max]),
    ])
    today, rows, offset = date.today(), [], 0
    while True:
        res = yf.screen(q, offset=offset, size=PAGE_SIZE,
                        sortField="intradaymarketcap", sortAsc=True)
        quotes = res.get("quotes", [])
        for x in quotes:
            cap = x.get("marketCap")
            if x.get("quoteType") != "EQUITY" or not cap:
                continue
            ok, _ = cap_in_range(float(cap), cfg.cap_min, cfg.cap_max)  # belt and braces
            if not ok:
                continue
            rows.append(UniverseRow(
                ticker=x["symbol"],
                issuer_name=x.get("longName") or x.get("shortName", ""),
                market_cap_usd=float(cap),
                market_cap_asof=today,
            ))
        offset += len(quotes)
        if not quotes or offset >= res.get("total", 0):
            break
    return rows


def load_universe(cfg: RunConfig) -> list[UniverseRow]:
    rows = sorted(fetch_universe(cfg), key=lambda r: r.ticker)
    return rows[: cfg.max_tickers] if cfg.max_tickers else rows


def universe_node(state: dict, *, ctx) -> dict:
    try:
        universe = load_universe(ctx.cfg)
    except NotImplementedError as exc:
        return {"universe": [], "stubbed": [stub_hit("universe", exc)]}
    audit("stage.universe", ctx.run_id, size=len(universe))
    return {"universe": universe}