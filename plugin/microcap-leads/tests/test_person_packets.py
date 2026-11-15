"""A shadow packet must retain every source ID and keep person scopes separate."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "microcap-leads" / "scripts"))
import person_packets  # noqa: E402


class PacketTest(unittest.TestCase):
    def test_lossless_same_site_person_and_company(self):
        rows = [
            {"id": "p1", "venue": "reddit", "author": "Holder", "ticker_hint": "ABC", "text": "I own shares."},
            {"id": "p2", "venue": "reddit", "author": "Holder", "ticker_hint": "ABC", "text": "The board broke its product promise."},
            {"id": "p3", "venue": "reddit", "author": "Holder", "ticker_hint": "XYZ", "text": "I own shares."},
            {"id": "p4", "venue": "stocktwits", "author": "Holder", "ticker_hint": "ABC", "text": "I own shares."},
        ]
        packets, summary = person_packets.build(rows)
        self.assertEqual(summary["packets"], 3)
        self.assertEqual(summary["distinct_packet_post_ids"], 4)
        self.assertEqual({x for p in packets for x in p["post_ids_in_review_order"]}, {"p1", "p2", "p3", "p4"})
        self.assertEqual(next(p for p in packets if p["venue"] == "reddit" and p["ticker"] == "ABC")["post_count"], 2)
        self.assertTrue(all("quality" not in p and "contact_priority" not in p for p in packets))


if __name__ == "__main__":
    unittest.main()
