"""Build the hand-labeling page: one self-contained HTML file with Good/Bad buttons, filters and CSV export.

  python build_page.py --out DIR --leads round1=path/leads.json [--leads round2=path/graded.json ...] [--baseline baseline_labels.jsonl]
Existing baseline labels are pre-filled, so only unlabeled leads need attention. A reviewer prediction (graded.json) is shown in the 'why' line.
Writes DIR/index.html and DIR/leads.json. Export from the page gives a CSV: feed it to ingest_labels.py.
"""
import argparse, json, os

HERE = os.path.dirname(os.path.abspath(__file__))


def convert(l, run):
    why = l.get("why") or ""
    if l.get("pred"):
        why = f"[reviewer: {l['pred']}{' - ' + l['pred_why'] if l.get('pred_why') else ''}] " + why
    return {"id": l["id"], "site": {"stocktwits": "StockTwits", "reddit_archive": "Reddit (archive)"}.get(l["venue"], l["venue"]), "ticker": l["ticker"], "company": l["company"],
            "cap": l["market_cap_usd"], "text": l["text"], "author": l["author"], "date": l["post_date"], "url": l["url"], "owner": l["ownership"],
            "concrete": 4 if l.get("complaint") == "specific" else 3, "tags": l.get("tags") or [], "why": why, "run": run,
            "flags": [f for f in (l.get("flags") or []) if f in ("two companies", "sold")], "ownership_note": "weak" if l["ownership"] == "weak" else ""}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True); ap.add_argument("--leads", action="append", required=True); ap.add_argument("--baseline", default="")
    a = ap.parse_args()
    data = []
    for spec in a.leads:
        run, path = spec.split("=", 1)
        data += [convert(l, run) for l in json.load(open(path, encoding="utf-8"))]
    pre = {}
    if a.baseline and os.path.exists(a.baseline):
        for line in open(a.baseline, encoding="utf-8"):
            b = json.loads(line); pre[b["id"]] = b["label"]
    os.makedirs(a.out, exist_ok=True)
    html = open(os.path.join(HERE, "..", "assets", "page_template.html"), encoding="utf-8").read()
    html = html.replace("/*DATA*/[]", json.dumps(data, ensure_ascii=True).replace("</", "<\\/")).replace("/*PRE*/{}", json.dumps(pre)).replace("microcap-leads-spike-v0", "microcap-leads-labels-v1")
    open(os.path.join(a.out, "index.html"), "w", encoding="utf-8").write(html)
    json.dump(data, open(os.path.join(a.out, "leads.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(data)} leads on the page, {sum(1 for d in data if d['id'] in pre)} already labeled -> {a.out}/index.html")


if __name__ == "__main__":
    main()
