"""Run the deterministic stages of a round in two calls, so the orchestrator spends its tokens on judging, not on plumbing.

  python run_round.py prep   --round DIR --slice 0/8 --venues stocktwits[,reddit_archive] --cache DIR [--cache-only]
                             [--exclude-authors f.txt] [--exclude-ids f.txt] [--days 90] [--max-judge 250] [--inline-max 200] [--pages 6] [--subs a,b]
      builds the universe slice, collects, prefilters (free), and cuts judge chunks. Prints one JSON line with the shortlist size and the mode:
        inline     (shortlist <= --inline-max) read the single chunk yourself and write verdict_0.json: an extra agent costs about 33,000 tokens before it reads a post
        subagents  split into chunks; run one judge subagent per chunk in parallel
  python run_round.py finish --round DIR [--target 100] [--cap-max 3e8] [--days 90] [--activism LIST] [--non-us LIST]
      merges the tier-1 verdicts, drops the keeps the tier-2 grader removed (C1: DIR/grade, see staged.py grade / apply-grade; the
      pre-grade list is kept as judged_pregrade.jsonl), applies the hard gates (leads-verify: cap, window, verbatim quote, company, no
      existing activist, U.S. headquarters; the activism and non-U.S. lists default to the plugin's snapshots in <plugin>/data), writes
      leads.json, stage statistics and metrics.json, and prints the result. If grader chunks were built but a grader verdict is missing it
      stops; if no grader chunks were built it proceeds and says "grade": "not run".
      If the judge kept under 5 percent of 50 or more posts it stops (exit code 3) and asks for a second pass: the team kept about 10 percent, so a very low yield means the judge was too strict.
Stage statistics for the survival ledger are written to DIR/stages/.
"""
import argparse, json, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import staged  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))
ENV = {**os.environ, "PYTHONWARNINGS": "ignore", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def run(script, *args, capture=True):
    r = subprocess.run([sys.executable, os.path.join(SK, script), *map(str, args)], capture_output=capture, text=True, env=ENV)
    if r.returncode:
        raise SystemExit(f"{script} failed: {(r.stderr or r.stdout)[-600:]}")
    return (r.stdout or "").strip()


def prep(a):
    R = a.round
    for d in ("stages", "chunks"):
        os.makedirs(os.path.join(R, d), exist_ok=True)
    print(run("leads-universe/scripts/universe.py", "--out", f"{R}/universe.json", "--slice", a.slice).splitlines()[-1], file=sys.stderr)
    cand = f"{R}/candidates.jsonl"
    open(cand, "w").close()
    for v in a.venues.split(","):
        args = ["--venue", v, "--universe", f"{R}/universe.json", "--out", cand, "--cache", a.cache, "--pages", a.pages, "--days", a.days]
        if a.cache_only: args.append("--cache-only")
        if v == "reddit_archive" and a.subs: args += ["--subs", a.subs]
        line = run("leads-collect/scripts/collect.py", *args).splitlines()[-1]
        open(f"{R}/stages/collect_{v}.json", "w").write(line)
    pf = ["--in", cand, "--out", f"{R}/shortlist.jsonl", "--stats", f"{R}/stages/prefilter.json", "--days", a.days, "--max-judge", a.max_judge]
    if a.exclude_authors: pf += ["--exclude-authors", a.exclude_authors]
    if a.exclude_ids: pf += ["--exclude-ids", a.exclude_ids]
    stats = json.loads(run("leads-collect/scripts/prefilter.py", *pf))
    n = stats["shortlist"]
    size = n if n <= a.inline_max else min(a.chunk_size, -(-n // -(-n // a.chunk_size)))   # even chunks no larger than --chunk-size
    run("leads-judge/scripts/chunks.py", "split", "--in", f"{R}/shortlist.jsonl", "--outdir", f"{R}/chunks", "--size", max(1, size))
    chunks = len([f for f in os.listdir(f"{R}/chunks") if f.startswith("chunk_") and f.endswith(".json") and "_full" not in f])
    print(json.dumps({"collected": stats["collected"], "after_keywords": stats.get("keywords"), "shortlist": n, "chunks": chunks, "mode": "inline" if n <= a.inline_max else "subagents",
                      "chunk_dir": f"{R}/chunks", "note": "write verdict_<k>.json next to each chunk_<k>.json following the leads-judge skill"}))


def finish(a):
    R = a.round
    jl = json.loads(run("leads-judge/scripts/chunks.py", "merge", "--dir", f"{R}/chunks", "--out", f"{R}/judged.jsonl").splitlines()[-1])
    open(f"{R}/stages/judge.json", "w").write(json.dumps(jl))
    # V1: when state.py prefilter skipped the cheap tier (small shortlist), the judge read unscreened posts, so a low keep rate is expected
    tier0_skipped = os.path.exists(os.path.join(R, ".tier0_skipped"))
    if jl["judged"] >= 50 and jl["kept"] / jl["judged"] < 0.05 and not a.accept_low_yield and not tier0_skipped:
        print(json.dumps({"redo": True, "judged": jl["judged"], "kept": jl["kept"], "why": "kept under 5 percent of the posts the prejudge passed. Re-read the posts you rejected against the three leads-judge conditions (a holder; a concrete reason why management or the board is doing a bad job; a clear, serious complaint about this company), rewrite the verdict file, and run finish again. Use --accept-low-yield only if the chunk really is mostly noise."}))
        raise SystemExit(3)
    # C1 tier 2: drop the judge keeps the grader (leads-grade) removed
    gd = os.path.join(R, "grade")
    grade_out = "not run"
    if os.path.exists(os.path.join(gd, ".built")):
        rm = os.path.join(gd, "removed.json")
        vfs = list(staged.grade_verdicts(gd).values())
        if not os.path.exists(rm) or any(os.path.getmtime(f) > os.path.getmtime(rm) for f in vfs):
            staged.apply_grade(os.path.abspath(R))          # validates every grader verdict; stops if one is missing
        removed = {(x["id"], x["ticker_hint"]) for x in json.load(open(rm, encoding="utf-8"))}
        rows = [l for l in open(f"{R}/judged.jsonl", encoding="utf-8") if l.strip()]
        os.replace(f"{R}/judged.jsonl", f"{R}/judged_pregrade.jsonl")
        n_rm = 0
        with open(f"{R}/judged.jsonl", "w", encoding="utf-8") as f:
            for l in rows:
                r = json.loads(l)
                if (r["id"], r["ticker_hint"]) in removed:
                    n_rm += 1; continue
                f.write(l if l.endswith("\n") else l + "\n")
        grade_out = {"graded": len(rows), "removed": n_rm, "kept": len(rows) - n_rm}
        json.dump({**json.load(open(os.path.join(R, "stages", "grade.json"))), "applied": grade_out}, open(os.path.join(R, "stages", "grade.json"), "w"), indent=1)
    run("leads-verify/scripts/verify_leads.py", "--judged", f"{R}/judged.jsonl", "--universe", f"{R}/universe.json", "--out-dir", R, "--max-leads", a.target, "--cap-max", a.cap_max, "--days", a.days,
        "--activism", a.activism, "--non-us", a.non_us, "--x-lookup-max-usd", a.x_lookup_max_usd)
    os.replace(f"{R}/verify_stats.json", f"{R}/stages/verify_stats.json")
    run("leads-review/scripts/metrics.py", "--round-dir", R)
    v = json.load(open(f"{R}/stages/verify_stats.json"))
    out = {"judged": jl["judged"], "kept": jl["kept"], "grade": grade_out, "gates_passed": v["gates_passed"], "gate_fail": v["gate_fail"], "distinct_people": v["distinct_people"], "delivered": v["delivered"], "companies": v["companies"],
           "tiers": v.get("tiers"), "sites": v.get("sites"), "activism_gate": v.get("activism_list"), "gate5_live": {k: (v.get("gate5_live") or {}).get(k) for k in ("checked", "failed_contest", "failed_new_13d", "edgar_errors")},
           "us_hq_gate": v.get("non_us_list"), "us_hq_sources": v.get("us_hq_sources"),
           "x_api_lookup_attempts": v.get("x_api_lookup_attempts"), "x_api_lookup_estimated_max_usd": v.get("x_api_lookup_estimated_max_usd")}
    if v["delivered"] < a.target:
        out["short_by"] = a.target - v["delivered"]
        out["hint"] = "widen once: another slice, more pages (--pages), or another venue; stop if the last widening added little"
    print(json.dumps(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("prep"); p.add_argument("--round", required=True); p.add_argument("--slice", default="0/1"); p.add_argument("--venues", default="stocktwits"); p.add_argument("--cache", required=True)
    p.add_argument("--cache-only", action="store_true"); p.add_argument("--exclude-authors", default=""); p.add_argument("--exclude-ids", default=""); p.add_argument("--days", type=int, default=90)
    p.add_argument("--max-judge", type=int, default=250); p.add_argument("--inline-max", type=int, default=200); p.add_argument("--chunk-size", type=int, default=230); p.add_argument("--pages", type=int, default=6); p.add_argument("--subs", default="")
    f = sp.add_parser("finish"); f.add_argument("--round", required=True); f.add_argument("--target", type=int, default=100); f.add_argument("--cap-max", type=float, default=3e8); f.add_argument("--days", type=int, default=90); f.add_argument("--accept-low-yield", action="store_true")
    f.add_argument("--activism", default="", help="activism list for gate 5; default <plugin>/data/activism.json; cannot be skipped (missing list stops the run)")
    f.add_argument("--non-us", default="", help="non-U.S. list for gate 6; default <plugin>/data/non_us.json")
    f.add_argument("--x-lookup-max-usd", type=float, default=0.0, help="additional estimated X Post lookup budget; zero prevents paid X verification")
    a = ap.parse_args()
    (prep if a.cmd == "prep" else finish)(a)
