"""Original-post re-fetch for opt-in X candidates. Fails closed without API access."""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

LOOKUP_RESERVE_USD = 0.015  # one Post and one expanded User at documented pay-per-use rates


def permitted_lookup(attempts, max_usd):
    return max_usd > 0 and (attempts + 1) * LOOKUP_RESERVE_USD <= max_usd + 1e-9


def parse_live(payload, post_id):
    post = payload.get("data") or {}
    if str(post.get("id")) != post_id:
        return None
    users = {str(u.get("id")): u.get("username") for u in (payload.get("includes") or {}).get("users") or []}
    author = users.get(str(post.get("author_id")))
    text = (post.get("note_post") or {}).get("text") or post.get("text")
    date = post.get("created_at")
    if not (author and text and date):
        return None
    return text, date, author, "live: X API Post lookup"


def live_copy(rec):
    post_id = str(rec.get("id", "")).removeprefix("x:")
    if rec.get("venue") != "x" or not re.fullmatch(r"[0-9]{1,19}", post_id):
        return None
    token = os.environ.get("X_BEARER_TOKEN")
    if not token:
        return None
    query = urllib.parse.urlencode({"tweet.fields": "created_at,author_id,note_post",
                                    "expansions": "author_id", "user.fields": "username"})
    req = urllib.request.Request(f"https://api.x.com/2/tweets/{post_id}?{query}",
                                 headers={"Authorization": "Bearer " + token,
                                          "User-Agent": "microcap-leads-live-verify/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return parse_live(json.load(response), post_id)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
