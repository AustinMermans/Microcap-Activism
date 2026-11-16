"""A robots or network failure cannot turn a one-page board probe into a completed ticker."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "leads-collect-agent" / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "leads-collect" / "scripts"))
import _tool  # noqa: E402
import robots  # noqa: E402


class FakeContext:
    def __init__(self):
        self.cursors = {}
        self.stats = {}
        self.cutoff = "2026-08-18T00:00:00Z"
        self.marks = []

    def write(self, _row):
        pass

    def tick(self, _ticker):
        return {"fetched": 0}

    def mark(self, *args):
        self.marks.append(args)


class BoardResumeTest(unittest.TestCase):
    def test_failed_probe_remains_eligible_and_served_probe_finishes(self):
        ctx = FakeContext()

        def failed(_rows, _write, _cutoff, _pages, stats):
            stats["robots_disallowed"] = stats.get("robots_disallowed", 0) + 1

        def served(_rows, _write, _cutoff, _pages, stats):
            stats["requests"] = stats.get("requests", 0) + 1
            stats["ok"] = stats.get("ok", 0) + 1

        row = {"ticker": "ABAT"}
        _tool.pull_board_once(ctx, row, failed, "no board")
        self.assertNotIn("ABAT", ctx.cursors["done"])
        self.assertTrue(ctx.marks[-1][2])
        _tool.pull_board_once(ctx, row, served, "no board")
        self.assertIn("ABAT", ctx.cursors["done"])
        self.assertFalse(ctx.marks[-1][2])

    def test_unreachable_robots_cache_expires_quickly(self):
        with patch.object(robots.time, "time", return_value=1000):
            self.assertFalse(robots._fresh({"at": 900, "robots": "unreachable"}))
            self.assertTrue(robots._fresh({"at": 900, "robots": "found", "groups": []}))


if __name__ == "__main__":
    unittest.main()
