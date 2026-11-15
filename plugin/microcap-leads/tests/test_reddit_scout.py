"""First-run Reddit scouting uses current public posts, with a market fallback."""
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/leads-collect-agent/scripts"))
import reddit_scout  # noqa: E402


class RedditScoutTest(unittest.TestCase):
    def test_distinct_authors_beat_repeated_posts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cand_stocktwits.jsonl"
            rows = ([{"ticker_hint": "AAA", "author": "same", "text": "I own shares and the CEO hid a contract."}] * 10 +
                    [{"ticker_hint": "BBB", "author": who, "text": "I own shares and the CEO hid a contract."}
                     for who in ("one", "two")])
            path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            self.assertEqual(reddit_scout.ranked_issuers(path)[0]["ticker"], "BBB")

    def test_fresh_run_samples_market_then_scouts_current_issuers(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            loop = run / "loop_1"
            loop.mkdir()
            now = time.time()
            (loop / "plan.json").write_text(json.dumps({"loop": 1, "created": now - 120,
                                                         "deadline": now + 300}), encoding="utf-8")
            (run / "history_persons.txt").write_text("", encoding="utf-8")
            (loop / "cand_stocktwits.jsonl").write_text(json.dumps({"ticker_hint": "ABC", "author": "holder",
                                                                      "text": "I own shares; management hid its contract."}) + "\n", encoding="utf-8")
            calls = []
            with patch.object(reddit_scout._tool, "run_pull", side_effect=lambda site, *args, **kw: calls.append((site, kw))):
                reddit_scout.run(str(loop), 300, io.StringIO())
            self.assertEqual([site for site, _ in calls], ["reddit_archive", "company_subs", "reddit_archive"])
            self.assertEqual(calls[1][1]["tickers"], "ABC")
            self.assertEqual(calls[1][1]["pages"], 3)
            self.assertTrue((loop / "stages/reddit_scout.json").exists())

    def test_existing_person_history_keeps_the_current_market_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            loop = run / "loop_1"
            loop.mkdir()
            (loop / "plan.json").write_text(json.dumps({"loop": 1, "deadline": time.time() + 300}), encoding="utf-8")
            (run / "history_persons.txt").write_text("stocktwits:prior_holder\n", encoding="utf-8")
            calls = []
            with patch.object(reddit_scout._tool, "run_pull", side_effect=lambda site, *args, **kw: calls.append(site)):
                reddit_scout.run(str(loop), 300, io.StringIO())
            self.assertEqual(calls, ["reddit_archive"])
            self.assertFalse((loop / "stages/reddit_scout.json").exists())


if __name__ == "__main__":
    unittest.main()
