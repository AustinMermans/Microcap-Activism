"""Find same-site, same-author, same-ticker holding evidence in saved posts.

Usage: python saved_author_context.py --run RUN --out context_candidates.json
       [--rejection-audit strict_rule_rejection_audit.json]
This is a zero-request candidate queue. It never promotes a lead: both posts
still need live re-fetch, current-holding review, all gates, and independent QA.
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

HOLD = re.compile(r"\b(?:my (?:shares?|stock|position)|i (?:own|hold|am holding|still hold|bought|purchased)\b.{0,45}\b(?:shares?|stock|position)|i(?:'m| am) (?:still )?long\b|i never sold\b|i voted my shares|(?:i(?:'ve| have) been|years of being) .{0,25}\bholder\b|i (?:started|kept|continued) .{0,30}\bbuying\b)\b", re.I | re.S)
EXIT = re.compile(r"\b(?:sold all|sold everything|closed my (?:entire )?position|no longer (?:own|hold)|i(?:'m| am) out of (?:the |this )?stock)\b", re.I)
OWNER_REASON = re.compile(r"\b(?:current (?:hold|shar|own|stake)|no (?:evidence|proof|sign|clear|explicit|implied).*?(?:hold|shar|own|invest|stake)|ownership|not (?:a |an )?(?:holder|shareholder|investor))", re.I)


def load_json(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def records(path):
    if not path.is_file():
        return
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def loop_dirs(run):
    return [p for p in list(run.glob("loop_*")) + list(run.glob("segment_*/loop_*")) if p.is_dir() and (p / "candidates.jsonl").is_file()]


def rejected_ids(run, audit):
    if audit:
        data = load_json(Path(audit), {}) or {}
        return {x["id"] for x in data.get("items", []) if x.get("category") == "no_current_holding"}
    ids = set()
    for loop in loop_dirs(run):
        for row in load_json(loop / "grade" / "removed.json", []) or []:
            if OWNER_REASON.search(row.get("why") or "") and row.get("id"):
                ids.add(row["id"])
    return ids


def build(run, audit=None):
    targets = rejected_ids(run, audit)
    by_id, by_author = {}, defaultdict(dict)
    for loop in loop_dirs(run):
        for row in records(loop / "candidates.jsonl"):
            post_id = row.get("id")
            author = str(row.get("author") or "").strip().lower()
            ticker = str(row.get("ticker_hint") or "").upper()
            venue = str(row.get("venue") or "")
            if not post_id or not author or author == "[deleted]" or not ticker or not venue:
                continue
            by_id.setdefault(post_id, row)
            by_author[(venue, author, ticker)][post_id] = row
    items = []
    missing = 0
    for post_id in sorted(targets):
        complaint = by_id.get(post_id)
        if not complaint:
            missing += 1
            continue
        key = (complaint.get("venue"), str(complaint.get("author") or "").strip().lower(), str(complaint.get("ticker_hint") or "").upper())
        date = complaint.get("date") or ""
        history = [row for row in by_author.get(key, {}).values() if row.get("id") != post_id and (row.get("date") or "") <= date]
        holding = []
        for row in sorted(history, key=lambda row: row.get("date") or "", reverse=True):
            match = HOLD.search(row.get("text") or "")
            if match:
                later_exits = [x for x in history if (row.get("date") or "") < (x.get("date") or "") <= date and EXIT.search(x.get("text") or "")]
                holding.append({"id": row["id"], "url": row.get("url"), "date": row.get("date"),
                                "holder_span": match.group(0), "later_saved_exit_ids": [x["id"] for x in later_exits]})
            if len(holding) >= 3:
                break
        if holding:
            items.append({"complaint_id": post_id, "ticker": key[2], "venue": key[0], "author": complaint.get("author"),
                          "complaint_url": complaint.get("url"), "complaint_date": date, "holding_candidates": holding})
    return {"rejected_no_current_holding_targets": len(targets), "targets_missing_saved_complaint": missing,
            "targets_with_saved_holding_candidate": len(items), "items": items,
            "status": "candidate_queue_only; no lead accepted; live re-fetch and independent QA required"}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--rejection-audit")
    a = p.parse_args()
    result = build(Path(a.run), a.rejection_audit)
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "items"}))


if __name__ == "__main__":
    main()
