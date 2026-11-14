"""Hard gates. Pure code: no models, no network. Each gate returns (passed, reason).

Adapted from Ruben's src_capstone/gates.py and text.py, made standalone so the plugin does not need the package installed.
"""
from __future__ import annotations
import math, re, unicodedata
from datetime import UTC, date, datetime, timedelta

GateResult = tuple[bool, str]
MIN_QUOTE_CHARS = 8
_TRANSLATE = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"', "„": '"', "–": "-", "—": "-", "−": "-", " ": " ", "​": ""})
_WS = re.compile(r"\s+")

def normalize(text: str) -> str:
    """NFKC, straighten quotes and dashes, collapse whitespace. Case is preserved."""
    return _WS.sub(" ", unicodedata.normalize("NFKC", text).translate(_TRANSLATE)).strip()

def quote_in_text(quote: str | None, text: str) -> GateResult:
    """The quote must appear verbatim in the text. Only whitespace, Unicode-form, curly-quote and dash differences are tolerated."""
    if not quote or not quote.strip():
        return False, "quote is empty"
    q = normalize(quote)
    if len(q) < MIN_QUOTE_CHARS:
        return False, f"quote shorter than {MIN_QUOTE_CHARS} chars"
    return (True, "quote found verbatim") if q in normalize(text) else (False, "quote not found verbatim")

def _utc(v: datetime | date) -> datetime:
    if not isinstance(v, datetime):
        v = datetime(v.year, v.month, v.day, tzinfo=UTC)
    return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)

def date_in_window(post_date: datetime | date | str | None, now: datetime, lookback_days: int = 90) -> GateResult:
    if post_date is None:
        return False, "post date unknown"
    if isinstance(post_date, str):
        post_date = datetime.fromisoformat(post_date.replace("Z", "+00:00"))
    post, now_utc = _utc(post_date), _utc(now)
    if post > now_utc:
        return False, "post date is in the future"
    if post < now_utc - timedelta(days=lookback_days):
        return False, f"post date {post.date()} older than {lookback_days} days"
    return True, "post date in window"

def cap_in_range(market_cap: float | None, cap_min: float = 0.0, cap_max: float = 3e8) -> GateResult:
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

def ticker_in_universe(ticker: str | None, universe: set[str]) -> GateResult:
    if not ticker or not ticker.strip():
        return False, "ticker missing"
    t = ticker.strip().lstrip("$").upper()
    return (True, "ticker in universe") if t in universe else (False, f"ticker {t} not in universe")
