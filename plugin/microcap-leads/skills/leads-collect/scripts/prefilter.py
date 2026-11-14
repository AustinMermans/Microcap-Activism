"""Free first screen over collected posts, before any model reads anything.

Stages (each counted for the stage-survival ledger):
  window      post inside the lookback window
  length      at least 70 characters
  followers   drop accounts with 10,000+ followers (news and promotion accounts)
  keywords    management terms AND (owner terms OR concrete-conduct terms)
  novelty     drop authors in --exclude-authors (people already shown or contacted) and ids in --exclude-ids
  author_cap  at most --max-per-author posts per author
  ranker      only if more than --max-judge posts remain (default 250): keep the top --max-judge by a small model trained on the team's judgments (needs scikit-learn)

usage: python prefilter.py --in candidates.jsonl --out shortlist.jsonl --stats stats.json [--keep-frac 0.6] [--max-per-author 2]
                           [--exclude-authors file.txt] [--exclude-ids file.txt] [--days 90]
"""
import argparse, json, os, re, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from keywords import MG, OWN, CONC  # noqa: E402

EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "data", "ranker.joblib")


def hand(bodies):
    import numpy as np
    from scipy.sparse import csr_matrix
    rows = []
    for b in bodies:
        rows.append([len(MG.findall(b)), len(OWN.findall(b)), len(CONC.findall(b)), np.log1p(len(b)), b.count("http"), len(EMOJI.findall(b)), b.count("#"),
                     len(re.findall(r"\b(I|my|me|we|our|us)\b", b, re.I)),
                     len(re.findall(r"\b(alert|breaking|announces?|reports?|press release|price target|PT)\b", b, re.I))])
    return csr_matrix(np.array(rows, dtype=float))


def clean(text):
    import html
    t = html.unescape(text)
    t = re.sub(r"https?://\S+", " URL ", t)
    t = re.sub(r"\$[A-Za-z.]{1,8}", " TICK ", t)
    t = re.sub(r"@\w+", " HANDLE ", t)
    return re.sub(r"\s+", " ", t).strip()


def rank_scores(posts):
    import joblib
    from scipy.sparse import hstack, csr_matrix
    tv, mu, sd, clf = joblib.load(MODEL)
    bodies = [p["text"] for p in posts]
    xw = tv.transform([clean(b) for b in bodies])
    xh = (hand(bodies).toarray() - mu) / sd
    return clf.predict_proba(hstack([xw, csr_matrix(xh)]).tocsr())[:, 1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stats", required=True)
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--keep-frac", type=float, default=1.0)
    ap.add_argument("--max-judge", type=int, default=250, help="if more posts than this survive, the ranker keeps the top max-judge")
    ap.add_argument("--max-per-author", type=int, default=2)
    ap.add_argument("--exclude-authors", default="")
    ap.add_argument("--exclude-ids", default="")
    ap.add_argument("--no-ranker", action="store_true")
    ap.add_argument("--no-keywords", action="store_true", help="skip the keyword gate (staged judge: a cheap model screens instead)")
    a = ap.parse_args()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=a.days)).strftime("%Y-%m-%dT%H:%M:%S")
    ex_a = {l.strip().lower() for l in open(a.exclude_authors, encoding="utf-8")} if a.exclude_authors and os.path.exists(a.exclude_authors) else set()
    ex_i = {l.strip() for l in open(a.exclude_ids, encoding="utf-8")} if a.exclude_ids and os.path.exists(a.exclude_ids) else set()
    posts, seen = [], set()
    for line in open(a.inp, encoding="utf-8"):
        p = json.loads(line)
        key = (p["id"], p.get("ticker_hint"))
        if key not in seen:
            seen.add(key); posts.append(p)
    stats = {"collected": len(posts), "drops": {}}
    def stage(name, fn):
        nonlocal posts
        keep = [p for p in posts if fn(p)]
        stats["drops"][name] = len(posts) - len(keep); stats[name] = len(keep); posts = keep
    stage("window", lambda p: p["date"][:19] >= cutoff)
    stage("length", lambda p: len(p["text"]) >= 70)
    stage("followers", lambda p: (p.get("followers") or 0) < 10000)
    stage("keywords", lambda p: a.no_keywords or bool(MG.search(p["text"])) and bool(OWN.search(p["text"]) or CONC.search(p["text"])))
    stage("novelty", lambda p: (p.get("author") or "").lower() not in ex_a and p["id"] not in ex_i)
    per, kept = {}, []
    for p in sorted(posts, key=lambda p: p["date"], reverse=True):
        # G1: a person is an author on one site; a missing or deleted author is a distinct unknown person per post (it used to be one
        # shared key "", so every [deleted] post after the second was dropped, and the same handle on two sites counted as one person)
        a_ = (p.get("author") or "").strip().lower()
        k = (p.get("venue") or "") + ":" + a_ if a_ and a_ not in ("[deleted]", "[removed]") else "id:" + p["id"]
        if per.get(k, 0) < a.max_per_author:
            per[k] = per.get(k, 0) + 1; kept.append(p)
    stats["drops"]["author_cap"] = len(posts) - len(kept); posts = kept; stats["author_cap"] = len(posts)
    if posts and not a.no_ranker and (a.keep_frac < 1.0 or len(posts) > a.max_judge):
        try:
            sc = rank_scores(posts)
            for p, s in zip(posts, sc):
                p["rank"] = float(s)
            posts.sort(key=lambda p: -p["rank"])
            n = max(1, int(len(posts) * a.keep_frac))
            n = min(n, a.max_judge)
            stats["drops"]["ranker"] = len(posts) - n; posts = posts[:n]
        except Exception as e:  # scikit-learn missing or model unreadable: skip the ranker, say so
            stats["ranker_error"] = f"{type(e).__name__}: {e}"
            posts = posts[: a.max_judge]
    stats["ranker"] = len(posts)
    stats["shortlist"] = len(posts)
    with open(a.out, "w", encoding="utf-8") as f:
        for p in posts:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    json.dump(stats, open(a.stats, "w"), indent=1)
    print(json.dumps({k: v for k, v in stats.items() if k != "drops"}))


if __name__ == "__main__":
    main()
