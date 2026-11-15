"""Build a lossless, person-first review index from a shortlist.

Usage: python person_packets.py --input LOOP/shortlist.jsonl --out LOOP/person_packets.jsonl
       [--summary LOOP/stages/person_packets.json]
This is a shadow ordering aid. It never removes posts or supplies a qualification
or contact decision. Reviewers must open original posts from the source artifact.
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

HOLDER = re.compile(r"\b(?:i (?:own|hold|bought|purchased)|my (?:shares?|stock|position)|i voted my shares|i(?:'m| am) (?:still )?long)\b", re.I)
MANAGEMENT = re.compile(r"\b(?:management|board|director|ceo|cfo|executive|insider|chairman|founder)\b", re.I)
CONDUCT = re.compile(r"\b(?:mislead|lied|promis|fail|ignored|self.deal|related.party|compensat|pay|bonus|withheld|conceal|acquisit|governance|oversight|communicat|accountab|funded|spend|spent|cash burn|loan|contract|product)\b", re.I)
SPECIFIC = re.compile(r"\b(?:filing|10-k|10-q|8-k|proxy|agm|revenue|margin|cash|product|customer|asset|contract|loan|subsidiary|related.party|executive pay|strategic|guidance|transaction)\b", re.I)
SPLIT_DILUTION = re.compile(r"\b(?:reverse split|dilut|offering|share increase|share count)\b", re.I)


def person_key(row):
    venue = str(row.get("venue") or row.get("site") or "").strip().lower()
    author = str(row.get("author") or "").strip().lower()
    ticker = str(row.get("ticker_hint") or row.get("ticker") or "").strip().upper()
    if not venue or not author or author in {"[deleted]", "deleted", "unknown"} or not ticker:
        return None
    return venue, author, ticker


def priority(row):
    """Presentation order only. Deliberately cannot qualify or reject a post."""
    body = str(row.get("text") or "")
    management, conduct = bool(MANAGEMENT.search(body)), bool(CONDUCT.search(body))
    return (3 * (management and conduct) + 2 * bool(SPECIFIC.search(body)) +
            bool(HOLDER.search(body)) + min(len(body) // 300, 2) -
            2 * (bool(SPLIT_DILUTION.search(body)) and not conduct))


def build(rows):
    packets = defaultdict(dict)
    unmatched = []
    for row in rows:
        key, post_id = person_key(row), row.get("id")
        if key and post_id:
            packets[key].setdefault(str(post_id), row)
        else:
            unmatched.append(row.get("id") or row.get("url") or "unidentified")
    result = []
    for key, by_id in sorted(packets.items()):
        ordered = sorted(by_id.values(), key=lambda row: (-priority(row), str(row.get("id"))))
        result.append({"venue": key[0], "author": key[1], "ticker": key[2],
                       "post_ids_in_review_order": [str(row["id"]) for row in ordered],
                       "top_two": [{"id": row["id"], "url": row.get("url"), "date": row.get("date"),
                                    "priority": priority(row)} for row in ordered[:2]],
                       "post_count": len(ordered)})
    summary = {"input_occurrences": len(rows), "packets": len(result),
               "distinct_packet_post_ids": sum(row["post_count"] for row in result),
               "multi_post_packets": sum(row["post_count"] > 1 for row in result),
               "posts_after_top_two": sum(max(0, row["post_count"] - 2) for row in result),
               "unmatched_occurrences": len(unmatched), "unmatched_ids": unmatched,
               "policy": "lossless shadow order; original shortlist and every post ID retained; no verdicts"}
    return result, summary


def write_packets(input_path, out_path, summary_path=None):
    input_path, out_path = Path(input_path), Path(out_path)
    rows = [json.loads(line) for line in input_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    packets, summary = build(rows)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as stream:
        for packet in packets:
            stream.write(json.dumps(packet, ensure_ascii=False) + "\n")
    if summary_path:
        summary_path = Path(summary_path)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--summary", type=Path)
    a = p.parse_args()
    summary = write_packets(a.input, a.out, a.summary)
    print(json.dumps({k: v for k, v in summary.items() if k != "unmatched_ids"}))


if __name__ == "__main__":
    main()
