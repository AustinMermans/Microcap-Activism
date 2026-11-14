"""Cheap code filter before the tier-0 prejudge (node M5). Drops only obvious non-candidates; every drop is logged with its reason.

Reasons (checked in this order):
  emoji_only   no letters left after removing links, cashtags, @mentions and emoji
  links_only   a link plus fewer than 4 words of its own
  short        fewer than --min-words (default 12) words of its own (links, cashtags, @mentions and numbers do not count)
  price_chart  at least 2 price/chart/trading terms and NO term about people, conduct or governance (management, CEO, board, dilution,
               offering, they/them, promises, PR, lies, ...). Any such term keeps the post: the filter only drops pure market talk.

  python cheapfilter.py --in shortlist.jsonl --out kept.jsonl --log dropped.jsonl [--stats stats.json] [--min-words 12]
Prints {in, kept, dropped, by_reason}.
"""
import argparse, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from keywords import MG, CONC  # noqa: E402

URL = re.compile(r"(https?://|www\.)\S+", re.I)
TAG = re.compile(r"[$#@][A-Za-z][\w.]*")
WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’-]*")    # I2: German words (umlauts, ß) count as words
PRICE = re.compile(r"\b(chart|charts|support|resistance|breakout|break ?out|breakdown|rsi|macd|ema|sma|vwap|fib\w*|candle\w*|wedge|flag|"
                   r"cup and handle|bull flag|bear flag|gap ?(up|down|fill)?|squeeze|float|short interest|volume|vol|bid|ask|level|levels|"
                   r"entry|exit|stop ?loss|swing|scalp\w*|day ?trad\w*|calls|puts|options?|strike|expiry|pt|price target|target|"
                   r"moon\w*|rocket\w*|rip\w*|run\w*|runner|pump\w*|dump\w*|dip|bounce|green|red|oversold|overbought|consolidat\w*|"
                   r"uptrend|downtrend|trend\w*|bullish|bearish|bull|bear|long|short|shorts|cover\w*|ath|52 ?week|high|low|lows|highs|"
                   r"premarket|pre-market|after ?hours|ah|pm|close|open|tick\w*|halt\w*|price|cents|penny|pennies|bucks|%)\b", re.I)
# anything about people, conduct or governance keeps a post (wider than the keyword gate on purpose)
PEOPLE = re.compile(r"\b(they|them|their|these guys|this guy|he|she|his|her|company|co|mgmt|management|managers?|ceo|cfo|coo|cto|founder|"
                    r"chair\w*|president|exec\w*|officers?|board|directors?|insiders?|team|leadership|promis\w*|lie[sd]?|lying|liars?|fraud\w*|"
                    r"scam\w*|crook\w*|thie\w*|steal\w*|stole|sec|lawsuit|sue|class action|pr|press release|news ?release|update\w*|"
                    r"communicat\w*|silen\w*|transparen\w*|accountab\w*|vote|voting|proxy|meeting|agm|shareholders?|stockholders?|investors?|"
                    r"dilut\w*|offering|atm|reverse split|r/s|warrants?|shelf|s-3|authori[sz]ed|pay|paid|salary|bonus\w*|compensation|"
                    r"options grant|incompeten\w*|clown\w*|joke|disgrace\w*|shame\w*|greed\w*|corrupt\w*|replace|resign\w*|fire[ds]?|"
                    r"guidance|deadline|delay\w*|failed|failure|mislead\w*|misled|hype|empty|nothing|never|why|wtf|"
                    # I2: German (wallstreet-online.de): board, management, dilution, capital raise, vote, holders, pay, lies, fraud
                    r"vorstand\w*|aufsichtsrat\w*|f[uü]hrung\w*|verw[aä]sser\w*|kapitalerh[oö]h\w*|kapitalma[sß]nahme\w*|"
                    r"zusammenlegung|hauptversammlung|abstimmung\w*|aktion[aä]r\w*|geh[aä]lt\w*|verg[uü]tung\w*|l[uü]ge\w*|"
                    r"gelogen|betrug\w*|abzocke\w*|versprech\w*|versprochen|unf[aä]hig\w*|insider\w*|finanzierung|neue aktien)\b", re.I)
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")


def own_words(text):
    t = TAG.sub(" ", URL.sub(" ", text or ""))
    return [w for w in WORD.findall(t) if len(w) > 1 or w.lower() in ("i", "a")]


def classify(text, min_words=12):
    """Return a drop reason, or None to keep."""
    text = text or ""
    words = own_words(text)
    if not words:
        return "emoji_only"
    if URL.search(text) and len(words) < 4:
        return "links_only"
    if len(words) < min_words:
        return "short"
    body = URL.sub(" ", text)
    if len(PRICE.findall(body)) >= 2 and not (PEOPLE.search(body) or MG.search(body) or CONC.search(body)):
        return "price_chart"
    return None


def filter_records(recs, min_words=12):
    kept, dropped = [], []
    for r in recs:
        why = classify(r.get("text"), min_words)
        if why:
            dropped.append((r, why))
        else:
            kept.append(r)
    return kept, dropped


def log_row(r, why):
    return {"id": r.get("id"), "venue": r.get("collector") or r.get("venue"), "ticker": r.get("ticker_hint") or r.get("ticker"), "reason": why,
            "words": len(own_words(r.get("text"))), "text": (r.get("text") or "")[:160]}


def stats_of(n_in, kept, dropped):
    by_r, by_v = {}, {}
    for r, why in dropped:
        by_r[why] = by_r.get(why, 0) + 1
        v = r.get("collector") or r.get("venue")
        by_v.setdefault(v, {})[why] = by_v.setdefault(v, {}).get(why, 0) + 1
    return {"in": n_in, "kept": len(kept), "dropped": len(dropped), "by_reason": by_r, "by_venue": by_v}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True); ap.add_argument("--out", required=True); ap.add_argument("--log", required=True)
    ap.add_argument("--stats", default=""); ap.add_argument("--min-words", type=int, default=12)
    a = ap.parse_args()
    recs = [json.loads(l) for l in open(a.inp, encoding="utf-8") if l.strip()]
    kept, dropped = filter_records(recs, a.min_words)
    with open(a.out, "w", encoding="utf-8") as f:
        for r in kept:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(a.log, "w", encoding="utf-8") as f:
        for r, why in dropped:
            f.write(json.dumps(log_row(r, why), ensure_ascii=False) + "\n")
    st = stats_of(len(recs), kept, dropped)
    if a.stats:
        json.dump(st, open(a.stats, "w"), indent=1)
    print(json.dumps({k: st[k] for k in ("in", "kept", "dropped", "by_reason")}))
