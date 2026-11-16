"""An archive 422 must not silently terminate a valid subreddit stream."""
import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "leads-collect" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import collect  # noqa: E402


URL = "https://arctic-shift.photon-reddit.com/api/comments/search?subreddit=smallcapstocks&after=2026-08-17&limit=100"


class Response:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return json.dumps({"data": [{"id": "abc", "body": "a current holder's specific concern"}]}).encode()


class Arctic422RetryTest(unittest.TestCase):
    def test_transient_422_returns_real_page(self):
        calls = []

        def urlopen(request, timeout):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(URL, 422, "temporary", {}, io.BytesIO(b"temporary"))
            return Response()

        stats = {}
        with patch.object(collect.robots, "check", return_value=(True, "ok")), \
             patch.object(collect, "as_pace"), patch.object(collect, "as_feedback"), \
             patch.object(collect, "nap"), patch.object(collect.urllib.request, "urlopen", side_effect=urlopen):
            result = collect.get_json(URL, "microcap-leads test", stats=stats)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result["data"]), 1)
        self.assertEqual(stats["http_422"], 1)
        self.assertEqual(stats["as_422_retries"], 1)
        self.assertEqual(stats["raw_items_seen"], 1)

    def test_persistent_422_stays_a_failure(self):
        def reject(*_args, **_kwargs):
            raise urllib.error.HTTPError(URL, 422, "invalid", {}, io.BytesIO(b"invalid"))

        stats = {}
        with patch.object(collect.robots, "check", return_value=(True, "ok")), \
             patch.object(collect, "as_pace"), patch.object(collect, "nap"), \
             patch.object(collect.urllib.request, "urlopen", side_effect=reject):
            result = collect.get_json(URL, "microcap-leads test", stats=stats)
        self.assertIsNone(result)
        self.assertEqual(stats["http_422"], 3)
        self.assertEqual(stats["as_422_retries"], 3)
        self.assertGreaterEqual(stats["failed_requests"], 1)


if __name__ == "__main__":
    unittest.main()
