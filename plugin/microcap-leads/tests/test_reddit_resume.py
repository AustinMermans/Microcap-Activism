"""Archive failures must leave a usable cursor for the next collection pass."""
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "leads-collect-agent" / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "leads-collect" / "scripts"))
import _tool  # noqa: E402
import collect  # noqa: E402
import reddit_depth  # noqa: E402


class FakeContext:
    def __init__(self):
        self.cursors = {}
        self.site_plan = {"snowball_full": ["ABAT"]}
        self.run = "missing-run"
        self.days = 90
        self.stats = {}
        self.marks = []

    def line_writer(self):
        return io.StringIO()

    def mark(self, *args):
        self.marks.append(args)


class RedditResumeTest(unittest.TestCase):
    def test_market_page_failure_does_not_advance_oldest_cursor(self):
        stats = {"last_http_error": "422"}
        with patch.object(collect, "get_json", return_value=None):
            collect._reddit_sub_pages("smallcapstocks", 3, 12345, None, "2026-08-17", {}, {}, io.StringIO(), stats)
        self.assertNotIn("per_sub_oldest", stats)
        self.assertEqual(stats["subs_fetch_failed"][0]["before"], 12345)
        self.assertEqual(stats["subs_fetch_failed"][0]["error"], "422")

    def test_incomplete_company_depth_resumes_before_full_done(self):
        ctx = FakeContext()
        seen_states = []

        def read_company(_rows, _out, _days, stats, _pages, **kw):
            states = kw["depth_state"]
            seen_states.append(states)
            states.setdefault("ABAT_STOCK", {"complete": False})["complete"] = len(seen_states) == 2
            stats.setdefault("subs", {})["ABAT"] = ["ABAT_STOCK"]
            stats.setdefault("subs_read", {})["ABAT"] = ["ABAT_STOCK"]

        with patch.object(_tool.collect, "company_subs", side_effect=read_company):
            _tool.pull_company_subs(ctx, {"ticker": "ABAT", "name": "American Battery Technology Company"}, 3, False)
            self.assertNotIn("ABAT", ctx.cursors["full_done"])
            self.assertTrue(ctx.marks[-1][2])
            _tool.pull_company_subs(ctx, {"ticker": "ABAT", "name": "American Battery Technology Company"}, 3, False)
        self.assertIs(seen_states[0], seen_states[1])
        self.assertIn("ABAT", ctx.cursors["full_done"])
        self.assertFalse(ctx.marks[-1][2])

    def test_company_collector_reuses_depth_cursor(self):
        row = {"ticker": "ABAT", "name": "American Battery Technology Company"}
        stats, checked, found, depth = {}, {}, {}, {}
        seen = []

        def read_sub(_sub, _after, ds, _stats, _spacing, _emit):
            seen.append(ds)
            ds["complete"] = len(seen) == 2
            return ds["complete"]

        with patch.object(collect, "discover_subs", return_value=["ABAT_STOCK"]), \
             patch.object(collect, "collision_check", return_value=(True, 2, 2)), \
             patch.object(reddit_depth, "read_sub", side_effect=read_sub):
            for _ in range(2):
                collect.company_subs([row], io.StringIO(), 90, stats, 3, checked=checked,
                                     full=True, found=found, depth_state=depth)
        self.assertIs(seen[0], seen[1])
        self.assertTrue(depth["ABAT_STOCK"]["complete"])


if __name__ == "__main__":
    unittest.main()
