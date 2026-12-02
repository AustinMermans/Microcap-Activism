"""Prepare a Google Sheets workbook and record its destination for later runs."""

import argparse
import json
import re
from pathlib import Path

from prepare_sheet_rows import LEAD_HEADERS, REVIEW_HEADERS


TABS = {
    "Plugin Leads": LEAD_HEADERS,
    "Plugin Runs": """Run ID|Run Date (PT)|Week Of (Monday)|Plugin Ref|Scope / Venues|Lookback Days|Market Cap Ceiling USD|Target Leads|Delivered Leads|Distinct People|Companies|Posts Collected|Shortlist|Judged|Gates Passed|New Tokens|Cache Read Tokens|Agent Seconds|Wall Seconds|Tokens / Lead|Wall Seconds / Lead|Token Coverage|Status|Notes|Run Started (UTC)|Run Ended (UTC)|Main Model|Main Effort|Net New Leads|Human Reviewed|Human Accepted|Human Accepted Share|Sites With Leads|Largest Site Share|Companies With 2+ Leads|Blocked / Skipped Sources|External Cost USD|Gate Spec Ref|Contact Reviewed|Contact Approved|Contact Approval Share|Model High Priority|Raw Items Fetched|Raw Item Coverage|Distinct Candidate IDs|Distinct Judge IDs|Repeat Judge Reads|QA Reviewed|QA Accepted|QA Rejected|QA Coverage""".split("|"),
    "Agent Ledger": """Run ID|Agent / Session ID|Role|Model|Started (UTC)|Finished (UTC)|New Tokens|Cache Read Tokens|Seconds|Charged to Run?|Source / Method|Notes|Effort""".split("|"),
    "Scrape Ledger": """Run ID|Row Type|Segment|Pass|Venue|Method|Started (UTC)|Ended (UTC)|Wall Seconds|Requests|Posts Read|Company Matches|Shortlisted|Judged|Grader Kept|Gates Passed|QA Accepted|Window Coverage|Status / Notes|Source Artifact""".split("|"),
    "Lead Review": REVIEW_HEADERS,
}
INSTRUCTIONS = [
    ["Instructions for weekly shareholder leads"],
    ["Append new rows to the output tabs by header name. Look up existing IDs before retrying an upload."],
    ["Plugin Leads contains new accounts accepted by independent qualification review."],
    ["Plugin Runs records one row per run, including partial or failed runs. The ledgers record actual usage and coverage."],
    ["Lead Review holds source evidence for human review. Leave human ratings and contact decisions blank."],
    ["Keep original quotes as literal text and read back the saved rows. Details are in the kit's sheet_map.md."],
]


def create_body(title: str) -> dict:
    """Return the request body for Google Sheets spreadsheets.create."""
    sheets = []
    rows_by_sheet = {"Agent Instructions": INSTRUCTIONS}
    rows_by_sheet.update({name: [headers] for name, headers in TABS.items()})
    for sheet, rows in rows_by_sheet.items():
        sheets.append({
            "properties": {
                "title": sheet,
                "gridProperties": {
                    "rowCount": 1000,
                    "columnCount": max(26, len(rows[0])),
                    "frozenRowCount": 1,
                },
            },
            "data": [{"rowData": [
                {"values": [{"userEnteredValue": {"stringValue": value}} for value in row]}
                for row in rows
            ]}],
        })
    return {"properties": {"title": title, "timeZone": "America/Los_Angeles"}, "sheets": sheets}


def spreadsheet_id(destination: str) -> str:
    destination = destination.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{15,}", destination):
        return destination
    match = re.fullmatch(r"https://docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]{15,})(?:[/?#]\S*)?", destination)
    if match:
        return match.group(1)
    raise ValueError("Use a Google Sheets link or spreadsheet ID.")


def remember(path: Path, destination: str) -> dict:
    sheet_id = spreadsheet_id(destination)
    record = {
        "spreadsheet_id": sheet_id,
        "url": f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as file:
            json.dump(record, file, indent=2)
            file.write("\n")
    except FileExistsError:
        prior = json.loads(path.read_text(encoding="utf-8"))
        if prior != record:
            raise ValueError("This work folder already has a different workbook. Use a separate work folder.")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path("work"), help="Persistent work folder")
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("plan", help="Print a Google Sheets creation request")
    plan.add_argument("--title", default="Microcap Shareholder Leads")
    commands.add_parser("show", help="Print the saved workbook destination, or null")
    save = commands.add_parser("remember", help="Save the chosen workbook to this work folder")
    save.add_argument("destination", help="Google Sheets URL or spreadsheet ID")
    args = parser.parse_args()
    path = args.work / "workbook.json"
    try:
        if args.action == "plan":
            result = create_body(args.title)
        elif args.action == "remember":
            result = remember(path, args.destination)
        else:
            result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
