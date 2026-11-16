"""Early judge work is reused only for an exact post in the final shortlist."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "microcap-leads" / "scripts"))
import early_review  # noqa: E402
import run_metrics  # noqa: E402


def row(i, text):
    return {"id": f"stocktwits:{i}", "venue": "stocktwits", "author": f"person{i}",
            "ticker_hint": "TEST", "name_hint": "Test Corp", "text": text}


class EarlyReviewTest(unittest.TestCase):
    def test_partial_collector_line_is_ignored(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cand_stocktwits.jsonl"
            path.write_bytes((json.dumps(row(1, "full")) + "\n" + '{"id":"unfinished').encode("utf-8"))
            self.assertEqual([r["id"] for r in early_review.jsonl(path)], ["stocktwits:1"])

    def test_reconcile_preserves_every_final_post_and_reuses_exact_verdict(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp)
            loop = run / "loop_1"
            preview = loop / "early_review"
            pc = preview / "chunks"
            chunks = loop / "chunks"
            pc.mkdir(parents=True)
            chunks.mkdir()
            (preview / "summary.json").write_text('{"selected":2}', encoding="utf-8")
            before = [row(1, "A current holder grievance"), row(2, "Old version of a post")]
            final = [before[0], row(2, "Edited version of a post"), row(3, "New final post")]
            early_review.write_jsonl(pc / "chunk_0_full.jsonl", before)
            (pc / "chunk_0.json").write_text(json.dumps([{"i": i, "ticker": "TEST", "text": r["text"]}
                                                          for i, r in enumerate(before)]), encoding="utf-8")
            (pc / "verdict_0.json").write_text(json.dumps({"n": 2, "keeps": [{"i": 0, "quote": "holder grievance",
                                                                                  "owner_score": 5, "crit_score": 4}]}), encoding="utf-8")
            early_review.write_jsonl(chunks / "chunk_0_full.jsonl", final)
            early_review.write_jsonl(loop / "candidates.jsonl", final)
            (chunks / "chunk_0.json").write_text(json.dumps([{"i": i, "ticker": "TEST", "text": r["text"]}
                                                        for i, r in enumerate(final)]), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                early_review.reconcile(SimpleNamespace(run=str(run), loop=1, chunk_size=150))
            summary = json.loads((preview / "reconcile.json").read_text(encoding="utf-8"))
            self.assertEqual((summary["final_posts"], summary["reused"], summary["remaining_to_judge"]), (3, 1, 2))
            self.assertEqual(summary["remaining_chunk_sizes"], [2])
            self.assertTrue(summary["final_post_ids_preserved"])
            self.assertEqual(len(list(chunks.glob("chunk_*.json"))), 2)
            reused_verdict = json.loads((chunks / "verdict_1.json").read_text(encoding="utf-8"))
            self.assertEqual(reused_verdict["keeps"][0]["quote"], "holder grievance")
            self.assertEqual([r["id"] for r in early_review.jsonl(chunks / "chunk_0_full.jsonl")],
                             ["stocktwits:2", "stocktwits:3"])
            self.assertEqual([r["id"] for r in early_review.jsonl(chunks / "chunk_1_full.jsonl")],
                             ["stocktwits:1"])
            counts = run_metrics.early_review_counts(run)
            self.assertEqual((counts["status"], counts["preview_reads"], counts["reused_final_reads"], counts["extra_reads"]),
                             ("complete", 2, 1, 1))


if __name__ == "__main__":
    unittest.main()
