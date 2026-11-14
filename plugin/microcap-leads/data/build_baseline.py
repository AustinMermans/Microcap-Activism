"""Build baseline_labels.jsonl: the team's hand ratings (good/bad) plus the reason for each bad one, as read from the posts.
Run once from the repo root: python plugin/microcap-leads/data/build_baseline.py
Inputs: lead-ratings.csv (exported from the labeling page) and spike/leads-v0/leads.json (the post data). More labels can be appended with
leads-label's ingest_labels.py, which writes the same format."""
import csv, json, os, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
OUT = os.path.join(os.path.dirname(__file__), "baseline_labels.jsonl")
REASON = {  # reasons read from the 12 bad posts (see spike2/RATING_ANALYSIS.md); the last three have no rule
    "ZNB": "two companies: also discusses a crypto token the company holds",
    "DERM": "two companies: tags FBIO, FBIOP and DERM",
    "ACON": "two companies: discusses CERO as well",
    "ATOS": "author sold or moved on",
    "EDBL": "author sold or moved on",
    "BESS": "author may be a former holder ('I was a big bull')",
    "BMEA": "ownership not convincing: replies to someone else's argument, no personal stake shown",
    "TOON": "ownership not convincing: talks about shareholders in general",
    "JTAI": "ownership not convincing: 'this group', no personal stake shown",
    "AYTU": "unclear: holder, but mostly price and a reverse split",
    "AIM": "unclear: insult aimed at a person, little about management conduct",
    "ASBP": "unclear: rhetorical call to other holders",
}
leads = {d["url"]: d for d in json.load(open(os.path.join(ROOT, "spike", "leads-v0", "leads.json"), encoding="utf-8"))}
n = 0
with open(OUT, "w", encoding="utf-8") as f:
    for r in csv.DictReader(open(os.path.join(ROOT, "lead-ratings.csv"), encoding="utf-8")):
        d = leads[r["url"]]
        m = re.search(r"/message/(\d+)", r["url"])
        f.write(json.dumps({"id": "stocktwits:" + m.group(1), "venue": "stocktwits", "url": r["url"], "ticker": r["ticker"], "company": r["company"],
                            "text": r["text"], "label": r["rating"], "reason": REASON.get(r["ticker"], "") if r["rating"] == "bad" else "",
                            "judge_owner": d.get("owner"), "date": d.get("date"), "source": "hand label 2026-10-20"}, ensure_ascii=False) + "\n")
        n += 1
print(n, "baseline labels ->", OUT)
