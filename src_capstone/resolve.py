"""Match RawItems to universe issuers, in code. No model is involved.

Evidence, strongest first:
  cashtag      ``$ABCD`` in the text
  name         issuer name (legal suffixes stripped) as a whole phrase
  director     a known director's full name
  hint_ticker  the bare ticker the collector searched for, as an uppercase word
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from src_capstone.schema import MatchMethod, RawItem, ResolvedItem, UniverseRow
from src_capstone.store import audit

CASHTAG = re.compile(r"(?<![\w$])\$([A-Za-z]{1,5}(?:\.[A-Za-z])?)\b")

_SUFFIXES = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited",
    "llc", "plc", "lp", "holdings", "holding", "group", "the", "sa", "nv", "ag",
}  # fmt: skip
MIN_NAME_CHARS = 5  # shorter core names are too ambiguous to match on
MIN_BARE_TICKER_CHARS = 3


def cashtags(text: str) -> set[str]:
    return {m.upper() for m in CASHTAG.findall(text)}


def core_name(issuer_name: str) -> str:
    """'Acme Widgets, Inc.' -> 'acme widgets'. Lowercased, punctuation and suffixes removed."""
    words = re.sub(r"[^\w\s&]", " ", issuer_name.lower()).split()
    while words and words[-1] in _SUFFIXES:
        words.pop()
    while words and words[0] == "the":
        words.pop(0)
    return " ".join(words)


def _phrase_in(phrase: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text) is not None


def match_item(item: RawItem, universe: Iterable[UniverseRow]) -> list[ResolvedItem]:
    """All (issuer, method) matches for one item; at most one match per issuer."""
    text = item.text
    lowered = re.sub(r"[^\w\s&]", " ", text.lower())
    lowered = re.sub(r"\s+", " ", lowered)
    tags = cashtags(text)
    hint = (item.hint_ticker or "").upper()
    out: list[ResolvedItem] = []
    for row in universe:
        method: MatchMethod | None = None
        evidence = ""
        name = core_name(row.issuer_name)
        if row.ticker.upper() in tags:
            method, evidence = "cashtag", f"${row.ticker.upper()}"
        elif len(name) >= MIN_NAME_CHARS and _phrase_in(name, lowered):
            method, evidence = "name", name
        else:
            director = next(
                (d for d in row.director_names if _phrase_in(d.lower(), text.lower())), None
            )
            if director:
                method, evidence = "director", director
            elif (
                hint == row.ticker.upper()
                and len(hint) >= MIN_BARE_TICKER_CHARS
                and _phrase_in(hint, text)  # case-sensitive: uppercase word only
            ):
                method, evidence = "hint_ticker", hint
        if method:
            out.append(
                ResolvedItem(
                    item_id=item.item_id,
                    cik=row.cik,
                    ticker=row.ticker,
                    method=method,
                    evidence=evidence,
                )
            )
    return out


def resolve_items(items: list[RawItem], universe: list[UniverseRow]) -> list[ResolvedItem]:
    """Resolve every item. Items with no match are dropped."""
    return [match for item in items for match in match_item(item, universe)]


def resolve_node(state: dict, *, ctx) -> dict:
    resolved = resolve_items(state.get("stored_items", []), state.get("universe", []))
    audit("stage.resolve", ctx.run_id, matches=len(resolved))
    return {"resolved": resolved}
