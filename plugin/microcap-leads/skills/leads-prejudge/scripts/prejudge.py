"""Tier-0 helper: print a chunk compactly, and write the verdict from a list of kept indices (checks n and indices for you).

  python prejudge.py show  --chunk DIR/chunk_<k>.json [--from 0] [--to 150]
        one line per post: i|TICKER|text  (whitespace collapsed, links shown as <url>, text already trimmed by chunks.py)
  python prejudge.py write --chunk DIR/chunk_<k>.json --keep 3,17,42 [--keep 101,140]
        writes DIR/verdict_<k>.json = {"n": <chunk length>, "keeps": [3, 17, 42, ...]} and prints {n, kept}
"""
import argparse, json, os, re, sys

URL = re.compile(r"(https?://|www\.)\S+", re.I)


def load(path):
    return json.load(open(path, encoding="utf-8"))


def show(a):
    rows = load(a.chunk)
    out = []
    for r in rows[a.start:a.to]:
        t = " ".join(URL.sub("<url>", r.get("text") or "").split())
        out.append(f"{r['i']}|{r.get('ticker')}|{t}")
    sys.stdout.write("\n".join(out) + "\n")


def write(a):
    rows = load(a.chunk)
    n = len(rows)
    keeps = []
    for part in a.keep:
        for x in part.replace(" ", "").split(","):
            if x:
                i = int(x)
                if not 0 <= i < n:
                    raise SystemExit(f"index {i} is outside 0..{n - 1}")
                if i not in keeps:
                    keeps.append(i)
    m = re.fullmatch(r"chunk_(\d+)\.json", os.path.basename(a.chunk))
    if not m:
        raise SystemExit("--chunk must be a chunk_<k>.json file")
    vf = os.path.join(os.path.dirname(os.path.abspath(a.chunk)), f"verdict_{m.group(1)}.json")
    json.dump({"n": n, "keeps": sorted(keeps)}, open(vf, "w", encoding="utf-8"))
    print(json.dumps({"n": n, "kept": len(keeps)}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("show"); s.add_argument("--chunk", required=True); s.add_argument("--from", dest="start", type=int, default=0)
    s.add_argument("--to", type=int, default=10 ** 9)
    w = sp.add_parser("write"); w.add_argument("--chunk", required=True); w.add_argument("--keep", action="append", default=[])
    a = ap.parse_args()
    show(a) if a.cmd == "show" else write(a)
