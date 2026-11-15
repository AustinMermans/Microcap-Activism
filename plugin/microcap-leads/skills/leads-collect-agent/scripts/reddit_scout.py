"""First-run Reddit allocation: short market sample, then issuer communities.

The issuer list is computed from public posts collected in this same run. This
only chooses where to search; the ordinary collision check, judge, live gates,
and independent QA decide whether any person qualifies.
"""
import json
import os
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _tool  # noqa: E402

sys.path.insert(0, os.path.join(_tool.SK, "microcap-leads", "scripts"))
import person_packets  # noqa: E402


def ranked_issuers(path, limit=7):
    """Prefer multiple distinct authors with holder and concrete-grievance cues."""
    by_ticker = defaultdict(dict)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as source:
            for line in source:
                try:
                    row = json.loads(line)
                except (ValueError, TypeError):  # an unfinished concurrent line
                    continue
                ticker = str(row.get("ticker_hint") or "").upper()
                author = str(row.get("author") or "").lower()
                if not ticker or not author or author in ("[deleted]", "deleted", "unknown"):
                    continue
                cue = person_packets.priority(row)
                by_ticker[ticker][author] = max(cue, by_ticker[ticker].get(author, -100))
    ordered = sorted(by_ticker, key=lambda t: (-sum(v >= 5 for v in by_ticker[t].values()),
                                                -sum(sorted(by_ticker[t].values(), reverse=True)[:5]), t))
    return [{"ticker": t, "distinct_authors": len(by_ticker[t]),
             "strong_cue_authors": sum(v >= 5 for v in by_ticker[t].values())}
            for t in ordered[:limit]]


def run(loop, seconds, out, peek=0):
    with open(os.path.join(loop, "plan.json"), encoding="utf-8") as f:
        plan = json.load(f)
    run_dir = os.path.dirname(os.path.abspath(loop))
    history = os.path.join(run_dir, "history_persons.txt")
    has_history = False
    if os.path.exists(history):
        with open(history, encoding="utf-8") as f:
            has_history = bool(f.read().strip())
    fresh = plan.get("loop") == 1 and not has_history
    if not fresh or seconds < 150:
        _tool.run_pull("reddit_archive", loop, use_plan=True, max_seconds=seconds, peek=peek, out=out)
        return
    end = min(float(plan.get("deadline") or time.time() + seconds), time.time() + seconds)
    broad_s = min(90, max(30, int(seconds * 0.3)))
    _tool.run_pull("reddit_archive", loop, use_plan=True, max_seconds=broad_s, peek=peek, out=out)
    # StockTwits is being collected in parallel. Give it up to two minutes to
    # supply enough issuer evidence; keep at least 100 s for the scout.
    wait_until = min(float(plan.get("created") or time.time()) + 120, end - 100)
    while time.time() < wait_until:
        time.sleep(min(5, max(0, wait_until - time.time())))
    ranked = ranked_issuers(os.path.join(loop, "cand_stocktwits.jsonl"))
    tickers = [r["ticker"] for r in ranked]
    log = {"strategy": "first_run_market_sample_then_company_scout", "market_sample_seconds": broad_s,
           "ticker_selection": "distinct same-site authors with current-holder and concrete-grievance text cues",
           "selected": ranked, "company_pages": 3, "no_saved_person_history": True,
           "selection_is_not_qualification": True}
    stage_dir = os.path.join(loop, "stages")
    os.makedirs(stage_dir, exist_ok=True)
    with open(os.path.join(stage_dir, "reddit_scout.json"), "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)
    left = end - time.time()
    if tickers and left > 35:
        _tool.run_pull("company_subs", loop, tickers=",".join(tickers), pages=3,
                       max_seconds=min(120, max(0, int(left - 15))), peek=peek, out=out)
    left = end - time.time()
    if left >= 15:
        _tool.run_pull("reddit_archive", loop, use_plan=True, max_seconds=int(left), peek=peek, out=out)
