"""Round metrics from the files a round leaves behind. No model involved.

Inputs in the round directory:
  stages/*.json        collect stats lines (collect_<venue>.json), prefilter stats (prefilter.json), judge stats (judge.json), verify_stats.json
  leads.json           delivered leads;  graded.json (optional) leads with reviewer prediction
  agents.csv           one row per agent: role,new_tokens,seconds  (tokens counted as new input + cache write + output, from the transcripts)
Writes metrics.json and prints a one-line summary.

Target metrics: tokens per lead, seconds per lead, quality (share of leads graded good). Hard gates: pass rate over delivered leads must be 100 percent.
Spread: distinct people, leads per company (mean, max). Stage survival: counts after each stage with the drop reasons.
usage: python metrics.py --round-dir DIR [--wall-seconds S]
"""
import argparse, csv, glob, json, os, statistics


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--round-dir", required=True); ap.add_argument("--wall-seconds", type=float, default=0)
    a = ap.parse_args(); d = a.round_dir
    j = lambda p: json.load(open(os.path.join(d, p), encoding="utf-8")) if os.path.exists(os.path.join(d, p)) else None
    leads = j("leads.json") or []; graded = j("graded.json")
    agents = list(csv.DictReader(open(os.path.join(d, "agents.csv"), encoding="utf-8"))) if os.path.exists(os.path.join(d, "agents.csv")) else []
    tokens = sum(int(float(r["new_tokens"])) for r in agents); secs = sum(float(r["seconds"]) for r in agents)
    n = len(leads)
    per_co = {}
    for l in leads:
        per_co[l["ticker"]] = per_co.get(l["ticker"], 0) + 1
    survival = {}
    for f in sorted(glob.glob(os.path.join(d, "stages", "*.json"))):
        survival[os.path.basename(f)[:-5]] = json.load(open(f, encoding="utf-8"))
    quality = None
    if graded:
        quality = round(sum(1 for l in graded if l.get("pred") == "good") / max(1, len(graded)), 3)
    gates_ok = all(l.get("market_cap_usd") and l["market_cap_usd"] <= 3e8 and l.get("verified_via") and l.get("quote") and l.get("market_cap_asof") for l in leads)
    m = {"leads": n, "distinct_people": len({(l.get("author") or "").lower() for l in leads}), "companies": len(per_co),
         "leads_per_company_mean": round(statistics.mean(per_co.values()), 2) if per_co else 0, "leads_per_company_max": max(per_co.values()) if per_co else 0,
         "tokens_total": tokens, "tokens_per_lead": round(tokens / n) if n else None,
         "agent_seconds_total": round(secs), "seconds_per_lead_agent": round(secs / n, 1) if n else None,
         "wall_seconds": a.wall_seconds or None, "wall_seconds_per_lead": round(a.wall_seconds / n, 1) if (n and a.wall_seconds) else None,
         "quality_pred_good_share": quality, "hard_gates_all_delivered_pass": gates_ok,
         "venues": {v: sum(1 for l in leads if l["venue"] == v) for v in sorted({l["venue"] for l in leads})},
         "verified_via": {v: sum(1 for l in leads if l.get("verified_via") == v) for v in sorted({l.get("verified_via") for l in leads})},
         "stage_survival": survival}
    json.dump(m, open(os.path.join(d, "metrics.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in m.items() if k not in ("stage_survival", "venues", "verified_via")}))


if __name__ == "__main__":
    main()
