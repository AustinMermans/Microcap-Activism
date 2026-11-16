"""Broad pass for one collector family (or every family), in code: every site of the family pulls the plan's tickers at the plan's
pages, one thread per site, until the family deadline or the per-site request budget. Same tool functions as the venue scripts.
The first loop's plan enables the breadth-first StockTwits scout by default. Optional --reddit-scout on a first run without
delivered-person history samples market subreddits, scouts checked company communities chosen from public StockTwits posts found in
this run, then resumes the market scan.

  python autocollect.py --loop LOOP_DIR --family stocktwits|reddit|boards|all|f1,f2 [--share 0.6] [--peek 0] [--reddit-scout]
    --share   fraction of the family's remaining time this broad pass may use (default 0.6), leaving the rest for deeper pulls;
              1.0 when the orchestrator collects without a collector agent
Prints the venue scripts' summary lines, site by site.
"""
import argparse, io, json, os, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _tool  # noqa: E402
import reddit_scout  # noqa: E402
import stocktwits_scout  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", required=True); ap.add_argument("--family", required=True)
    ap.add_argument("--share", type=float, default=0.6); ap.add_argument("--peek", type=int, default=0)
    ap.add_argument("--reddit-scout", action="store_true", help="experimental first-run market sample and current-run company-community scout")
    ap.add_argument("--stocktwits-scout", action="store_true", help="experimental breadth-first symbol-stream scan and current-run depth selection")
    a = ap.parse_args()
    plan = _tool.jload(os.path.join(a.loop, "plan.json"), {})
    fams = plan.get("families", {})
    names = list(fams) if a.family == "all" else [f for f in a.family.split(",") if f]
    jobs = []
    for f in names:
        if f not in fams:
            raise SystemExit(f"family {f} not in plan (families: {list(fams)})")
        left = max(0, fams[f]["deadline"] - time.time())
        for s in fams[f]["sites"]:
            if s == "reddit_archive" or plan["sites"].get(s, {}).get("tickers"):
                jobs.append((s, int(left * a.share)))
    outs, errors = {}, []

    def work(site, secs):
        buf = io.StringIO()      # one buffer per thread (redirect_stdout is process-wide, so the tools print to buf directly)
        try:
            if secs < 5:
                print(json.dumps({"site": site, "stopped": "no time left"}), file=buf)
            elif site == "reddit_archive" and a.reddit_scout:
                reddit_scout.run(a.loop, secs, buf, peek=a.peek)
            elif site == "reddit_archive":
                _tool.run_pull(site, a.loop, max_seconds=secs, peek=a.peek, out=buf)
            elif site == "stocktwits" and (a.stocktwits_scout or plan.get("stocktwits_scout")):
                stocktwits_scout.run(a.loop, secs, buf)
            else:
                _tool.run_pull(site, a.loop, use_plan=True, max_seconds=secs, peek=a.peek, out=buf)
        except Exception as exc:
            errors.append(site)
            print(json.dumps({"site": site, "error": f"{type(exc).__name__}: {exc}"[:240]}), file=buf)
        outs[site] = buf.getvalue()

    ths = [threading.Thread(target=work, args=j) for j in jobs]
    [t.start() for t in ths]
    [t.join() for t in ths]
    for s, _ in jobs:
        lines = outs.get(s, "").strip().splitlines()
        # keep it short: the totals line plus the top 8 tickers by complaint signal
        body = [l for l in lines if l.startswith("{\"t\"")][:8]
        rest = [l for l in lines if not l.startswith("{\"t\"")]
        print("\n".join(body + rest))
    if errors:
        raise SystemExit("collector family failed: " + ",".join(errors))


if __name__ == "__main__":
    main()
