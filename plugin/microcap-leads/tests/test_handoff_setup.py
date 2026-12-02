"""Check the setup paths for a fresh workbook and live SEC requests."""

import io
import re
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch


SKILLS = Path(__file__).resolve().parents[1] / "skills"
for skill in ("microcap-leads", "leads-verify", "leads-activism"):
    sys.path.insert(0, str(SKILLS / skill / "scripts"))

import activism  # noqa: E402
import edgar_live  # noqa: E402
import events  # noqa: E402
import us_companies  # noqa: E402
import workbook_setup  # noqa: E402


class HandoffSetupTests(unittest.TestCase):
    def test_new_workbook_headers_match_the_delivery_guide(self):
        guide = (SKILLS / "microcap-leads/references/sheet_map.md").read_text(encoding="utf-8")
        body = workbook_setup.create_body("Weekly Leads")
        headers = {}
        for tab in body["sheets"]:
            name = tab["properties"]["title"]
            row = tab["data"][0]["rowData"][0]["values"]
            headers[name] = [cell["userEnteredValue"]["stringValue"] for cell in row]
        self.assertEqual(set(headers), {"Agent Instructions", *workbook_setup.TABS})
        for name in workbook_setup.TABS:
            description = re.search(rf"^`{name}` \(.*?\): `([^`]+)`", guide, re.M)
            self.assertEqual(headers[name], description.group(1).split(" | "))

    def test_workbook_reuse_rejects_switching_the_same_history_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / "workbook.json"
            sheet_id = "first-workbook-id_12345"
            link = f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit#gid=123"
            self.assertEqual(workbook_setup.remember(saved, link)["spreadsheet_id"], sheet_id)
            self.assertEqual(workbook_setup.remember(saved, sheet_id)["spreadsheet_id"], sheet_id)
            with self.assertRaisesRegex(ValueError, "different workbook"):
                workbook_setup.remember(saved, "other-workbook-id_12345")
            with self.assertRaisesRegex(ValueError, "Google Sheets link"):
                workbook_setup.remember(saved, f"https://example.com/{sheet_id}")

    def test_sec_requests_use_only_an_operator_supplied_contact(self):
        url = "https://www.sec.gov/files/company_tickers.json"
        with tempfile.TemporaryDirectory() as folder:
            live = edgar_live.Gate5Live(Path(folder) / "live")
            filings = events.Sec(Path(folder) / "filings", 6, 10, time.time() + 30)
            requests = (
                lambda: activism.fetch(url, folder, 7),
                lambda: live.get(url),
                lambda: filings.get(url),
                lambda: us_companies.sec_get(url),
            )
            for bad_contact in ("", "owner@example.org\r\nInjected: value"):
                with patch.dict("os.environ", {"MICROCAP_SEC_CONTACT": bad_contact}), \
                    patch.object(urllib.request, "urlopen") as open_url:
                    for fetch in requests:
                        with self.assertRaisesRegex(ValueError, "MICROCAP_SEC_CONTACT"):
                            fetch()
                    open_url.assert_not_called()
            with patch.dict("os.environ", {"MICROCAP_SEC_CONTACT": "owner@example.org"}), \
                patch.object(urllib.request, "urlopen", side_effect=lambda *args, **kwargs: io.BytesIO(b"{}")) as open_url:
                for fetch in requests:
                    fetch()
                self.assertEqual(len(open_url.call_args_list), 4)
                for call in open_url.call_args_list:
                    self.assertEqual(call.args[0].get_header("User-agent"), "microcap-leads/1 owner@example.org")
