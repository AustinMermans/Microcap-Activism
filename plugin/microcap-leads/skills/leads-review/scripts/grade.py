"""Grade leads against the team's hand-labeled baseline. The baseline is not turned into a fixed rule: for each lead a reviewer sees the most similar
good and bad labeled posts (with the reasons given for the bad ones) and judges the new lead by analogy.

  python grade.py prep  --leads leads.json --baseline baseline_labels.jsonl --out review_in.json [--k-good 3] [--k-bad 2]
  python grade.py calibrate --baseline baseline_labels.jsonl --out review_in.json --key key.json [--n 60] [--seed 1]
        leave-one-out check of the reviewer itself: builds review input for labeled posts (the post itself excluded from its neighbours)
        and writes key.json with the true labels
  python grade.py merge --leads leads.json --verdict review_out.json --out graded.json
        verdict = {"n": N, "labels": [{"i": 0, "pred": "good"|"bad", "why": "..."}]}; writes each lead with its predicted label and prints quality
  python grade.py score --key key.json --verdict review_out.json
        accuracy of the reviewer on the calibration set: recall of bad, precision of bad, overall agreement
Needs scikit-learn (TF-IDF cosine similarity).
"""
import argparse, json, random, re
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


def clean(t):
    return re.sub(r"\s+", " ", re.sub(r"\$[A-Za-z.]{1,8}|@\w+|https?://\S+", " ", t)).strip()


def load(p):
    return [json.loads(l) for l in open(p, encoding="utf-8")]


def neighbours(queries, base, k_good, k_bad, exclude_self=False):
    tv = TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True).fit([clean(b["text"]) for b in base] + [clean(q) for q in queries])
    B = tv.transform([clean(b["text"]) for b in base]); Q = tv.transform([clean(q) for q in queries])
    S = cosine_similarity(Q, B)
    out = []
    for qi in range(len(queries)):
        order = S[qi].argsort()[::-1]
        if exclude_self:
            order = [j for j in order if S[qi][j] < 0.999]
        good = [base[j] for j in order if base[j]["label"] == "good"][:k_good]
        bad = [base[j] for j in order if base[j]["label"] == "bad"][:k_bad]
        out.append([{"label": b["label"], "reason": b.get("reason", ""), "text": b["text"][:170]} for b in good + bad])
    return out


def prep(a):
    leads = json.load(open(a.leads, encoding="utf-8")); base = load(a.baseline)
    nb = neighbours([l["text"] for l in leads], base, a.k_good, a.k_bad)
    json.dump([{"i": i, "ticker": l["ticker"], "text": l["text"][:450], "neighbors": nb[i]} for i, l in enumerate(leads)], open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"{len(leads)} leads prepared for the reviewer -> {a.out}")


def calibrate(a):
    base = load(a.baseline); random.seed(a.seed)
    bad = [b for b in base if b["label"] == "bad"]; good = [b for b in base if b["label"] == "good"]
    pick = bad + random.sample(good, max(0, a.n - len(bad)))
    random.shuffle(pick)
    nb = neighbours([p["text"] for p in pick], base, 3, 2, exclude_self=True)
    json.dump([{"i": i, "ticker": p["ticker"], "text": p["text"][:450], "neighbors": nb[i]} for i, p in enumerate(pick)], open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump([p["label"] for p in pick], open(a.key, "w"))
    print(f"{len(pick)} calibration posts ({len(bad)} bad) -> {a.out}")


def merge(a):
    leads = json.load(open(a.leads, encoding="utf-8")); v = json.load(open(a.verdict, encoding="utf-8"))
    if v["n"] != len(leads):
        raise SystemExit(f"reviewer read {v['n']} leads but there are {len(leads)}")
    by = {x["i"]: x for x in v["labels"]}
    for i, l in enumerate(leads):
        l["pred"] = by[i]["pred"]; l["pred_why"] = by[i].get("why", "")
    json.dump(leads, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    g = sum(1 for l in leads if l["pred"] == "good")
    print(json.dumps({"graded": len(leads), "predicted_good": g, "quality": round(g / len(leads), 3)}))


def score(a):
    key = json.load(open(a.key)); v = json.load(open(a.verdict, encoding="utf-8")); by = {x["i"]: x["pred"] for x in v["labels"]}
    tp = sum(1 for i, k in enumerate(key) if k == "bad" and by[i] == "bad"); fn = sum(1 for i, k in enumerate(key) if k == "bad" and by[i] == "good")
    fp = sum(1 for i, k in enumerate(key) if k == "good" and by[i] == "bad")
    agree = sum(1 for i, k in enumerate(key) if by[i] == k)
    print(json.dumps({"n": len(key), "agreement": round(agree / len(key), 3), "bad_recall": round(tp / max(1, tp + fn), 3), "bad_precision": round(tp / max(1, tp + fp), 3), "bad_caught": tp, "bad_missed": fn, "good_flagged_bad": fp}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("prep"); p.add_argument("--leads", required=True); p.add_argument("--baseline", required=True); p.add_argument("--out", required=True); p.add_argument("--k-good", type=int, default=3); p.add_argument("--k-bad", type=int, default=2)
    c = sp.add_parser("calibrate"); c.add_argument("--baseline", required=True); c.add_argument("--out", required=True); c.add_argument("--key", required=True); c.add_argument("--n", type=int, default=60); c.add_argument("--seed", type=int, default=1)
    m = sp.add_parser("merge"); m.add_argument("--leads", required=True); m.add_argument("--verdict", required=True); m.add_argument("--out", required=True)
    s = sp.add_parser("score"); s.add_argument("--key", required=True); s.add_argument("--verdict", required=True)
    a = ap.parse_args()
    {"prep": prep, "calibrate": calibrate, "merge": merge, "score": score}[a.cmd](a)
