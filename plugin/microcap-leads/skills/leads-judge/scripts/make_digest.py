"""Write references/baseline_digest.md from the hand labels: every bad example with its reason, and a spread of good ones, so judge agents see what the team accepts and rejects
without loading all labels. Rerun after labels are ingested.  usage: python make_digest.py --baseline baseline_labels.jsonl --out references/baseline_digest.md [--goods 14]"""
import argparse, json, random, re


def short(t, n):
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[:n].rstrip() + "..."


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--baseline", required=True); ap.add_argument("--out", required=True); ap.add_argument("--goods", type=int, default=14)
    a = ap.parse_args()
    rows = [json.loads(l) for l in open(a.baseline, encoding="utf-8")]
    good = [r for r in rows if r["label"] == "good"]; bad = [r for r in rows if r["label"] == "bad"]
    random.seed(3); good = random.sample(good, min(a.goods, len(good)))
    out = [f"# What the team accepted and rejected ({len(rows)} hand labels: {sum(1 for r in rows if r['label']=='good')} good, {len(bad)} bad)\n",
           "Read this once. It shows the pattern; it is not a list to match against. Lean toward including a post unless one of the explicit exclusions applies.\n",
           "## Rejected, with the reason read from each post\n"]
    for r in bad:
        out.append(f"- ({r['ticker']}) {r.get('reason') or 'no reason recorded'}\n  > {short(r['text'], 230)}")
    out.append("\n## Accepted (a sample; note how mild, general or indirect many of them are)\n")
    for r in good:
        out.append(f"- ({r['ticker']}, judge saw ownership as {r.get('judge_owner')}) > {short(r['text'], 200)}")
    open(a.out, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print(f"digest with {len(bad)} bad and {len(good)} good examples -> {a.out}")


if __name__ == "__main__":
    main()
