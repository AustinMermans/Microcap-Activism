"""Opt-in, cost-bounded X source probe. No API call without --execute and a token.

This only collects candidate posts. It does not qualify people or bypass the
plugin's judge, live hard gates, independent QA, or human contact review.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

POST_USD = 0.005
USER_USD = 0.010
MAX_PAGE = 100
CASHTAG = re.compile(r"(?<![A-Za-z0-9])\$([A-Za-z]{1,5})\b", re.I)
OWNER = '("my shares" OR "I own" OR "I am long" OR "as a shareholder" OR "we shareholders")'
ACTION = '(board OR management OR CEO OR CFO OR governance OR compensation OR "related party" OR promised)'
ISSUE = '(shareholders OR proxy OR vote OR "my shares" OR "executive pay")'
LEGAL_SUFFIX = re.compile(r"(?:,?\s+(?:inc\.?|corp(?:oration)?\.?|ltd\.?|limited|plc|co\.?))+$", re.I)
SECURITY_SUFFIX = re.compile(r"\s+(?:common stock|common shares|ordinary shares)(?:,?\s+class [a-z])?\.?$", re.I)


def issuer_phrase(name):
    """Use only a distinctive multiword issuer name, never a bare ticker."""
    phrase = SECURITY_SUFFIX.sub("", str(name).strip())
    phrase = LEGAL_SUFFIX.sub("", phrase).strip(" ,.")
    if len(phrase.split()) < 2 or len(phrase) < 8 or '"' in phrase:
        return None
    return phrase


def query_groups(tickers, size=5):
    clean = []
    for ticker in tickers:
        t = str(ticker).strip().upper()
        if not re.fullmatch(r"[A-Z]{1,5}", t):
            raise ValueError(f"invalid ticker: {ticker!r}")
        if t not in clean:
            clean.append(t)
    for i in range(0, len(clean), size):
        group = clean[i:i + size]
        stock = "(" + " OR ".join("$" + t for t in group) + ")"
        yield group, [f"{stock} {OWNER} {ACTION} -is:retweet lang:en",
                      f"{stock} {ACTION} {ISSUE} -is:retweet lang:en"]


def permitted_page(remaining_usd, desired=25):
    """Reserve the worst case of one Post and one author User per result."""
    return min(MAX_PAGE, desired, int((remaining_usd + 1e-9) / (POST_USD + USER_USD)))


def parse_page(payload, group, names=None):
    users = {str(u.get("id")): u.get("username") for u in (payload.get("includes") or {}).get("users") or []}
    allowed = set(group)
    rows = []
    for post in payload.get("data") or []:
        username = users.get(str(post.get("author_id")))
        text = (post.get("note_post") or {}).get("text") or post.get("text") or ""
        if not (post.get("id") and post.get("created_at") and username and text):
            continue
        found = {tag.upper() for tag in CASHTAG.findall(text)} & allowed
        for ticker, name in (names or {}).items():
            if ticker in allowed and name and re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", text, re.I):
                found.add(ticker)
        for ticker in sorted(found):
            rows.append({"id": "x:" + str(post["id"]), "venue": "x", "collector": "x_search",
                         "url": f"https://x.com/{username}/status/{post['id']}", "text": text,
                         "author": username, "date": post["created_at"], "ticker_hint": ticker,
                         "name_hint": (names or {}).get(ticker),
                         "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return rows


def request_page(token, mode, query, start_time, limit):
    url = "https://api.x.com/2/tweets/search/" + ("all" if mode == "all" else "recent")
    params = {"query": query, "start_time": start_time, "max_results": str(limit),
              "post.fields": "created_at,author_id,note_post,entities,lang",
              "expansions": "author_id", "user.fields": "username", "sort_order": "relevancy"}
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"Authorization": "Bearer " + token, "User-Agent": "microcap-leads-source-probe/1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        # Never include request headers or the bearer token in errors/logs.
        raise RuntimeError(f"X API HTTP {exc.code}; stop and inspect the developer console") from None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", type=Path, help="state.py pick plan; use its public StockTwits issuer order")
    ap.add_argument("--universe", type=Path, help="screened universe.json; enables exact issuer-name queries")
    ap.add_argument("--tickers", help="comma-separated screened ticker override")
    ap.add_argument("--limit-tickers", type=int, default=10)
    ap.add_argument("--mode", choices=("recent", "all"), default="recent")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--max-usd", type=float, default=0.0)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--stats-out", type=Path, help="write plugin collector counters for the loop ledger")
    ap.add_argument("--execute", action="store_true", help="authorize requests up to --max-usd")
    args = ap.parse_args()
    if not args.plan and not args.tickers:
        ap.error("give --plan or --tickers")
    if args.days < 1 or (args.mode == "recent" and args.days > 7):
        ap.error("recent search covers at most seven days; use --mode all for a longer window")
    if args.limit_tickers < 1 or args.max_usd < 0:
        ap.error("limit-tickers must be positive and max-usd nonnegative")
    plan = json.loads(args.plan.read_text(encoding="utf-8")) if args.plan else {}
    selected = (args.tickers.split(",") if args.tickers else
                (plan.get("sites", {}).get("stocktwits") or {}).get("tickers") or [])[:args.limit_tickers]
    selected = list(dict.fromkeys(str(t).strip().upper() for t in selected))
    if not selected:
        ap.error("no tickers selected")
    names = {}
    if args.universe:
        universe = json.loads(args.universe.read_text(encoding="utf-8"))
        screened = {str(r.get("ticker", "")).upper(): issuer_phrase(r.get("name", ""))
                    for r in universe.get("rows", [])}
        selected = [t for t in selected if t.upper() in screened]
        names = {t.upper(): screened[t.upper()] for t in selected if screened[t.upper()]}
        if not selected:
            ap.error("no selected tickers found in the screened universe")
    groups = list(query_groups(selected))
    queries = [(g, q) for g, qs in groups for q in qs] + [
        ([ticker], f'"{name}" {ACTION} {ISSUE} -is:retweet lang:en')
        for ticker, name in names.items()]
    max_chars = 1024 if args.mode == "all" else 512
    if any(len(q) > max_chars for _, q in queries):
        ap.error("query exceeds X API self-serve length limit")
    preview = {"mode": args.mode, "days": args.days, "selected_tickers": selected,
               "queries": [q for _, q in queries], "max_usd": args.max_usd,
               "cost_model": {"post_usd": POST_USD, "user_usd": USER_USD, "reserve_per_result": POST_USD + USER_USD}}
    if not args.execute:
        print(json.dumps({"dry_run": True, **preview}, indent=2))
        return
    token = os.environ.get("X_BEARER_TOKEN")
    if not token:
        ap.error("set X_BEARER_TOKEN locally; do not put the token in arguments or a file")
    if args.max_usd < 10 * (POST_USD + USER_USD):
        ap.error("max-usd is too small for the X API minimum page size and conservative cost reserve")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Leave a minute of margin so a seven-day recent query is still inside the
    # endpoint's rolling window when the request reaches X.
    start_time = (datetime.now(timezone.utc) - timedelta(days=args.days) + timedelta(minutes=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
    seen = set()
    spent_upper, requests, posts_read, users_read, candidates = 0.0, 0, 0, 0, 0
    stopped_reason = None
    with args.out.open("w", encoding="utf-8") as stream:
        for group, query in queries:
            limit = permitted_page(args.max_usd - spent_upper)
            if limit < 10:
                stopped_reason = "estimated_search_budget_exhausted"
                break
            try:
                payload = request_page(token, args.mode, query, start_time, limit)
            except (RuntimeError, urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                stopped_reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
                break
            requests += 1
            posts = payload.get("data") or []
            users = (payload.get("includes") or {}).get("users") or []
            posts_read += len(posts)
            users_read += len(users)
            spent_upper += POST_USD * len(posts) + USER_USD * len(users)
            for row in parse_page(payload, group, names):
                key = (row["id"], row["ticker_hint"])
                if key not in seen:
                    seen.add(key)
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                    candidates += 1
            stream.flush()
    stats = {**preview, "dry_run": False, "requests": requests, "posts_read": posts_read,
             "users_read": users_read, "candidate_occurrences": candidates,
             "raw_items_seen": posts_read, "raw_item_pages": requests, "written": candidates,
             "estimated_max_charged_usd": round(spent_upper, 4),
             "stopped_reason": stopped_reason,
             "note": "No qualification or delivery; X billing may differ, check Developer Console"}
    args.out.with_suffix(".stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    if args.stats_out:
        args.stats_out.parent.mkdir(parents=True, exist_ok=True)
        args.stats_out.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in stats.items() if k != "queries"}))


if __name__ == "__main__":
    main()
