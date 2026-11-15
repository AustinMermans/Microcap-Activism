"""Stockhouse challenges must not consume an entire collection window."""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/leads-collect-agent/scripts"))
import _tool  # noqa: E402


class StockhouseCircuitTest(unittest.TestCase):
    def test_two_blocked_probes_cool_venue_only(self):
        ctx = object.__new__(_tool.Ctx)
        ctx.site = "stockhouse"
        ctx.deadline = time.time() + 60
        ctx.req_cap_site = 0
        ctx.req_cap_call = 0
        ctx.call_start_requests = 0
        ctx.stats = {"requests": 2, "blocked": 2}
        self.assertEqual(ctx.left(), "venue_blocked")
        ctx.stats["ok"] = 1
        self.assertIsNone(ctx.left())
        ctx.site = "tradingview"
        ctx.stats.pop("ok")
        self.assertIsNone(ctx.left())

    def test_challenged_page_has_no_same_url_retry(self):
        calls = []

        def fake_fetch(url, venue, stats, **kwargs):
            calls.append((url, venue, kwargs.get("retries")))
            stats["blocked"] = stats.get("blocked", 0) + 1
            return 403, "challenge"

        rows = [{"ticker": "ABC"}, {"ticker": "XYZ"}]
        with patch.object(_tool.boards, "fetch", fake_fetch):
            _tool.boards.stockhouse(rows, lambda _: None, "2026-01-01", 1, {})
        self.assertEqual([c[2] for c in calls], [1, 1])


if __name__ == "__main__":
    unittest.main()
