"""The ranker preserves review slots for current-rule holder complaints."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np


PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "microcap-leads" / "scripts"))
import ranker  # noqa: E402


class RankerPriorityTest(unittest.TestCase):
    def test_holder_and_specific_management_grievance_can_cross_cut(self):
        rows = [
            {"id": "complaint", "text": "I own shares. Management concealed the cash shortfall and broke revenue guidance."},
            {"id": "split", "text": "Reverse split and dilution again."},
            {"id": "price", "text": "The price is down; I wonder what happens next."},
        ]
        with patch.object(ranker, "score", return_value=np.array([0.70, 0.80, 0.75])):
            kept, dropped, stats = ranker._rank_cut(rows, 0.0, 2, 2, "test")
        self.assertEqual({r["id"] for r in kept}, {"complaint", "price"})
        self.assertEqual([r["id"] for r in dropped], ["split"])
        self.assertEqual(stats["priority_weight"], 0.4)
        self.assertEqual(rows[0]["rank_score"], 0.7)


if __name__ == "__main__":
    unittest.main()
