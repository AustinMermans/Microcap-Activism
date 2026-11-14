"""Prepare one row per qualified person for independent contact-value review.

Usage: python contact_review_queue.py --leads leads.json --out contact_labels.csv
       [--priority-leads leads_contact_priority.json]

Reviewers fill human_quality_decision with Good, Bad, or Unclear. For Good
people, fill contact_decision with Yes, No, or Unclear. Both are independent
human decisions; the queue has no inferred decisions.
"""
import argparse
import csv
import json
from pathlib import Path


FIELDS = ("id", "ticker", "company", "site", "author", "post_date", "url",
          "quote", "model_contact_priority", "human_shareholder_assessment",
          "human_quality_decision", "quality_reason", "contact_decision", "contact_reason",
          "comparison_eligible", "reviewer", "reviewed_at")


def build_rows(leads, priority_leads=None):
    if not isinstance(leads, list):
        raise ValueError("Qualified leads must be a list")
    priority = {}
    if priority_leads is not None:
        if not isinstance(priority_leads, list):
            raise ValueError("Priority leads must be a list")
        for row in priority_leads:
            key = row.get("id")
            if not key or key in priority:
                raise ValueError(f"Missing or duplicate priority ID: {key}")
            priority[key] = (row.get("contact_review") or {}).get("contact_priority") or ""
    rows = []
    seen = set()
    for lead in leads:
        key = lead.get("id")
        if not key or key in seen:
            raise ValueError(f"Missing or duplicate qualified ID: {key}")
        seen.add(key)
        rows.append({"id": key, "ticker": lead.get("ticker") or lead.get("ticker_hint") or "",
                     "company": lead.get("company") or lead.get("name_hint") or "",
                     "site": lead.get("site") or lead.get("venue") or "",
                     "author": lead.get("author") or "", "post_date": lead.get("post_date") or lead.get("date") or "",
                     "url": lead.get("url") or "", "quote": lead.get("quote") or "",
                     "model_contact_priority": priority.get(key, ""),
                     "human_shareholder_assessment": "", "human_quality_decision": "", "quality_reason": "",
                     "contact_decision": "", "contact_reason": "", "comparison_eligible": "",
                     "reviewer": "", "reviewed_at": ""})
    if priority_leads is not None and set(priority) != seen:
        raise ValueError(f"Priority IDs differ from qualified leads: {sorted(set(priority) ^ seen)}")
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--leads", required=True)
    parser.add_argument("--priority-leads")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    leads = json.loads(Path(args.leads).read_text(encoding="utf-8"))
    priority = json.loads(Path(args.priority_leads).read_text(encoding="utf-8")) if args.priority_leads else None
    rows = build_rows(leads, priority)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({"qualified_people_queued": len(rows), "model_priority_included": priority is not None,
                      "decisions_supplied": 0, "out": str(out)}))


if __name__ == "__main__":
    main()
