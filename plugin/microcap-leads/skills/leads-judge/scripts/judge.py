"""Judge helper (V7): print a tier-1 chunk compactly in slices, and write the verdict from terse keep lines (the script fills the fields
the verify step reads and checks every quote is verbatim). The judge only reads and decides; this script does all file handling.

  python judge.py show  --chunk DIR/chunk_<k>.json --from A --to B
        one line per post, at most 100 posts:  i|TICKER|text   (full post, whitespace collapsed, links shown as <url>)
        and at most about 26,000 characters (the Bash tool cuts output near 30,000); a slice cut short says so in its first line and
        names the range to write and where the next show starts. Records the range as shown in DIR/judge_<k>.state.json;
        --from 0 starts a fresh pass (earlier shown/decided ranges of that chunk are forgotten; the old verdict stays until the new
        pass is done).
  python judge.py write --chunk DIR/chunk_<k>.json --from A --to B [--keep 'i:owner_score:crit_score:quote' ...]
        or the keep lines on stdin, one per line (use a quoted heredoc so apostrophes and $ survive):
            python judge.py write --chunk P --from 0 --to 100 <<'EOF'
            7:5:4:I'm long and they diluted us again
            EOF
        decides posts A..B-1: every listed i must lie in that range; posts in the range not listed are dropped. Each quote must be a
        verbatim piece of the post (8 to 200 characters; only whitespace, Unicode-form, curly-quote and dash differences tolerated, as
        in the gates); if any line fails, nothing is written and the reason is printed. Writing a range again replaces it.
        When every post of the chunk has been shown and decided, writes DIR/verdict_<k>.json in the existing format
        {"n", "keeps": [{i, quote, ownership, complaint, tags, companies, sold, why, owner_score, crit_score}]}.
        Prints one line: {"n", "decided", "kept", "done"} (and "todo" ranges while not done).
Defaults filled per keep: ownership from owner_score (5 explicit, 4 implied, else weak), complaint "specific", companies 1, sold "no",
tags from keywords in the quote and post (else "other"), why "" (terse; the grader re-reads every keep).
"""
import argparse, html, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "leads-verify", "scripts"))
from gates import normalize  # noqa: E402  (the same normalization gate 3 uses)

URL = re.compile(r"(https?://|www\.)\S+", re.I)
MAX_SLICE = 100
MAX_CHARS = 26000      # one show call stays under the Bash tool's ~30,000-character output cut
TAGS = [
    ("dilution", r"dilut|offering|\batm\b|reverse split|\br/?s\b|warrants?|share count|authori[sz]ed shares"),
    ("pay", r"salar|bonus|compensation|\bpay(s|ing)? (him|her|them|themselves)|option grant|stock award|perks?"),
    ("insider_selling", r"insiders? (sell|sold|dump)|(sell|sold|dump)(ing)? (their|his|her) shares|form 4"),
    ("related_party", r"related.party|self.dealing|family|brother|wife|friends? (company|firm)"),
    ("broken_promise", r"promis|guidance|deadline|delay|missed|never deliver|still waiting"),
    ("misleading", r"mislead|\blie[sd]?\b|lying|false|pump|hype|deceiv"),
    ("silence", r"silen|no update|no communication|transparen|never respond|ignor|won'?t answer|no news"),
    ("misuse_of_funds", r"wast|burn(ing)? (cash|money)|misuse|squander|spent"),
    ("governance", r"\bboard\b|\bvote\b|proxy|entrench|directors?|annual meeting|replace"),
]


def load(path):
    return json.load(open(path, encoding="utf-8"))


def chunk_k(path):
    m = re.fullmatch(r"chunk_(\d+)\.json", os.path.basename(path))
    if not m:
        raise SystemExit("--chunk must be a chunk_<k>.json file")
    return m.group(1)


def state_path(path):
    return os.path.join(os.path.dirname(os.path.abspath(path)), f"judge_{chunk_k(path)}.state.json")


def load_state(path):
    sp = state_path(path)
    return json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {"shown": [], "decided": {}}


def save_state(path, st):
    json.dump(st, open(state_path(path), "w", encoding="utf-8"), ensure_ascii=False)


def full_texts(path, rows):
    """The untrimmed post per index (chunk_<k>_full.jsonl), falling back to the chunk's own text."""
    fp = os.path.join(os.path.dirname(os.path.abspath(path)), f"chunk_{chunk_k(path)}_full.jsonl")
    if os.path.exists(fp):
        full = [json.loads(l) for l in open(fp, encoding="utf-8") if l.strip()]
        if len(full) == len(rows):
            return [r.get("text") or "" for r in full]
    return [r.get("text") or "" for r in rows]


def bounds(a, n):
    start, to = max(0, a.start), min(n, a.to)
    if to <= start:
        raise SystemExit(f"empty range {a.start}..{a.to} (the chunk has {n} posts, 0..{n - 1})")
    if to - start > MAX_SLICE:
        raise SystemExit(f"at most {MAX_SLICE} posts per slice; use --from {start} --to {start + MAX_SLICE}")
    return start, to


def covered(ranges, n):
    seen = [False] * n
    for s, t in ranges:
        for i in range(max(0, s), min(n, t)):
            seen[i] = True
    todo, i = [], 0
    while i < n:
        if not seen[i]:
            j = i
            while j < n and not seen[j]:
                j += 1
            todo.append(f"{i}-{j}")
            i = j
        else:
            i += 1
    return todo


def show(a):
    rows = load(a.chunk)
    s, t = bounds(a, len(rows))
    lines, size, end = [], 0, s
    for r in rows[s:t]:
        line = f"{r['i']}|{r.get('ticker')}|{' '.join(URL.sub('<url>', r.get('text') or '').split())}"
        if lines and size + len(line) + 1 > MAX_CHARS:
            break            # the Bash tool cuts output near 30,000 characters; stop cleanly instead of losing posts
        lines.append(line); size += len(line) + 1; end += 1
    head = f"# chunk {chunk_k(a.chunk)}: posts {s}-{end - 1} of {len(rows)}"
    if end < t:
        head += f" (output cap: this slice ends at {end - 1}; decide posts {s}-{end - 1} with write --from {s} --to {end}, then show --from {end})"
    # show --from 0 starts a fresh pass (a re-judge or a redo must not inherit the earlier agent's decisions)
    st = {"shown": [], "decided": {}} if s == 0 else load_state(a.chunk)
    st["shown"].append([s, end])
    save_state(a.chunk, st)
    sys.stdout.write("\n".join([head] + lines) + "\n")


def tags_for(text):
    t = text.lower()
    return [name for name, rx in TAGS if re.search(rx, t)] or ["other"]


def parse_keep(line, s, t, texts):
    parts = line.split(":", 3)
    if len(parts) != 4:
        return None, f"'{line[:60]}': expected i:owner_score:crit_score:quote"
    try:
        i, o, c = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None, f"'{line[:60]}': i, owner_score and crit_score must be integers"
    if not s <= i < t:
        return None, f"i={i}: outside this slice {s}..{t - 1}"
    if not (1 <= o <= 5 and 1 <= c <= 5):
        return None, f"i={i}: scores must be 1 to 5"
    q = parts[3].strip().strip('"').strip()
    nq = normalize(q)
    if not 8 <= len(nq) <= 200:
        return None, f"i={i}: quote must be 8 to 200 characters (got {len(nq)})"
    if nq not in normalize(texts[i]):
        # StockTwits text keeps HTML entities (&amp;, &gt;, &lt;): a quote copied with the plain character is stored in the post's own form
        esc = html.escape(q, quote=False)
        if esc != q and normalize(esc) in normalize(texts[i]):
            q, nq = esc, normalize(esc)
    if nq not in normalize(texts[i]):
        return None, f"i={i}: quote is not a verbatim piece of post {i}; copy the words exactly (no paraphrase, no joined pieces, no <url>)"
    return {"i": i, "quote": q, "ownership": {5: "explicit", 4: "implied"}.get(o, "weak"), "complaint": "specific",
            "tags": tags_for(q + " " + texts[i]), "companies": 1, "sold": "no", "why": "", "owner_score": o, "crit_score": c}, None


def write(a):
    rows = load(a.chunk)
    n = len(rows)
    s, t = bounds(a, n)
    lines = [x for x in a.keep if x.strip()]
    if not a.keep and not sys.stdin.isatty():
        lines += [l.rstrip("\r\n") for l in sys.stdin if l.strip()]
    texts = full_texts(a.chunk, rows)
    keeps, errors, seen = [], [], set()
    for line in lines:
        k, err = parse_keep(line.strip(), s, t, texts)
        if err:
            errors.append(err)
        elif k["i"] in seen:
            errors.append(f"i={k['i']}: listed twice")
        else:
            seen.add(k["i"]); keeps.append(k)
    if errors:
        print(json.dumps({"written": False, "errors": errors, "fix": "correct these lines and run the same write again (nothing was saved)"}))
        raise SystemExit(1)
    st = load_state(a.chunk)
    unshown = covered(st["shown"], n)
    unshown_here = [r for r in unshown if int(r.split("-")[0]) < t and int(r.split("-")[1]) > s]
    if unshown_here:
        print(json.dumps({"written": False, "errors": [f"posts {r} were never printed; show them before deciding" for r in unshown_here]}))
        raise SystemExit(1)
    st["decided"][f"{s}-{t}"] = keeps
    # a re-written range replaces any earlier decision that overlaps it
    for key in list(st["decided"]):
        ks, kt = map(int, key.split("-"))
        if key != f"{s}-{t}" and ks < t and kt > s:
            del st["decided"][key]
    save_state(a.chunk, st)
    ranges = [tuple(map(int, key.split("-"))) for key in st["decided"]]
    todo = covered(ranges, n)
    allk = sorted((k for v in st["decided"].values() for k in v), key=lambda k: k["i"])
    decided = n - sum(int(r.split("-")[1]) - int(r.split("-")[0]) for r in todo)
    out = {"n": n, "decided": decided, "kept": len(allk), "done": not todo}
    if todo:
        out["todo"] = todo
    else:
        vf = os.path.join(os.path.dirname(os.path.abspath(a.chunk)), f"verdict_{chunk_k(a.chunk)}.json")
        json.dump({"n": n, "keeps": allk}, open(vf, "w", encoding="utf-8"), ensure_ascii=False)
    print(json.dumps(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("show", "write"):
        p = sp.add_parser(name); p.add_argument("--chunk", required=True)
        p.add_argument("--from", dest="start", type=int, required=True); p.add_argument("--to", type=int, required=True)
        if name == "write":
            p.add_argument("--keep", action="append", default=[], help="i:owner_score:crit_score:quote (repeatable); or lines on stdin")
    a = ap.parse_args()
    show(a) if a.cmd == "show" else write(a)
