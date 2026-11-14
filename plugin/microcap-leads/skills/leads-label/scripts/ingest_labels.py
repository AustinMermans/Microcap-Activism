"""Add hand labels from the page's CSV export to the baseline.

  python ingest_labels.py --csv lead-ratings.csv --leads DIR/leads.json --baseline baseline_labels.jsonl [--round NAME] [--reason-file reasons.json]
The CSV has a rating column (good, bad or empty), a url, and post text. Rows already in the baseline (by id) are updated, new ones are appended. Empty ratings are ignored.
--reason-file is an optional JSON {id: reason} for bad labels.
"""
import argparse, csv, json, os, re


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True); ap.add_argument("--leads", required=True); ap.add_argument("--baseline", required=True)
    ap.add_argument("--round", default="unspecified"); ap.add_argument("--reason-file", default="")
    a = ap.parse_args()
    leads = {l["url"]: l for l in json.load(open(a.leads, encoding="utf-8"))}
    reasons = json.load(open(a.reason_file, encoding="utf-8")) if a.reason_file else {}
    base = {}
    if os.path.exists(a.baseline):
        for line in open(a.baseline, encoding="utf-8"):
            b = json.loads(line); base[b["id"]] = b
    added = updated = 0
    for r in csv.DictReader(open(a.csv, encoding="utf-8")):
        if r.get("rating") not in ("good", "bad"):
            continue
        l = leads.get(r["url"])
        if not l:
            continue
        rec = {"id": l["id"], "venue": l["site"], "url": l["url"], "ticker": l["ticker"], "company": l["company"], "text": l["text"], "label": r["rating"],
               "reason": reasons.get(l["id"], base.get(l["id"], {}).get("reason", "")) if r["rating"] == "bad" else "", "judge_owner": l.get("owner"), "date": l.get("date"), "source": f"hand label, {a.round}"}
        if l["id"] in base: updated += 1
        else: added += 1
        base[l["id"]] = rec
    with open(a.baseline, "w", encoding="utf-8") as f:
        for b in base.values():
            f.write(json.dumps(b, ensure_ascii=False) + "\n")
    print(json.dumps({"added": added, "updated": updated, "baseline_size": len(base), "good": sum(1 for b in base.values() if b["label"] == "good"), "bad": sum(1 for b in base.values() if b["label"] == "bad")}))


if __name__ == "__main__":
    main()
