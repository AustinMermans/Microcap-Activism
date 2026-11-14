"""Staged judge plumbing: cut tier 1 after the cheap tier, build the tier-2 grader chunks, apply the grader, and report stage counts.
Search (collection, free screen, tier-0 chunks) is search.py.

Three tiers (C1):  tier 0 leads-prejudge (haiku, ~600/agent) -> tier1 cut -> tier 1 leads-judge (J2, haiku, ~150/agent)
                   -> grade (build) -> tier 2 leads-grade (G1, Opus) on the judge's keeps -> apply-grade -> run_round.py finish

  tier1   python staged.py tier1 --round DIR [--chunk-size 150] [--trim 0] [--force]   (V2: judge chunks of about 150 posts; V3: the judge
          reads the full post, --trim 0, while tier 0 read at most 500 characters; both averages go to stages/tier0.json)
          After the cheap tier (leads-prejudge, haiku) wrote DIR/chunks/verdict_<k>.json for every chunk: moves DIR/chunks to DIR/chunks_t0
          (kept for the cost/recall report) and cuts the tier-0 keeps into tier-1 chunks (<= 200 posts) in DIR/chunks, where run_round.py finish
          merges the final leads-judge verdicts. Prints {chunks, chunk_dir, tier0_read, tier0_kept}. Safe to re-run.
          The snowball round is DIR/expand; pass it as --round. If DIR's own tier-1 cut is already done and DIR/expand holds a complete,
          uncut tier-0 pass, the command cuts DIR/expand instead (so a harness that always passes the base round still works).
  grade   python staged.py grade --round DIR [--chunk-size 150] [--trim 0 (full post)] [--force]
          After tier 1 wrote DIR/chunks/verdict_<k>.json for every tier-1 chunk: builds the grader's chunks in DIR/grade from the judge's
          keeps, each {i, ticker, company, text, quote} (the post with the judge's quote), plus chunk_<g>_full.jsonl (the record, its
          tier-1 chunk and index). Prints {chunks, chunk_dir, tier: 2, graded_input}. Refuses if a tier-1 verdict is missing.
          Like tier1, when DIR's grade is built and DIR/expand has a complete, ungraded tier-1 pass, it builds DIR/expand/grade instead.
          V7: first runs the lazy-judge check (below); if it flags a chunk, grade builds nothing, prints {"rejudge": [k, ...], ...} and
          exits 3: re-run one fresh leads-judge agent on each flagged chunk, then run grade again (each chunk is re-judged once).
  check   python staged.py check --round DIR [--dry]
          V7 lazy-judge check alone (grade runs it itself): per judge chunk the keep rate and mean ranker score (posts the prefilter did
          not score are scored with the same free ranker); a chunk of >= 60 posts with mean score above the loop median that kept 0 is
          flagged once: verdict_<k>.json -> lazy_verdict_<k>.json. Writes DIR/stages/judge_check.json. --dry reports without marking.
  apply-grade  python staged.py apply-grade --round DIR [--exact]
          After leads-grade wrote DIR/grade/verdict_<g>.json ({"n": N, "items": [{"i", "keep", "why"}]}, one item per post; graded_<g>.json
          is accepted too) for every grader chunk: checks n and indices, writes DIR/grade/removed.json (the judge keeps the grader removed,
          with why) and DIR/stages/grade.json, prints {graded, kept, removed}. run_round.py finish drops those keeps from judged.jsonl before
          the gates (it calls this itself when the file is missing or stale). Auto-detects DIR/expand like grade; --exact turns that off.
  report  python staged.py report --round DIR
          After finish: counts by keyword-gate status at each stage (shortlist, tier-0 keeps, tier-1 keeps, delivered leads). Writes
          DIR/stages/staged_report.json and prints it. "delivered_kw_false" are good leads the old keyword gate would have dropped.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(SK, "leads-collect", "scripts"))
sys.path.insert(0, os.path.join(SK, "leads-judge", "scripts"))
from keywords import MG, OWN, CONC  # noqa: E402
import chunks as judge_chunks  # noqa: E402

ENV = {**os.environ, "PYTHONWARNINGS": "ignore", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def run(script, *args):
    r = subprocess.run([sys.executable, os.path.join(SK, script), *map(str, args)], capture_output=True, text=True, env=ENV)
    if r.returncode:
        raise SystemExit(f"{script} failed: {(r.stderr or r.stdout)[-600:]}")
    return (r.stdout or "").strip()


def kw(text):
    return bool(MG.search(text)) and bool(OWN.search(text) or CONC.search(text))


def even_size(n, cap):
    if n <= cap:
        return max(1, n)
    parts = -(-n // cap)
    return -(-n // parts)


def tier0_complete(d):
    ks = [m.group(1) for f in os.listdir(d) for m in [re.fullmatch(r"chunk_(\d+)\.json", f)] if m] if os.path.isdir(d) else []
    return os.path.isdir(d) and all(os.path.exists(os.path.join(d, f"verdict_{k}.json")) for k in ks)


def tier1(a):
    R = os.path.abspath(a.round)
    E = os.path.join(R, "expand")
    base_cut = os.path.exists(os.path.join(R, "chunks_t0", ".tier0_done"))
    if base_cut and not os.path.exists(os.path.join(E, "chunks_t0", ".tier0_done")) and tier0_complete(os.path.join(E, "chunks")):
        R = E      # the base round is past tier 1; the snowball round is waiting for its cut
    cur, t0 = os.path.join(R, "chunks"), os.path.join(R, "chunks_t0")
    if os.path.exists(os.path.join(t0, ".tier0_done")):
        src = t0                                   # re-run: tier-0 files already moved aside
        if glob.glob(os.path.join(cur, "verdict_*.json")) and not a.force:
            raise SystemExit("tier-1 verdicts already exist in chunks/; re-cutting would delete them (pass --force to re-cut anyway)")
    else:
        src = cur
    ks = sorted(int(m.group(1)) for f in os.listdir(src) for m in [re.fullmatch(r"chunk_(\d+)\.json", f)] if m)
    missing, keeps, read = [], [], 0
    for k in ks:
        full = [json.loads(l) for l in open(os.path.join(src, f"chunk_{k}_full.jsonl"), encoding="utf-8")]
        vf = os.path.join(src, f"verdict_{k}.json")
        if not os.path.exists(vf):
            missing.append(k); continue
        v = json.load(open(vf, encoding="utf-8"))
        if v.get("n") != len(full):
            raise SystemExit(f"tier-0 chunk {k}: verdict n={v.get('n')} but the chunk has {len(full)} posts; re-run that prejudge agent")
        read += len(full)
        seen = set()
        for x in v.get("keeps", []):
            i = int(x["i"] if isinstance(x, dict) else x)       # M5 terse prejudge writes bare indices; older verdicts use {i, quote, why}
            if 0 <= i < len(full) and i not in seen:
                seen.add(i); keeps.append({**full[i], "t0": {"chunk": k, "i": i}})
    if missing:
        raise SystemExit(f"tier-0 verdicts missing for chunks {missing}; run leads-prejudge on them first")
    if src == cur:
        if os.path.exists(t0):
            shutil.rmtree(t0)
        os.replace(cur, t0)
        open(os.path.join(t0, ".tier0_done"), "w").close()
    if os.path.exists(cur):
        shutil.rmtree(cur)
    os.makedirs(cur)
    sl = os.path.join(R, "shortlist_t1.jsonl")
    with open(sl, "w", encoding="utf-8") as f:
        for r in keeps:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if keeps:
        run("leads-judge/scripts/chunks.py", "split", "--in", sl, "--outdir", cur, "--size", even_size(len(keeps), a.chunk_size), "--trim", a.trim)
    chunks = len([f for f in os.listdir(cur) if re.fullmatch(r"chunk_\d+\.json", f)])
    st = {"tier0_chunks": len(ks), "tier0_read": read, "tier0_kept": len(keeps), "tier0_kept_kw_true": sum(1 for r in keeps if r.get("kw")),
          "tier1_chunks": chunks, "tier0_avg_chars": judge_chunks.avg_chars(src if src != cur else os.path.join(R, "chunks_t0"))["avg_chars_read"],
          "tier1_trim": a.trim, "tier1_avg_chars": judge_chunks.avg_chars(cur)["avg_chars_read"]}
    os.makedirs(os.path.join(R, "stages"), exist_ok=True)
    json.dump(st, open(os.path.join(R, "stages", "tier0.json"), "w"), indent=1)
    print(json.dumps({"chunks": chunks, "chunk_dir": cur, "tier": 1, "tier0_read": read, "tier0_kept": len(keeps),
                      "tier0_avg_chars": st["tier0_avg_chars"], "tier1_avg_chars": st["tier1_avg_chars"],
                      "round": R, "mode": "subagents", "note": "tier 1: one leads-judge subagent (haiku) per chunk, then staged.py grade --round " + R}))


def tier1_complete(R):
    """DIR's tier-1 pass is done: tier 0 was cut and every tier-1 chunk has a verdict."""
    return os.path.exists(os.path.join(R, "chunks_t0", ".tier0_done")) and tier0_complete(os.path.join(R, "chunks"))


LAZY_MIN_POSTS = 60


def lazy_check(R, mark=True):
    """V7 lazy-judge check on R/chunks (tier-1 verdicts). For each judge chunk: keep rate and mean ranker score (rank_score from the
    prefilter; posts exempt from the ranker are scored here with the same free model, so a chunk of exempt posts is judged fairly).
    A chunk of >= 60 posts whose mean score is above the loop median and that kept 0 is flagged for ONE re-judge: its verdict is moved
    to lazy_verdict_<k>.json (kept for the record) and its judge_<k>.state.json removed, so the chunk needs a fresh judge. A chunk is
    flagged at most once per round (R/stages/judge_check.json lists rejudged chunks); after its re-judge its new verdict stands.
    Returns the summary written to R/stages/judge_check.json."""
    cd = os.path.join(R, "chunks")
    ks = sorted(int(m.group(1)) for f in os.listdir(cd) for m in [re.fullmatch(r"chunk_(\d+)\.json", f)] if m)
    sp = os.path.join(R, "stages", "judge_check.json")
    prev = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    rejudged = set(prev.get("rejudged", []))
    full = {k: [json.loads(l) for l in open(os.path.join(cd, f"chunk_{k}_full.jsonl"), encoding="utf-8") if l.strip()] for k in ks}
    need = [(k, j) for k in ks for j, r in enumerate(full[k]) if not isinstance(r.get("rank_score"), (int, float))]
    scored_by = "prefilter rank_score"
    if need:
        try:
            import ranker
            sc = ranker.score([full[k][j].get("text") or "" for k, j in need])
            for (k, j), s in zip(need, sc):
                full[k][j] = {**full[k][j], "rank_score": float(s)}
            scored_by += f" + ranker.py for {len(need)} unscored posts"
        except Exception as e:     # no model: use only the posts the prefilter scored
            scored_by += f" only ({len(need)} unscored posts left out: {type(e).__name__})"
    allsc = sorted(r["rank_score"] for k in ks for r in full[k] if isinstance(r.get("rank_score"), (int, float)))
    median = (allsc[len(allsc) // 2] if len(allsc) % 2 else (allsc[len(allsc) // 2 - 1] + allsc[len(allsc) // 2]) / 2) if allsc else None
    rows, flag = [], []
    for k in ks:
        vf = os.path.join(cd, f"verdict_{k}.json")
        sc = [r["rank_score"] for r in full[k] if isinstance(r.get("rank_score"), (int, float))]
        mean = sum(sc) / len(sc) if sc else None
        kept = len(json.load(open(vf, encoding="utf-8")).get("keeps", [])) if os.path.exists(vf) else None
        n = len(full[k])
        row = {"chunk": k, "n": n, "kept": kept, "keep_rate": round(kept / n, 3) if kept is not None and n else None,
               "mean_rank_score": round(mean, 4) if mean is not None else None}
        if kept == 0 and n >= LAZY_MIN_POSTS and mean is not None and median is not None and mean > median:
            if k in rejudged:
                row["note"] = "kept 0 again after its one re-judge; accepted"
            else:
                row["flag"] = "lazy"; flag.append(k)
        rows.append(row)
    if mark:
        for k in flag:
            os.replace(os.path.join(cd, f"verdict_{k}.json"), os.path.join(cd, f"lazy_verdict_{k}.json"))
            st = os.path.join(cd, f"judge_{k}.state.json")
            if os.path.exists(st):
                os.remove(st)
            rejudged.add(k)
    out = {"loop_median_rank_score": round(median, 4) if median is not None else None, "min_posts": LAZY_MIN_POSTS, "scored_by": scored_by,
           "chunks": rows, "rejudge": flag, "rejudged": sorted(rejudged)}
    os.makedirs(os.path.join(R, "stages"), exist_ok=True)
    json.dump(out, open(sp, "w"), indent=1)
    return out


def tier1_round(a):
    R = os.path.abspath(a.round)
    E = os.path.join(R, "expand")
    if os.path.exists(os.path.join(R, "grade", ".built")) and not os.path.exists(os.path.join(E, "grade", ".built")) and tier1_complete(E):
        R = E      # the base round is graded; the snowball round is waiting for its grader chunks
    return R


def check_cmd(a):
    R = tier1_round(a)
    if not os.path.exists(os.path.join(R, "chunks_t0", ".tier0_done")):
        raise SystemExit("tier 1 has not been cut yet (run staged.py tier1 first)")
    out = lazy_check(R, mark=not a.dry)
    print(json.dumps({"round": R, "rejudge": out["rejudge"], "loop_median_rank_score": out["loop_median_rank_score"],
                      "chunks": [{k: r[k] for k in ("chunk", "n", "kept", "mean_rank_score") if k in r} | ({"flag": r["flag"]} if "flag" in r else {})
                                 for r in out["chunks"]],
                      **({"note": "re-run ONE fresh leads-judge agent on each chunk in rejudge (same prompt), then staged.py grade again"} if out["rejudge"] else {})}))


def grade(a):
    R = tier1_round(a)
    cd, gd = os.path.join(R, "chunks"), os.path.join(R, "grade")
    if not os.path.exists(os.path.join(R, "chunks_t0", ".tier0_done")):
        raise SystemExit("tier 1 has not been cut yet (run staged.py tier1 first)")
    ks = sorted(int(m.group(1)) for f in os.listdir(cd) for m in [re.fullmatch(r"chunk_(\d+)\.json", f)] if m)
    missing = [k for k in ks if not os.path.exists(os.path.join(cd, f"verdict_{k}.json"))]
    if missing:
        raise SystemExit(f"tier-1 verdicts missing for chunks {missing}; run leads-judge on them first")
    if not a.no_check:
        lz = lazy_check(R)
        if lz["rejudge"]:
            print(json.dumps({"rejudge": lz["rejudge"], "round": R, "chunk_dir": cd, "loop_median_rank_score": lz["loop_median_rank_score"],
                              "flagged": [r for r in lz["chunks"] if r.get("flag")],
                              "note": "lazy judge suspected (kept 0 of 60+ posts that rank above the loop median). Re-run ONE fresh leads-judge "
                                      "agent on each chunk in rejudge (same prompt and model), then run staged.py grade again. Each chunk is re-judged once."}))
            raise SystemExit(3)
    if os.path.isdir(gd) and grade_verdicts(gd) and not a.force:
        raise SystemExit("grader verdicts already exist in grade/; rebuilding would delete them (pass --force to rebuild anyway)")
    keeps, read = [], 0
    for k in ks:
        full = [json.loads(l) for l in open(os.path.join(cd, f"chunk_{k}_full.jsonl"), encoding="utf-8")]
        v = json.load(open(os.path.join(cd, f"verdict_{k}.json"), encoding="utf-8"))
        if v.get("n") != len(full):
            raise SystemExit(f"tier-1 chunk {k}: verdict n={v.get('n')} but the chunk has {len(full)} posts; re-run that judge agent")
        read += len(full)
        seen = set()
        for x in v.get("keeps", []):
            i = int(x["i"])
            if not 0 <= i < len(full) or i in seen:
                raise SystemExit(f"tier-1 chunk {k}: keep index {i} is out of range or repeated")
            seen.add(i)
            keeps.append((full[i], x.get("quote") or "", {"chunk": k, "i": i}))
    shutil.rmtree(gd, ignore_errors=True)
    os.makedirs(gd)
    n = len(keeps)
    size = even_size(n, a.chunk_size) if n else 1
    for g in range(0, n, size):
        part = keeps[g:g + size]
        gk = g // size
        json.dump([{"i": i, "ticker": r["ticker_hint"], "company": r.get("name_hint"), "text": (r.get("text") or "")[:a.trim] if a.trim > 0 else (r.get("text") or ""), "quote": q}
                   for i, (r, q, _) in enumerate(part)], open(os.path.join(gd, f"chunk_{gk}.json"), "w", encoding="utf-8"), ensure_ascii=False)
        with open(os.path.join(gd, f"chunk_{gk}_full.jsonl"), "w", encoding="utf-8") as f:
            for r, q, loc in part:
                f.write(json.dumps({"id": r["id"], "ticker_hint": r["ticker_hint"], "venue": r.get("venue"), "quote": q, "t1": loc}, ensure_ascii=False) + "\n")
    open(os.path.join(gd, ".built"), "w").close()
    chunks = len([f for f in os.listdir(gd) if re.fullmatch(r"chunk_\d+\.json", f)])
    print(json.dumps({"chunks": chunks, "chunk_dir": gd, "tier": 2, "tier1_read": read, "graded_input": n, "round": R,
                      "note": "tier 2: leads-grade (strong model) on each chunk writes verdict_<g>.json; then staged.py apply-grade --round " + R}))


def grade_verdicts(gd):
    out = {}
    for f in os.listdir(gd):
        m = re.fullmatch(r"(?:verdict|graded)_(\d+)\.json", f)
        if m:
            out.setdefault(int(m.group(1)), os.path.join(gd, f))
    return out


def apply_grade(R):
    """Validate the grader's verdicts for R/grade and write R/grade/removed.json + R/stages/grade.json. Returns the summary."""
    gd = os.path.join(R, "grade")
    ks = sorted(int(m.group(1)) for f in os.listdir(gd) for m in [re.fullmatch(r"chunk_(\d+)\.json", f)] if m)
    vf = grade_verdicts(gd)
    missing = [k for k in ks if k not in vf]
    if missing:
        raise SystemExit(f"grader verdicts missing for grade chunks {missing}; run leads-grade on them first")
    removed, graded, kept = [], 0, 0
    for k in ks:
        full = [json.loads(l) for l in open(os.path.join(gd, f"chunk_{k}_full.jsonl"), encoding="utf-8")]
        v = json.load(open(vf[k], encoding="utf-8"))
        items = v.get("items")
        if v.get("n") != len(full) or not isinstance(items, list):
            raise SystemExit(f"grade chunk {k}: verdict n={v.get('n')} but the chunk has {len(full)} posts (or no items); re-run that grader agent")
        by_i = {}
        for x in items:
            i = int(x["i"])
            if not 0 <= i < len(full) or i in by_i:
                raise SystemExit(f"grade chunk {k}: item index {i} is out of range or repeated")
            by_i[i] = x
        if len(by_i) != len(full):
            raise SystemExit(f"grade chunk {k}: {len(full) - len(by_i)} posts have no item; the grader must write one item per post")
        for i, r in enumerate(full):
            graded += 1
            keep = by_i[i].get("keep")
            if keep is False or str(keep).lower() == "false":
                removed.append({"id": r["id"], "ticker_hint": r["ticker_hint"], "venue": r.get("venue"), "why": by_i[i].get("why"), "t1": r.get("t1")})
            else:
                kept += 1
    json.dump(removed, open(os.path.join(gd, "removed.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    st = {"graded": graded, "kept": kept, "removed": len(removed), "chunks": len(ks)}
    os.makedirs(os.path.join(R, "stages"), exist_ok=True)
    json.dump(st, open(os.path.join(R, "stages", "grade.json"), "w"), indent=1)
    return st


def apply_grade_cmd(a):
    R = os.path.abspath(a.round)
    E = os.path.join(R, "expand")
    if not a.exact and os.path.exists(os.path.join(R, "grade", "removed.json")) and os.path.exists(os.path.join(E, "grade", ".built")) \
            and not os.path.exists(os.path.join(E, "grade", "removed.json")):
        R = E
    if not os.path.exists(os.path.join(R, "grade", ".built")):
        raise SystemExit("no grader chunks (run staged.py grade first)")
    print(json.dumps({**apply_grade(R), "round": R, "note": "run_round.py finish drops the removed keeps before the gates"}))


def report(a):
    R = os.path.abspath(a.round)
    def cnt(path, key=lambda r: r.get("kw")):
        if not os.path.exists(path):
            return None
        rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
        return {"n": len(rows), "kw_true": sum(1 for r in rows if key(r)), "kw_false": sum(1 for r in rows if not key(r))}
    sl = cnt(os.path.join(R, "shortlist.jsonl"))
    t0 = cnt(os.path.join(R, "shortlist_t1.jsonl"))
    t1 = cnt(os.path.join(R, "judged.jsonl"))
    kwmap = {}
    if os.path.exists(os.path.join(R, "shortlist.jsonl")):
        for l in open(os.path.join(R, "shortlist.jsonl"), encoding="utf-8"):
            r = json.loads(l); kwmap[r["id"]] = r.get("kw")
    leads = json.load(open(os.path.join(R, "leads.json"), encoding="utf-8")) if os.path.exists(os.path.join(R, "leads.json")) else []
    out = {"shortlist": sl, "tier0_keeps": t0, "tier1_keeps": t1, "delivered": len(leads),
           "delivered_kw_true": sum(1 for l in leads if kwmap.get(l["id"])), "delivered_kw_false": sum(1 for l in leads if kwmap.get(l["id"]) is False),
           "delivered_kw_false_ids": [l["id"] for l in leads if kwmap.get(l["id"]) is False][:200]}
    os.makedirs(os.path.join(R, "stages"), exist_ok=True)
    json.dump(out, open(os.path.join(R, "stages", "staged_report.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "delivered_kw_false_ids"}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("tier1"); t.add_argument("--round", required=True); t.add_argument("--chunk-size", type=int, default=200); t.add_argument("--force", action="store_true")
    t.add_argument("--trim", type=int, default=0, help="V3: characters per post for the judge; 0 = the full post (tier 0 reads 500)")
    g = sp.add_parser("grade"); g.add_argument("--round", required=True); g.add_argument("--chunk-size", type=int, default=150)
    g.add_argument("--trim", type=int, default=0, help="V3: 0 = the full post"); g.add_argument("--force", action="store_true")
    g.add_argument("--no-check", action="store_true", help="V7: skip the lazy-judge check (not for normal runs)")
    c = sp.add_parser("check"); c.add_argument("--round", required=True); c.add_argument("--dry", action="store_true", help="report only; do not mark chunks")
    x = sp.add_parser("apply-grade"); x.add_argument("--round", required=True); x.add_argument("--exact", action="store_true")
    r = sp.add_parser("report"); r.add_argument("--round", required=True)
    a = ap.parse_args()
    {"tier1": tier1, "grade": grade, "check": check_cmd, "apply-grade": apply_grade_cmd, "report": report}[a.cmd](a)
