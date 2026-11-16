"""A ticker-shaped place name must not turn an unrelated subreddit into a company source."""
import sys
import tempfile
import unittest
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "leads-collect" / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "microcap-leads" / "scripts"))
import collect  # noqa: E402
import registry  # noqa: E402


class CompanySubCollisionTest(unittest.TestCase):
    def test_ticker_shaped_city_name_is_not_company_evidence(self):
        row = {"ticker": "MAIA", "name": "MAIA Biotechnology Inc."}
        self.assertFalse(collect.mentions_company("MAIA is a city near Porto.", row, "Maia_City"))
        self.assertTrue(collect.mentions_company("$MAIA holders are discussing the vote.", row, "Maia_City"))
        self.assertTrue(collect.mentions_company("MAIA shares fell after earnings.", row, "Maia_City"))
        self.assertTrue(collect.mentions_company("MAIA Biotechnology announced results.", row, "Maia_City"))
        self.assertTrue(collect.mentions_company("MAIA holders are discussing the vote.", row, "MAIA"))

    def test_exact_ticker_subreddit_can_be_a_profession(self):
        row = {"ticker": "CISO", "name": "CISO Global Inc."}
        self.assertFalse(collect.mentions_company("The CISO role reports to the CEO.", row, "ciso"))
        self.assertFalse(collect.mentions_company("CISO certification paths", row, "ciso"))
        self.assertFalse(collect.mentions_company("The CISO shares experience with the team.", row, "ciso"))
        self.assertTrue(collect.mentions_company("$CISO shareholders voted no.", row, "ciso"))
        self.assertTrue(collect.mentions_company("CISO shares fell after earnings.", row, "ciso"))
        self.assertTrue(collect.mentions_company("CISO Global announced results.", row, "ciso"))

    def test_old_accepted_cache_rechecks_and_new_rejection_persists(self):
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "sources.json")
            reg, _ = registry.load_register(path)
            key, _ = registry.add_source(reg, "company_subs", "Maia_City", "pivot")
            reg["sources"][key]["check"] = {"ok": True, "ticker": "MAIA", "hits": 3,
                                              "read": 100, "at": registry.now_iso()}
            registry.save_register(path, reg)
            found, checked = registry.sub_cache(registry.load_register(path)[0])
            self.assertNotIn("maia_city", checked)
            self.assertEqual(found, {})
            _, written = registry.merge_sub_cache(path, checked={"maia_city": {"ok": False, "ticker": "MAIA",
                                                                       "sub": "Maia_City", "hits": 0,
                                                                       "read": 100, "v": collect.COLLISION_CHECK_VERSION}})
            self.assertEqual(written, 1)
            reg, _ = registry.load_register(path)
            self.assertEqual(reg["sources"][key]["state"], "retired")
            self.assertEqual(reg["sources"][key]["check"]["v"], collect.COLLISION_CHECK_VERSION)


if __name__ == "__main__":
    unittest.main()
