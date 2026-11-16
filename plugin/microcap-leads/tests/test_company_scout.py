"""Offline checks for I4's capped first pass and deferred sibling handling."""
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/microcap-leads/scripts"))
import snowball  # noqa: E402


class SchedulerTest(unittest.TestCase):
    def test_default_keeps_all_sibling_first_passes(self):
        calls = []

        def read_sub(sub, after, ds, stats, spacing, emit, save, **kw):
            calls.append((sub, kw["first_pass_requests"]))
            stats["requests"] += kw["first_pass_requests"]
            ds["first_pass_done"] = True
            return False

        company = {"ticker": "TEST", "source": "history", "status": "queued", "subs": {}}
        row = {"ticker": "TEST", "name": "Test Inc"}
        state = {"after": 1}
        stats = {"requests": 0}
        args = SimpleNamespace(first_pass_requests=40, company_first_pass_requests=0,
                               spacing=1.5, full_max=2000, max_trees=12, no_ticker_search=True)
        found = {"TEST": ["TEST", "TEST_stock"]}
        checked = {s.lower(): {"ok": True, "v": snowball.collect.COLLISION_CHECK_VERSION} for s in found["TEST"]}
        with patch.object(snowball.reddit_depth, "read_sub", read_sub):
            snowball.read_company(company, row, state, stats, args, "unused", found, checked, io.StringIO(), lambda: None)
        self.assertEqual(calls, [("TEST", 40), ("TEST_stock", 40)])

    def test_cap_defers_unread_sibling_then_rest_reads_it(self):
        calls = []

        def read_sub(sub, after, ds, stats, spacing, emit, save, **kw):
            calls.append((sub, kw["first_pass_requests"]))
            stats["requests"] += kw["first_pass_requests"] or 1
            if kw["first_pass_requests"]:
                ds["first_pass_done"] = True
                return False
            return True

        company = {"ticker": "TEST", "source": "history", "status": "queued", "subs": {}}
        row = {"ticker": "TEST", "name": "Test Inc"}
        state = {"after": 1}
        stats = {"requests": 0}
        args = SimpleNamespace(first_pass_requests=40, company_first_pass_requests=24,
                               spacing=1.5, full_max=2000, max_trees=12, no_ticker_search=True)
        found = {"TEST": ["TEST", "TEST_stock"]}
        checked = {s.lower(): {"ok": True, "v": snowball.collect.COLLISION_CHECK_VERSION} for s in found["TEST"]}
        with patch.object(snowball.reddit_depth, "read_sub", read_sub):
            snowball.read_company(company, row, state, stats, args, "unused", found, checked, io.StringIO(), lambda: None)
            self.assertEqual(calls, [("TEST", 24)])
            self.assertEqual(company["status"], "first_pass")
            self.assertNotIn("TEST_stock", company["subs"])
            snowball.read_company(company, row, state, stats, args, "unused", found, checked, io.StringIO(),
                                  lambda: None, mode="rest")
        self.assertEqual(calls, [("TEST", 24), ("TEST", 0), ("TEST_stock", 0)])
        self.assertEqual(company["status"], "done")
        self.assertEqual(company["subs"]["TEST_stock"]["status"], "done")


if __name__ == "__main__":
    unittest.main()
