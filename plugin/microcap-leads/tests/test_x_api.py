"""The optional X gate must re-fetch an original post or fail closed."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "leads-verify" / "scripts"))
import x_api  # noqa: E402
import verify_leads  # noqa: E402


class XApiTests(unittest.TestCase):
    def test_lookup_requires_separate_explicit_budget(self):
        self.assertFalse(x_api.permitted_lookup(0, 0))
        self.assertTrue(x_api.permitted_lookup(0, 0.015))
        self.assertFalse(x_api.permitted_lookup(1, 0.015))

    def test_parser_prefers_full_note_and_requires_id_author_date(self):
        data = {"data": {"id": "123", "author_id": "7", "created_at": "2026-11-15T00:00:00Z",
                         "text": "short", "note_post": {"text": "Full management grievance"}},
                "includes": {"users": [{"id": "7", "username": "holder"}]}}
        self.assertEqual(x_api.parse_live(data, "123"),
                         ("Full management grievance", "2026-11-15T00:00:00Z", "holder", "live: X API Post lookup"))
        self.assertIsNone(x_api.parse_live(data, "124"))
        self.assertIsNone(x_api.parse_live({"data": data["data"]}, "123"))

    def test_missing_token_and_invalid_id_fail_without_request(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(x_api.urllib.request, "urlopen") as open_url:
            self.assertIsNone(x_api.live_copy({"id": "x:123", "venue": "x"}))
            self.assertIsNone(x_api.live_copy({"id": "x:123/elsewhere", "venue": "x"}))
            open_url.assert_not_called()

    def test_lookup_uses_original_id_and_no_token_in_url(self):
        body = {"data": {"id": "123", "author_id": "7", "created_at": "2026-11-15T00:00:00Z",
                         "text": "board grievance"},
                "includes": {"users": [{"id": "7", "username": "holder"}]}}
        with patch.dict("os.environ", {"X_BEARER_TOKEN": "secret-token"}), \
             patch.object(x_api.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(body).encode())) as open_url:
            result = x_api.live_copy({"id": "x:123", "venue": "x"})
        self.assertEqual(result[0], "board grievance")
        req = open_url.call_args.args[0]
        self.assertIn("/2/tweets/123?", req.full_url)
        self.assertNotIn("secret-token", req.full_url)

    def test_verifier_dispatches_x_to_original_post_lookup(self):
        expected = ("text", "2026-11-15T00:00:00Z", "holder", "live: X API Post lookup")
        with patch.object(verify_leads.x_api, "live_copy", return_value=expected) as lookup:
            self.assertEqual(verify_leads.live_copy({"id": "x:123", "venue": "x"}), expected)
            lookup.assert_called_once_with({"id": "x:123", "venue": "x"})


if __name__ == "__main__":
    unittest.main()
