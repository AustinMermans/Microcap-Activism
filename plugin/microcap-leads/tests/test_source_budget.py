"""Exploration budget grows only after a source proves qualified-lead yield."""

import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "microcap-leads" / "scripts"))
import state  # noqa: E402
import registry  # noqa: E402


class SourceBudgetTest(unittest.TestCase):
    def test_generic_reddit_remains_exploratory_until_qa_yield(self):
        reg = {"sources": {
            "reddit:r/pennystocks": {"kind": "subsite", "site": "reddit_archive", "leads": 0},
            "company_subs:r/MVIS": {"kind": "subsite", "site": "company_subs", "leads": 5},
        }}
        self.assertEqual(state.reddit_page_budget(reg), 20)
        reg["sources"]["reddit:r/pennystocks"]["leads"] = 1
        self.assertEqual(state.reddit_page_budget(reg), 100)
        reg["sources"]["reddit:r/pennystocks"]["leads"] = 5
        self.assertEqual(state.reddit_page_budget(reg), 400)

    def test_allocator_never_exceeds_small_page_budget(self):
        reg = {"sources": {f"reddit:r/sub{i}": {"kind": "subsite", "site": "reddit_archive", "name": f"sub{i}",
                                                 "state": "candidate", "leads": 0, "keeps": 0, "requests": 0}
                           for i in range(26)}}
        for budget in (1, 2, 3, 10, 20, 40):
            pages, explore, _ = registry.allocate(reg, budget, "new-user")
            self.assertLessEqual(sum(pages.values()), budget)
            self.assertTrue(set(explore).issubset(pages))


if __name__ == "__main__":
    unittest.main()
