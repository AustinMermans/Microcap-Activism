"""I3: build data/company_sub_yield.json, the per-subreddit yield of earlier runs that orders the background snowball's queue
(snowball.past_yield; a run's own source register, microcap-leads-sources.json, adds to it at run time).

  python build_sub_yield.py --workspace <microcap-leads-workspace> [--out company_sub_yield.json]

Reads every earlier run's run_report.json (company_subs_snowball.per_subreddit: ticker, posts, keeps, leads, requests) and source
register (company_subs:r/<sub> entries: keeps, leads, requests, the collision check's ticker) under tree/nodes/*/g*-run*/; per
subreddit the largest count seen is kept (a register carried from run to run repeats its counts, so they are not summed).
"""
import argparse, glob, json, os
from datetime import datetime, timezone


def jload(p):
    try:
        return json.load(open(p, encoding="utf-8-sig"))
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "company_sub_yield.json"))
    a = ap.parse_args()
    subs, runs = {}, []

    def add(sub, ticker, run, **k):
        if not sub or not ticker:
            return
        e = subs.setdefault(sub.lower(), {"sub": sub, "ticker": ticker.upper(), "posts": 0, "keeps": 0, "leads": 0, "requests": 0, "runs": []})
        for x in ("posts", "keeps", "leads", "requests"):
            e[x] = max(e[x], int(k.get(x) or 0))
        if run not in e["runs"]:
            e["runs"].append(run)

    for d in sorted(glob.glob(os.path.join(a.workspace, "tree", "nodes", "*", "g*-run*"))):
        run = os.path.relpath(d, os.path.join(a.workspace, "tree", "nodes")).replace("\\", "/")
        rep = jload(os.path.join(d, "run_report.json")) or {}
        ps = ((rep.get("company_subs_snowball") or {}).get("per_subreddit")) or {}
        reg = jload(os.path.join(d, "microcap-leads-sources.json")) or {}
        disc = {s.lower(): t for t, v in (reg.get("company_subs_discovery") or {}).items() for s in (v.get("subs") or [])}
        used = False
        for sub, x in ps.items():
            if x.get("method") == "ticker_search" or x.get("source") == "ticker_search":
                continue                       # general subreddits searched for a ticker are not company subreddits
            t = x.get("ticker") if isinstance(x.get("ticker"), str) else None
            t = t or disc.get(sub.lower())
            if t:
                add(sub, t, run, posts=x.get("posts"), keeps=x.get("keeps"), leads=x.get("leads"), requests=x.get("requests"))
                used = True
        for k, e in (reg.get("sources") or {}).items():
            if not k.startswith("company_subs:r/"):
                continue
            sub = k.split("r/", 1)[1]
            t = ((e.get("check") or {}).get("ticker")) or disc.get(sub.lower())
            if t and (e.get("requests") or e.get("keeps") or e.get("leads")):
                add(sub, t, run, posts=e.get("posts"), keeps=e.get("keeps"), leads=e.get("leads"), requests=e.get("requests"))
                used = True
        if used:
            runs.append(run)
    out = {"built": datetime.now(timezone.utc).isoformat(timespec="seconds"), "from_runs": runs,
           "rule": "per subreddit the largest posts/keeps/leads/requests seen in any earlier run report or source register",
           "subs": dict(sorted(subs.items(), key=lambda kv: (-kv[1]["leads"], -kv[1]["keeps"], kv[0])))}
    json.dump(out, open(a.out, "w", encoding="utf-8", newline="\n"), indent=1)
    print(json.dumps({"subs": len(subs), "with_yield": sum(1 for e in subs.values() if e["leads"] or e["keeps"]), "runs": runs}))


if __name__ == "__main__":
    main()
