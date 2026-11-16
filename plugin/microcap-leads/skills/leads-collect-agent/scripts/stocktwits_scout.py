"""Experimental breadth-first StockTwits collection for a fresh first loop.

One public symbol-stream page is read for up to 250 planned issuers. Current-run
first-page posts alone select at most 50 issuers for two more pages. Selection
does not qualify, reject, or change any post; the normal prefilter, judges,
gates and independent QA still make those decisions.
"""
import io
import json
import os
import sys
import time
from collections import defaultdict

import _tool

SK = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "microcap-leads", "scripts"))
sys.path.insert(0, SK)
import person_packets  # noqa: E402
import ranker  # noqa: E402


RANKER_TOP = 35
PRIORITY_TOP = 15


def select(first_pages):
    """Issuer order for page 2-3, using only posts in the current first pass."""
    cues = {}
    ranker_available = True
    for ticker, posts in first_pages.items():
        if not posts:
            continue
        if ranker_available:
            try:
                scores = ranker.score([row.get("text") or "" for row in posts])
            except Exception:
                ranker_available, scores = False, []
        else:
            scores = []
        cues[ticker] = {"max_ranker": round(float(max(scores)), 4) if len(scores) else None,
                        "max_priority": max(person_packets.priority(row) for row in posts),
                        "first_page_posts": len(posts)}
    if not ranker_available:
        for cue in cues.values():
            cue["max_ranker"] = None
    by_ranker = (sorted(cues, key=lambda t: (-cues[t]["max_ranker"], t))[:RANKER_TOP]
                 if ranker_available else [])
    by_priority = sorted(cues, key=lambda t: (-cues[t]["max_priority"], t))[:PRIORITY_TOP if ranker_available else RANKER_TOP + PRIORITY_TOP]
    rpos = {t: i for i, t in enumerate(by_ranker)}
    ppos = {t: i for i, t in enumerate(by_priority)}
    chosen = sorted(set(by_ranker + by_priority),
                    key=lambda t: (min(rpos.get(t, len(by_ranker)) / max(1, len(by_ranker)),
                                       ppos.get(t, len(by_priority)) / max(1, len(by_priority))), t))
    return chosen, cues


def read_first_pages(loop, allowed):
    by_ticker = defaultdict(list)
    path = os.path.join(loop, "cand_stocktwits.jsonl")
    if not os.path.exists(path):
        return by_ticker
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            ticker = row.get("ticker_hint")
            if ticker in allowed and len(by_ticker[ticker]) < 30:
                by_ticker[ticker].append(row)
    return by_ticker


def run(loop, seconds, out):
    loop = os.path.abspath(loop)
    plan = _tool.jload(os.path.join(loop, "plan.json"), {})
    tickers = (plan.get("sites", {}).get("stocktwits") or {}).get("tickers") or []
    if not tickers:
        print(json.dumps({"stocktwits_scout": "no planned issuers"}), file=out)
        return
    start = time.time()
    first_s = max(1, min(int(seconds * 0.62), seconds - 30))
    first_out = io.StringIO()
    _tool.run_pull("stocktwits", loop, tickers=",".join(tickers), pages=1,
                   max_seconds=first_s, out=first_out)
    first_elapsed = time.time() - start
    first = read_first_pages(loop, set(tickers))
    chosen, cues = select(first)
    remaining = max(0, int(seconds - (time.time() - start)))
    depth_out = io.StringIO()
    if chosen and remaining >= 10:
        _tool.run_pull("stocktwits", loop, tickers=",".join(chosen), pages=2,
                       max_seconds=remaining, out=depth_out)
    summary = {"strategy": "first page across planned issuers, then two pages for top first-page cues",
               "planned_issuers": len(tickers), "first_page_issuers_with_posts": len(first),
               "depth_selected": chosen, "depth_selected_cues": {t: cues[t] for t in chosen},
               "ranker_available": bool(chosen and cues[chosen[0]]["max_ranker"] is not None),
               "first_pass_seconds": round(first_elapsed, 1),
               "total_seconds": round(time.time() - start, 1),
               "selection_uses": "current-run public posts only; ranker top 35 plus current-rule priority top 15",
               "first_pass_report": first_out.getvalue().strip().splitlines()[-1:] or [],
               "depth_report": depth_out.getvalue().strip().splitlines()[-1:] or []}
    path = os.path.join(loop, "stages", "stocktwits_scout.json")
    _tool.jsave(path, summary)
    print(json.dumps({"site": "stocktwits", "scout": True, "planned": len(tickers),
                      "first_page_with_posts": len(first), "depth_selected": len(chosen),
                      "first_report": summary["first_pass_report"], "depth_report": summary["depth_report"],
                      "selection_log": path}), file=out)
