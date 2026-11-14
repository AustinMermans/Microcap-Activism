"""Validate a separate contact-priority review and produce a shadow ranked view.

Usage: python prioritize.py --leads leads.json --review contact_review.json
       --out leads_contact_priority.json --report contact_priority_report.json
The qualified input is never modified. This stage does not assert that post claims are true.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

CONTACT = {"high", "review", "low"}
COMPANY = {"research", "no_signal"}
THESIS = {"new", "repeat", "unclear"}
ORDER = {"high": 0, "review": 1, "low": 2}


def prioritize(leads, verdicts):
    if not isinstance(leads, list) or not isinstance(verdicts, list):
        raise ValueError("Both inputs must be lists")
    ids = [row.get("id") for row in leads]
    if any(not x for x in ids) or len(set(ids)) != len(ids):
        raise ValueError("Qualified leads need distinct nonempty IDs")
    by_id = {}
    for item in verdicts:
        key = item.get("id")
        if key in by_id:
            raise ValueError(f"Duplicate review ID: {key}")
        by_id[key] = item
    if set(ids) != set(by_id):
        raise ValueError(f"Review IDs differ: missing={sorted(set(ids)-set(by_id))}; extra={sorted(set(by_id)-set(ids))}")
    output = []
    for lead in leads:
        item = by_id[lead["id"]]
        if item.get("contact_priority") not in CONTACT or item.get("company_followup") not in COMPANY or item.get("same_company_thesis") not in THESIS:
            raise ValueError(f"Invalid category for {lead['id']}")
        post = lead.get("text") or ""
        excerpt = item.get("contact_evidence") or ""
        if not excerpt or excerpt not in post:
            raise ValueError(f"Contact evidence is not literal for {lead['id']}")
        company_excerpt = item.get("company_evidence") or ""
        if item["company_followup"] == "research" and (not company_excerpt or company_excerpt not in post):
            raise ValueError(f"Company evidence is not literal for {lead['id']}")
        if company_excerpt and company_excerpt not in post:
            raise ValueError(f"Company evidence is not literal for {lead['id']}")
        if not (item.get("contact_reason") or "").strip() or not (item.get("company_reason") or "").strip():
            raise ValueError(f"Missing reason for {lead['id']}")
        output.append({**lead, "contact_review": item})
    output.sort(key=lambda lead: (ORDER[lead["contact_review"]["contact_priority"]], lead.get("rank") or 10**9, lead["id"]))
    for index, lead in enumerate(output, 1):
        lead["contact_rank"] = index
    report = {
        "qualified_leads": len(leads),
        "contact_priority": dict(Counter(row["contact_review"]["contact_priority"] for row in output)),
        "company_followup": dict(Counter(row["contact_review"]["company_followup"] for row in output)),
        "same_company_thesis": dict(Counter(row["contact_review"]["same_company_thesis"] for row in output)),
        "high_contact_count": sum(row["contact_review"]["contact_priority"] == "high" for row in output),
        "status": "shadow_review_only",
    }
    return output, report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--leads", required=True)
    p.add_argument("--review", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--report", required=True)
    a = p.parse_args()
    leads = json.loads(Path(a.leads).read_text(encoding="utf-8"))
    verdicts = json.loads(Path(a.review).read_text(encoding="utf-8"))
    output, report = prioritize(leads, verdicts)
    Path(a.out).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(a.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
