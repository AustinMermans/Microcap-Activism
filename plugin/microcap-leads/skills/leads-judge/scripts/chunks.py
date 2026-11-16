"""Split a shortlist into judge chunks, and merge judge outputs back. Keeps agents' work to reading and deciding.

  python chunks.py split --in shortlist.jsonl --outdir DIR [--size 230] [--trim 450]
      writes DIR/chunk_<k>.json (a list of {i, ticker, company, text}; text trimmed to --trim characters, --trim 0 = the full post) and DIR/chunk_<k>_full.jsonl (untrimmed records)
  python chunks.py merge --dir DIR --out judged.jsonl
      reads DIR/verdict_<k>.json written by the judge ({"n": N, "keeps": [{i, quote, owner_evidence, strength, sincerity, tier, companies, sold, tags, why}],
      "vetoed": {"V1": n, ...}})
      and writes one record per kept post: the full candidate plus the verdict. Checks n matches the chunk length.
Why 230: each judge agent costs about 50,000 tokens before it reads a post, so bigger chunks are cheaper per post; the Read tool truncates at about 51 KB,
so the judge reads each chunk in a few slices.
"""
import argparse, glob, json, os, re

# rubric v1 fields (leads-judge); ownership/complaint are the older names, still accepted
FIELDS = ("quote", "owner_evidence", "strength", "sincerity", "tier", "companies", "sold", "tags", "why", "ownership", "complaint",
          "owner_score", "crit_score")   # V2: 1-5 scores (leads-judge), carried to leads.json/csv and used for the final ranking


def split(a):
    os.makedirs(a.outdir, exist_ok=True)
    with open(a.inp, encoding="utf-8") as source:
        rows = [json.loads(l) for l in source]
    for k in range(0, len(rows), a.size):
        part = rows[k:k + a.size]
        n = k // a.size
        with open(os.path.join(a.outdir, f"chunk_{n}.json"), "w", encoding="utf-8") as chunk_file:
            json.dump([{"i": i, "ticker": r["ticker_hint"], "company": r.get("name_hint"), "text": r["text"][:a.trim] if a.trim > 0 else r["text"]} for i, r in enumerate(part)],
                      chunk_file, ensure_ascii=False)
        with open(os.path.join(a.outdir, f"chunk_{n}_full.jsonl"), "w", encoding="utf-8") as f:
            for r in part:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(rows)} posts -> {(len(rows) + a.size - 1) // a.size} chunks in {a.outdir}")


def avg_chars(d):
    """V3: average characters of text per post the model reads in DIR's chunk_<k>.json files (and the full posts' average)."""
    shown, full, n = 0, 0, 0
    for f in glob.glob(os.path.join(d, "chunk_*.json")):
        if not re.fullmatch(r"chunk_\d+\.json", os.path.basename(f)):
            continue
        for x in json.load(open(f, encoding="utf-8")):
            shown += len(x.get("text") or ""); n += 1
        k = os.path.basename(f)[6:-5]
        fp = os.path.join(d, f"chunk_{k}_full.jsonl")
        if os.path.exists(fp):
            full += sum(len(json.loads(l).get("text") or "") for l in open(fp, encoding="utf-8") if l.strip())
    return {"posts": n, "avg_chars_read": round(shown / n, 1) if n else 0.0, "avg_chars_full": round(full / n, 1) if n else 0.0}


def merge(a):
    out, read, vetoes = [], 0, {}
    for vf in sorted(glob.glob(os.path.join(a.dir, "verdict_*.json"))):
        k = os.path.basename(vf)[len("verdict_"):-len(".json")]
        full = [json.loads(l) for l in open(os.path.join(a.dir, f"chunk_{k}_full.jsonl"), encoding="utf-8")]
        v = json.load(open(vf, encoding="utf-8"))
        if v["n"] != len(full):
            raise SystemExit(f"chunk {k}: judge read {v['n']} posts but the chunk has {len(full)}")
        read += len(full)
        for vk, vn in (v.get("vetoed") or {}).items():
            vetoes[vk] = vetoes.get(vk, 0) + int(vn or 0)
        seen = set()
        for x in v["keeps"]:
            i = int(x["i"])
            if not 0 <= i < len(full) or i in seen:
                raise SystemExit(f"chunk {k}: keep index {i} is out of range or repeated")
            seen.add(i)
            out.append({**full[i], "judge": {kk: x.get(kk) for kk in FIELDS}})
    with open(a.out, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(json.dumps({"judged": read, "kept": len(out), **({"vetoed": vetoes} if vetoes else {})}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("split"); s.add_argument("--in", dest="inp", required=True); s.add_argument("--outdir", required=True)
    s.add_argument("--size", type=int, default=230); s.add_argument("--trim", type=int, default=450, help="characters of text per post; 0 = the full post")
    m = sp.add_parser("merge"); m.add_argument("--dir", required=True); m.add_argument("--out", required=True)
    a = ap.parse_args()
    split(a) if a.cmd == "split" else merge(a)
