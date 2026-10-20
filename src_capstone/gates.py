"""Hard gates. PURE CODE: no models, no network.

Each gate returns ``(passed, reason)``. A candidate must pass every gate before
verification.
"""

from __future__ import annotations

import math
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta

from src_capstone.config import RunConfig
from src_capstone.schema import Candidate
from src_capstone.store import audit
from src_capstone.text import normalize

GateResult = tuple[bool, str]

MIN_QUOTE_CHARS = 8


def quote_in_raw_text(quote: str | None, raw_text: str) -> GateResult:
    """The quote must appear verbatim in the stored raw text.

    Tolerates only whitespace, Unicode-form, curly-quote and dash differences.
    Case, wording, punctuation and ellipsis splices must match exactly.
    """
    if not quote or not quote.strip():
        return False, "quote is empty"
    q = normalize(quote)
    if len(q) < MIN_QUOTE_CHARS:
        return False, f"quote shorter than {MIN_QUOTE_CHARS} chars"
    if q in normalize(raw_text):
        return True, "quote found verbatim"
    return False, "quote not found verbatim in raw text"


def _as_utc(value: datetime | date) -> datetime:
    if not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day, tzinfo=UTC)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def date_in_window(
    post_date: datetime | date | None, now: datetime, lookback_days: int
) -> GateResult:
    """``now - lookback_days <= post_date <= now``, inclusive. Naive datetimes are UTC."""
    if post_date is None:
        return False, "post date unknown"
    post, now_utc = _as_utc(post_date), _as_utc(now)
    start = now_utc - timedelta(days=lookback_days)
    if post > now_utc:
        return False, f"post date {post.isoformat()} is in the future"
    if post < start:
        return False, f"post date {post.date()} older than {lookback_days} days"
    return True, "post date in window"


def cap_in_range(market_cap: float | None, cap_min: float, cap_max: float) -> GateResult:
    """``cap_min <= market_cap <= cap_max``, inclusive. None/NaN/non-positive fail."""
    if market_cap is None or isinstance(market_cap, bool):
        return False, "market cap missing"
    try:
        cap = float(market_cap)
    except (TypeError, ValueError):
        return False, "market cap not numeric"
    if math.isnan(cap) or cap <= 0:
        return False, "market cap missing"
    if cap < cap_min:
        return False, f"market cap {cap:,.0f} below {cap_min:,.0f}"
    if cap > cap_max:
        return False, f"market cap {cap:,.0f} above {cap_max:,.0f}"
    return True, "market cap in range"


def ticker_in_universe(ticker: str | None, universe_tickers: Collection[str]) -> GateResult:
    """Ticker (case-insensitive, optional leading '$') must be in this run's universe."""
    if not ticker or not ticker.strip():
        return False, "ticker missing"
    t = ticker.strip().lstrip("$").upper()
    if t in {u.upper() for u in universe_tickers}:
        return True, "ticker in universe"
    return False, f"ticker {t} not in universe"


def gate_failures(
    candidate: Candidate, universe_tickers: Collection[str], now: datetime, cfg: RunConfig
) -> list[str]:
    """Run every gate on a Candidate; return the failure reasons (empty = pass)."""
    ex, raw, row = candidate.extraction, candidate.raw, candidate.row
    checks: list[tuple[str, GateResult]] = [
        ("quote", quote_in_raw_text(ex.quote_verbatim, raw.text)),
        ("date", date_in_window(raw.post_date, now, cfg.lookback_days)),
        ("cap", cap_in_range(row.market_cap_usd, cfg.cap_min, cfg.cap_max)),
        ("ticker", ticker_in_universe(row.ticker, universe_tickers)),
    ]
    if ex.holding_claim != "none":
        checks.append(("holding_quote", quote_in_raw_text(ex.holding_quote, raw.text)))
    if not ex.is_shareholder_grievance:
        checks.append(("grievance", (False, "model judged not a shareholder grievance")))
    return [f"{name}: {reason}" for name, (ok, reason) in checks if not ok]


def gates_node(state: dict, *, ctx) -> dict:
    tickers = {row.ticker for row in state.get("universe", [])}
    gated = []
    for cand in state.get("candidates", []):
        failures = gate_failures(cand, tickers, ctx.now, ctx.cfg)
        audit("gate.result", ctx.run_id, item_id=cand.raw.item_id, failures=failures)
        if not failures:
            gated.append(cand)
    return {"gated": gated}
