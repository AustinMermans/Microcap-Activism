"""The two-pass collector keeps a bounded, usable depth plan without sklearn."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "leads-collect-agent" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import stocktwits_scout  # noqa: E402


class StocktwitsScoutTest(unittest.TestCase):
    def test_missing_ranker_uses_current_rule_cues(self):
        pages = {}
        for i in range(60):
            body = "management" if i < 10 else "management misled us about a contract and my shares" if i < 50 else "price chart"
            pages[f"T{i:02d}"] = [{"text": body}]
        with patch.object(stocktwits_scout.ranker, "score", side_effect=RuntimeError("model unavailable")):
            selected, cues = stocktwits_scout.select(pages)
        self.assertEqual(len(selected), 50)
        self.assertTrue(all(cues[t]["max_ranker"] is None for t in selected))
        self.assertTrue(all(t in selected for t in ("T10", "T49")))
        self.assertTrue(all(t not in selected for t in ("T50", "T59")))


if __name__ == "__main__":
    unittest.main()
