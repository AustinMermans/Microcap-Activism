"""Token and time ledger from Claude Code session transcripts. Agents are matched by their description prefix, so every agent of a round
(actors and the subagents they spawn) is found if descriptions start with the round tag, for example "r2/a07/judge".

  python ledger.py --project-dir ~/.claude/projects/<project> --session <session-id> --prefix r2/ --out agents.csv [--main-since ISO --main-until ISO]

'new tokens' = uncached input + cache-write input + output, summed over every API call of the agent (one record per message id, keeping the largest output
count). Cache reads are reported separately: they are the same context re-read, not new work. 'seconds' = last minus first timestamp in the agent's transcript.
With --main-since the main session's own usage in that window is added as a row with role 'main'.
"""
import argparse, collections, csv, glob, json, os
from datetime import datetime

KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def usage_of(path, since=None, until=None):
    calls, first, last = {}, None, None
    for line in open(path, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line); ts = r.get("timestamp")
        if ts:
            if since and ts < since: continue
            if until and ts > until: continue
            first = first or ts; last = ts
        if r.get("type") == "assistant":
            u = r.get("message", {}).get("usage"); mid = r["message"].get("id")
            if u and (mid not in calls or u.get("output_tokens", 0) >= calls[mid].get("output_tokens", 0)):
                calls[mid] = u
    tot = collections.Counter()
    for u in calls.values():
        for k in KEYS: tot[k] += u.get(k, 0)
    secs = 0.0
    if first and last:
        secs = (datetime.fromisoformat(last.replace("Z", "+00:00")) - datetime.fromisoformat(first.replace("Z", "+00:00"))).total_seconds()
    return tot, secs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-dir", required=True); ap.add_argument("--session", required=True); ap.add_argument("--prefix", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--main-since", default=""); ap.add_argument("--main-until", default="")
    a = ap.parse_args()
    rows = []
    for mf in sorted(glob.glob(os.path.join(a.project_dir, a.session, "subagents", "agent-*.meta.json"))):
        desc = json.load(open(mf, encoding="utf-8")).get("description") or ""
        if not desc.startswith(a.prefix):
            continue
        tot, secs = usage_of(mf.replace(".meta.json", ".jsonl"))
        rows.append({"description": desc, "role": desc.split("/")[-1], "new_tokens": tot["input_tokens"] + tot["cache_creation_input_tokens"] + tot["output_tokens"],
                     "cache_reads": tot["cache_read_input_tokens"], "seconds": round(secs, 1)})
    if a.main_since:
        tot, secs = usage_of(os.path.join(a.project_dir, a.session + ".jsonl"), a.main_since, a.main_until or None)
        rows.append({"description": "main session", "role": "main", "new_tokens": tot["input_tokens"] + tot["cache_creation_input_tokens"] + tot["output_tokens"],
                     "cache_reads": tot["cache_read_input_tokens"], "seconds": round(secs, 1)})
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["description", "role", "new_tokens", "cache_reads", "seconds"]); w.writeheader(); w.writerows(rows)
    print(json.dumps({"agents": len([r for r in rows if r["role"] != "main"]), "new_tokens": sum(r["new_tokens"] for r in rows), "seconds_sum": round(sum(r["seconds"] for r in rows))}))


if __name__ == "__main__":
    main()
