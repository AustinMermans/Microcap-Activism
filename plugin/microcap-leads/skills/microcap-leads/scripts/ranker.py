"""Free first-pass ranker (V2): a logistic regression on TF-IDF + six hand features that predicts the Haiku first-pass (tier-0) keep
decision, then a small current-rule holder/grievance cue is mixed into the sort score. The least promising part of the shortlist is
cut before any model reads it. Code only; no tokens.

Model: <plugin>/data/tier0_ranker.joblib = (TfidfVectorizer, LogisticRegression), trained on 8,265 tier-0 decisions (B1/g2, M4/g2,
N7/g1, V1/g3 run 1 loop 1; see data/tier0_ranker.README.json). Held-out check (trained without V1): reading the top 30 percent of
V1 run 1's shortlist kept 22/22 delivered leads and 77 percent of the first-pass keeps; top 40 percent kept 87 percent.
The feature code below is copied from the workspace trainer (tools/train_prefilter.py) and must stay identical to it.

  python ranker.py --in shortlist.jsonl [--keep 0.35 --min-keep 150 --max-keep 700] [--leads leads.json]
      prints how many posts the cut keeps, the score range of the dropped tail and (with --leads) how many of those leads survive.
Used by state.py prefilter (rank_cut).
"""
import argparse, json, math, os, re
from collections import Counter

import numpy as np
import person_packets

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.abspath(os.path.join(HERE, "..", "..", "..", "data", "tier0_ranker.joblib"))

# ---- feature code: identical to tools/train_prefilter.py
MG = re.compile(r"\b(ceo|cfo|management|mgmt|board|director|insider|exec|executive|chair|founder|they|company)\b", re.I)
ACT = re.compile(r"\b(dilut|offering|atm|reverse split|r/s|rs\b|salary|pay|bonus|comp|options?|warrant|related|promis|guidance|mislead|lie|lied|silence|update|pr\b|press release|buyback|proxy|vote|shareholders?|investors?|holders?|scam|fraud)\w*", re.I)
OWN = re.compile(r"\b(my shares|i own|i hold|i'm long|im long|still long|bought|added|averag|bag ?holder|we |our |us\b|diluted us)", re.I)


def clean(t):
    return re.sub(r"\s+", " ", re.sub(r"https?://\S+|\$[A-Za-z.]{1,8}|@\w+", " ", t or "")).strip().lower()


def hand(texts):
    from scipy.sparse import csr_matrix
    rows = []
    for t in texts:
        rows.append([len(MG.findall(t)), len(ACT.findall(t)), len(OWN.findall(t)), np.log1p(len(t)), t.count("?"), t.count("http")])
    return csr_matrix(np.array(rows, dtype=float))
# ---- end of copied feature code

_model = None


def load(path=MODEL):
    global _model
    if _model is None:
        import joblib
        _model = joblib.load(path)
    return _model


def score(texts, path=MODEL):
    """Probability that the Haiku first pass would keep each text."""
    if not texts:
        return np.array([])
    from scipy.sparse import hstack
    tv, clf = load(path)
    X = hstack([tv.transform([clean(t) for t in texts]), hand(texts)]).tocsr()
    return clf.predict_proba(X)[:, 1]


def keep_count(n, keep=0.35, min_keep=150, max_keep=700):
    """Top `keep` share, never fewer than min_keep (or all, if there are fewer) and never more than max_keep."""
    if n <= min_keep:
        return n
    return int(max(min_keep, min(max_keep, round(n * keep))))


# V3: only the sites whose posts were useful and few are exempt from the cut; StockTwits and Bluesky are ranked and cut
# (V2 run 1 loop 2: 347 exempt posts, most of them Bluesky and company-subreddit posts, pushed the shortlist to 661).
EXEMPT = ("reddit_archive", "reddit_submission", "ihub", "stockhouse", "tradingview")
EXEMPT_CAP = 150   # H1: at most this many exempt (non-StockTwits) posts per loop go to the judge uncut; beyond it they are ranked among themselves
PRIORITY_WEIGHT = 0.4  # Current holder + independent-grievance cues; see blind tail audit and cross-run replay.
# I2: the snowball's new venues (snowball_venues.py) are non-StockTwits sites: exempt within the same cap. Filtered Bluesky posts
# (collector bluesky_filtered: cashtag in the text, bot authors dropped) are exempt; the loop's unfiltered Bluesky collector is still cut.
NEW_VENUE_COLLECTORS = ("substack", "changeorg", "wallstreet_online", "bluesky_filtered")


def exempt(r):
    # V7: company-subreddit posts are ranked and cut like StockTwits: a subreddit named like the company is often about something
    # else (V6: r/RaIn weather posts and r/Meridian city posts reached the judge through the exemption and were all rejected)
    # G1: company-subreddit posts from a subreddit that passed the collision check (sub_checked) are exempt again, like every other
    # non-StockTwits post; the check is what keeps r/RaIn- and r/Meridian-style collisions out now
    if r.get("collector") == "company_subs":
        return bool(r.get("sub_checked"))
    if r.get("collector") in NEW_VENUE_COLLECTORS:
        return True
    return r.get("venue") in EXEMPT


def rank_cut(records, keep=0.35, min_keep=150, max_keep=700, path=MODEL):
    """Returns (kept records in their original order, dropped records, stats). Each ranked record gets 'rank_score'.
    EXEMPT sites have a separate 150-post cap to protect source diversity; overflow is ranked within that pool. StockTwits and
    unfiltered Bluesky posts are ranked together under their own cap. Both pools use the same blended sort score.
    If the model cannot be loaded (for example a different scikit-learn version), nothing is cut and the reason is recorded."""
    other = [r for r in records if exempt(r)]
    records = [r for r in records if not exempt(r)]
    over = []
    if len(other) > EXEMPT_CAP:   # H1: the history snowball can bring thousands of subreddit posts; rank them among themselves, keep the top
        try:
            other, over, _ = _rank_cut(other, 0.0, EXEMPT_CAP, EXEMPT_CAP, path)
        except Exception:
            pass
    try:
        kept, dropped, st = _rank_cut(records, keep, min_keep, max_keep, path)
    except Exception as e:      # never lose leads because the free ranker is unavailable
        return other + records, over, {"in": len(records) + len(other) + len(over), "kept": len(records) + len(other), "dropped": len(over), "error": f"{type(e).__name__}: {e}", "cut": "skipped"}
    dropped = dropped + over
    st["exempt"] = len(other)
    st["exempt_over_cap_dropped"] = len(over)
    st["exempt_over_cap_by_site"] = dict(Counter(r.get("collector") or r.get("venue") for r in over))
    st["exempt_by_site"] = dict(Counter(r.get("collector") or r.get("venue") for r in other))
    st["ranked_by_site"] = dict(Counter(r.get("collector") or r.get("venue") for r in records))
    return other + kept, dropped, st


def _rank_cut(records, keep, min_keep, max_keep, path):
    n = len(records)
    s = score([r.get("text") or "" for r in records], path)
    for r, x in zip(records, s):
        r["rank_score"] = round(float(x), 4)
    k = keep_count(n, keep, min_keep, max_keep)
    # The model learned older keep decisions, many before the current strict
    # holder/grievance rule. A small cue term recovers current-rule posts near
    # its cutoff without using issuer-specific or past-run lead identities.
    blended = np.array([math.log(p / (1 - p)) + PRIORITY_WEIGHT * person_packets.priority(r)
                        for r, x in zip(records, s)
                        for p in [min(0.9999, max(0.0001, float(x)))]])
    order = np.argsort(-blended, kind="stable") if n else np.array([], dtype=int)
    top = set(int(i) for i in order[:k])
    kept = [r for i, r in enumerate(records) if i in top]
    dropped = [r for i, r in enumerate(records) if i not in top]
    ds = [r["rank_score"] for r in dropped]
    ks = [r["rank_score"] for r in kept]
    st = {"in": n, "kept": len(kept), "dropped": len(dropped), "keep_share": keep, "min_keep": min_keep, "max_keep": max_keep,
          "kept_score_min": min(ks) if ks else None, "kept_score_max": max(ks) if ks else None,
          "dropped_score_min": min(ds) if ds else None, "dropped_score_max": max(ds) if ds else None,
          "model": os.path.basename(path), "priority_weight": PRIORITY_WEIGHT}
    return kept, dropped, st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True); ap.add_argument("--keep", type=float, default=0.35)
    ap.add_argument("--min-keep", type=int, default=150); ap.add_argument("--max-keep", type=int, default=700); ap.add_argument("--leads", default="")
    a = ap.parse_args()
    recs = [json.loads(l) for l in open(a.inp, encoding="utf-8") if l.strip()]
    kept, dropped, st = rank_cut(recs, a.keep, a.min_keep, a.max_keep)
    if a.leads:
        leads = json.load(open(a.leads, encoding="utf-8"))
        ids = {r["id"] for r in kept}
        lt = {clean(r.get("text") or "")[:80] for r in kept}
        st["leads"] = len(leads)
        st["leads_kept"] = sum(1 for l in leads if l.get("id") in ids or clean(l.get("text") or "")[:80] in lt)
    print(json.dumps(st))


if __name__ == "__main__":
    main()
