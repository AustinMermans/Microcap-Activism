"""Make header-keyed lead/review upload rows from a checked final delivery."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


LEAD_HEADERS = """Run ID|Run Date (PT)|Company|Ticker|Market Cap (USD)|Shareholder Assessment|Market Cap Source|Market Cap As Of (UTC)|Complaint Category|Complaint Summary|Author|Post Date (UTC)|Post URL|Media Site|Repeat?|Notes|Verbatim Quote|Full Post Text|Owner Evidence|Tier|Verification Route|Lead ID|Rank|Owner Score|Complaint Score|Strength|Venue|Found By|Complaint Specificity|Tags|Judge Reason|Company Match|Other Cashtags|Flags|Event Type|Event Label|Event Form|Event Date|Event URL|Event Score|Event Types""".split("|")
REVIEW_HEADERS = """Run ID|Lead ID|Ticker|Company|Media Site|Author|Post URL|Verbatim Quote|Plugin Shareholder Assessment|Human Shareholder Assessment|Human Quality Decision|Contact Decision|Quality Reason|Contact Reason|Reviewer|Reviewed At (UTC)|Comparison Eligible?|Model Contact Priority|Plugin Leads Row|Reviewer Notes""".split("|")


def value(lead: dict, key: str) -> object:
    v = lead.get(key)
    if v is None:
        return ""
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return v


def build(run_id: str, run_date: str, leads: list[dict]) -> dict:
    lead_rows, review_rows = [], []
    ownership_review_needed = []
    seen_ids: set[str] = set()
    seen_people: set[str] = set()
    direct = {
        "Company": "company", "Ticker": "ticker", "Market Cap (USD)": "market_cap_usd",
        "Market Cap Source": "market_cap_source", "Market Cap As Of (UTC)": "market_cap_asof",
        "Author": "author", "Post Date (UTC)": "post_date", "Post URL": "url",
        "Media Site": "site", "Verbatim Quote": "quote", "Full Post Text": "text",
        "Owner Evidence": "owner_evidence", "Tier": "tier", "Verification Route": "verified_via",
        "Lead ID": "id", "Rank": "rank", "Owner Score": "owner_score",
        "Complaint Score": "crit_score", "Strength": "strength", "Venue": "venue",
        "Found By": "found_by", "Event Type": "event_type", "Event Label": "event_label",
        "Event Form": "event_form", "Event Date": "event_date", "Event URL": "event_url",
        "Event Score": "event_score", "Event Types": "event_types",
        "Complaint Category": "complaint_category", "Complaint Summary": "complaint_summary",
        "Complaint Specificity": "complaint_specificity", "Tags": "tags", "Judge Reason": "judge_reason",
        "Company Match": "company_match", "Other Cashtags": "other_cashtags", "Flags": "flags",
    }
    for lead in leads:
        lead_id = str(value(lead, "id"))
        person = f"{str(value(lead, 'site')).lower()}:{str(value(lead, 'author')).lower()}"
        if not lead_id or lead_id in seen_ids or person in seen_people:
            raise ValueError(f"Missing or duplicate lead/person: {lead_id} {person}")
        if not all(value(lead, k) for k in ("company", "ticker", "url", "quote", "text", "site", "author")):
            raise ValueError(f"Missing required source field for {lead_id}")
        seen_ids.add(lead_id)
        seen_people.add(person)
        row = {header: "" for header in LEAD_HEADERS}
        row.update({"Run ID": run_id, "Run Date (PT)": run_date})
        for header, key in direct.items():
            row[header] = value(lead, key)
        ownership = str(value(lead, "owner_evidence")).lower()
        row["Shareholder Assessment"] = {"explicit": "explicit", "implied": "implicit", "implicit": "implicit"}.get(ownership, "")
        if not row["Shareholder Assessment"]:
            ownership_review_needed.append(lead_id)
        lead_rows.append(row)
        review = {header: "" for header in REVIEW_HEADERS}
        review.update({
            "Run ID": run_id, "Lead ID": lead_id, "Ticker": row["Ticker"],
            "Company": row["Company"], "Media Site": row["Media Site"],
            "Author": row["Author"], "Post URL": row["Post URL"],
            "Verbatim Quote": row["Verbatim Quote"],
            "Plugin Shareholder Assessment": row["Shareholder Assessment"],
        })
        review_rows.append(review)
    return {"run_id": run_id, "count": len(leads), "ownership_review_needed": ownership_review_needed,
            "Plugin Leads": lead_rows, "Lead Review": review_rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-date-pt", required=True, help="YYYY-MM-DD in America/Los_Angeles")
    parser.add_argument("--leads", type=Path, required=True)
    parser.add_argument("--checks", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    checks = json.loads(args.checks.read_text(encoding="utf-8"))
    if checks.get("all_pass") is not True:
        raise SystemExit("Delivery checks are not all_pass; refusing to prepare upload rows")
    leads = json.loads(args.leads.read_text(encoding="utf-8"))
    if not isinstance(leads, list):
        raise SystemExit("leads.json must be a list")
    result = build(args.run_id, args.run_date_pt, leads)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Prepared {result['count']} lead rows and {result['count']} review seed rows in {args.out}; "
          f"{len(result['ownership_review_needed'])} ownership assessments need QA verdict lookup")


if __name__ == "__main__":
    main()
