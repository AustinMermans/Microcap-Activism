"""Offline checks for the opt-in X source probe; never sends an API request."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "leads-collect" / "scripts"))
import x_search as x  # noqa: E402


class XSourceProbeTests(unittest.TestCase):
    def test_grouped_queries_are_screened_and_bounded(self):
        groups = list(x.query_groups(["wrap", "WRAP", "VUZI", "GPRO"]))
        self.assertEqual(len(groups), 1)
        tickers, queries = groups[0]
        self.assertEqual(tickers, ["WRAP", "VUZI", "GPRO"])
        self.assertEqual(len(queries), 2)
        self.assertTrue(all("$WRAP" in q and "-is:retweet" in q for q in queries))
        with self.assertRaises(ValueError):
            list(x.query_groups(["WRAP OR spam"]))

    def test_cost_reserve_cannot_overrun_minimum_page(self):
        self.assertEqual(x.permitted_page(0.149), 9)
        self.assertEqual(x.permitted_page(0.15), 10)
        self.assertEqual(x.permitted_page(0.375), 25)
        self.assertEqual(x.permitted_page(2.0, desired=500), 100)

    def test_parse_requires_matching_cashtag_and_author(self):
        payload = {
            "includes": {"users": [{"id": "1", "username": "shareholder"}]},
            "data": [
                {"id": "101", "author_id": "1", "created_at": "2026-11-15T00:00:00Z",
                 "text": "I own $wrap and want the board to explain the vote."},
                {"id": "102", "author_id": "1", "created_at": "2026-11-15T00:00:00Z",
                 "text": "I own $NOPE."},
                {"id": "103", "author_id": "missing", "created_at": "2026-11-15T00:00:00Z",
                 "text": "I own $WRAP."},
                {"id": "104", "author_id": "1", "created_at": "2026-11-15T00:00:00Z",
                 "text": "Wrap Technologies shareholders should question the board."},
            ],
        }
        rows = x.parse_page(payload, ["WRAP"], {"WRAP": "Wrap Technologies"})
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["id"], "x:101")
        self.assertEqual(rows[0]["ticker_hint"], "WRAP")
        self.assertEqual(rows[0]["url"], "https://x.com/shareholder/status/101")
        self.assertEqual(rows[1]["id"], "x:104")

    def test_issuer_phrase_removes_legal_suffix_but_rejects_short_name(self):
        self.assertEqual(x.issuer_phrase("Wrap Technologies, Inc."), "Wrap Technologies")
        self.assertEqual(x.issuer_phrase("Actuate Therapeutics, Inc. Common stock"), "Actuate Therapeutics")
        self.assertIsNone(x.issuer_phrase("Apple Inc."))

    def test_cli_dry_run_does_not_create_output(self):
        script = Path(x.__file__)
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "candidates.jsonl"
            result = subprocess.run(
                [sys.executable, str(script), "--tickers", "WRAP,VUZI", "--max-usd", "1",
                 "--out", str(out)], check=True, text=True, capture_output=True)
            preview = json.loads(result.stdout)
            self.assertTrue(preview["dry_run"])
            self.assertEqual(preview["selected_tickers"], ["WRAP", "VUZI"])
            self.assertFalse(out.exists())

    def test_cli_uses_screened_issuer_names(self):
        script = Path(x.__file__)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            universe = root / "universe.json"
            universe.write_text(json.dumps({"rows": [
                {"ticker": "WRAP", "name": "Wrap Technologies, Inc."},
                {"ticker": "VUZI", "name": "Vuzix Corporation"}]}), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(script), "--tickers", "WRAP,NOPE", "--universe", str(universe),
                 "--max-usd", "1", "--out", str(root / "posts.jsonl")],
                check=True, text=True, capture_output=True)
            preview = json.loads(result.stdout)
            self.assertEqual(preview["selected_tickers"], ["WRAP"])
            self.assertTrue(any('"Wrap Technologies"' in q for q in preview["queries"]))
            self.assertTrue(all("NOPE" not in q for q in preview["queries"]))

    def test_execute_reserves_resource_cost_and_writes_collector_stats(self):
        posts = [{"id": str(100 + i), "author_id": str(i), "created_at": "2026-11-15T00:00:00Z",
                  "text": "$WRAP shareholder wants a board answer"} for i in range(10)]
        users = [{"id": str(i), "username": f"holder{i}"} for i in range(10)]
        payload = {"data": posts, "includes": {"users": users}}
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "cand_x.jsonl"
            stats_out = Path(directory) / "collect_stats" / "x.json"
            argv = ["x_search.py", "--tickers", "WRAP", "--max-usd", "0.15", "--out", str(out),
                    "--stats-out", str(stats_out), "--execute"]
            with patch.object(sys, "argv", argv), patch.dict("os.environ", {"X_BEARER_TOKEN": "test-token"}), \
                 patch.object(x, "request_page", return_value=payload) as request, \
                 contextlib.redirect_stdout(io.StringIO()):
                x.main()
            self.assertEqual(request.call_count, 1)
            self.assertEqual(len(out.read_text(encoding="utf-8").splitlines()), 10)
            stats = json.loads(stats_out.read_text(encoding="utf-8"))
            self.assertEqual(stats["requests"], 1)
            self.assertEqual(stats["written"], 10)
            self.assertEqual(stats["estimated_max_charged_usd"], 0.15)

    def test_api_failure_writes_partial_run_stats_without_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "cand_x.jsonl"
            stats_out = Path(directory) / "collect_stats" / "x.json"
            argv = ["x_search.py", "--tickers", "WRAP", "--max-usd", "0.15", "--out", str(out),
                    "--stats-out", str(stats_out), "--execute"]
            with patch.object(sys, "argv", argv), patch.dict("os.environ", {"X_BEARER_TOKEN": "secret-token"}), \
                 patch.object(x, "request_page", side_effect=RuntimeError("X API HTTP 429; stop and inspect the developer console")), \
                 contextlib.redirect_stdout(io.StringIO()):
                x.main()
            stats = json.loads(stats_out.read_text(encoding="utf-8"))
            self.assertEqual(stats["requests"], 0)
            self.assertEqual(stats["written"], 0)
            self.assertIn("HTTP 429", stats["stopped_reason"])
            self.assertNotIn("secret-token", stats_out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
