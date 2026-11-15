"""Per-ticker public message boards other than StockTwits and Reddit: collectors AND live re-fetch (verify_leads imports live_copy from here,
so the collector and the gate turn a post into text with the same function and verbatim quotes survive).

Venues (all public, no login, honest User-Agent; a block is recorded and skipped, never bypassed):
  ihub        InvestorsHub. Board lookup per ticker (getboards.aspx search, board name must match the company), then the board's newest
              pages (50 posts each, ?nextStart= for older). Cloudflare challenges plain clients intermittently (about half the requests);
              a challenged request is counted as blocked and retried later at most twice, never solved. Fetched with the curl binary, because
              Python's TLS client is challenged on every request while curl is served normally about half the time.
              Live copy: boards/read_msg.aspx?message_id=N (msgMessage, msgDate, msgFromName, boardTicker).
  tradingview TradingView "minds" (per-symbol public feed): /api/v1/minds/?symbol=EXCH:T, 10-20 per page, cursor to older.
              Live copy: /api/v1/minds/<uid>/.
  bluesky     Bluesky public AppView cashtag search: app.bsky.feed.searchPosts?q=$T&sort=latest&since=... Live copy: app.bsky.feed.getPosts.
  stockhouse  Stockhouse bullboards (U.S. symbols are plain lower-case tickers; page must show NDAQ:/NYSE:/AMEX: + ticker). First page
              (about 10 newest posts). Live copy: /companies/bullboard?symbol=t&postid=N. Dates are shown without a zone; read as Vancouver time.
              Fetched with curl (Python's TLS client gets a Cloudflare challenge on every request; curl is served). Collection makes
              one attempt per ticker and cools the venue after two blocked probes with no successful page.
  bluesky note: only the newest 100 posts per cashtag inside the window; cursor paging answers 403 without login and is not worked around.
Probed and NOT usable: Yahoo Finance conversations (OpenWeb/spot.im API answers 403 Forbidden to plain clients, including the guest
authenticate call), Investing.com (Cloudflare challenge), Seeking Alpha comments (403), ADVFN share-chat for U.S. symbols (404),
public.api.bsky.app search (403; api.bsky.app works).
I3 (as O6/E3): robots.txt is checked before every request when the process enforces it (robots.enforce: collector tools, batch search);
a disallowed URL is never requested (fetch returns ROBOTS_CODE, counted robots_disallowed). iHub's robots.txt disallows the board
search (/*?searchstr=), so a board comes from a URL given with --board (found by a web search) or from the run's cursors; Stockhouse
bullboards, TradingView minds and the Bluesky AppView search are allowed. The gates' live re-fetch runs without enforcement (gates
unchanged).
"""
from __future__ import annotations
import html as htmlmod, json, os, re, shutil, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

UA = "script:microcap-leads:v0.4 (research; contact: amermans@ucsd.edu)"
CURL = shutil.which("curl") or shutil.which("curl.exe")
VENUES = ("ihub", "tradingview", "bluesky", "stockhouse")
# V2: >= 2 s between requests to iHub and to Stockhouse (V1 run 1: about 40 percent of their requests were challenged at 1.0-1.2 s)
MIN_INTERVAL = {"ihub": 2.0, "tradingview": 1.0, "bluesky": 0.35, "stockhouse": 2.0}
# V2 per-host back-off: a 403/challenge or 429 cools THAT host only (other venues keep going): BACKOFF_BASE * 2**(level-1) seconds,
# at most BACKOFF_MAX; a served request lowers the level again. Retry-After (seconds or an HTTP date) is always honoured: no request
# goes to that host before it. A Retry-After longer than MAX_RETRY_AFTER_WAIT gives the request up at once (the host stays cooled;
# a collector then reaches its deadline instead of asking again).
BACKOFF_BASE, BACKOFF_MAX, MAX_RETRY_AFTER_WAIT = 4.0, 60.0, 120.0
_last = {}
_cool = {}       # venue -> epoch seconds before which no request is sent
_level = {}      # venue -> back-off level
_lock = threading.Lock()

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "leads-verify", "scripts"))
from match_company import name_variants, match_company  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import budget  # noqa: E402
import robots  # noqa: E402  (I3, as O6/E3: robots.txt compliance for automated collection)
from budget import Deadline  # noqa: E402
ROBOTS_CODE = -9          # I3 (O6): fetch() status for a URL robots.txt disallows (no request was sent)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _bump(stats, k, n=1):
    if stats is not None:
        stats[k] = stats.get(k, 0) + n


def _raw(stats, n):
    """Count source post cards before eligibility and deduplication filters."""
    _bump(stats, "raw_items_seen", n)
    _bump(stats, "raw_item_pages")


def _pace(venue, stats=None):
    with _lock:
        now = time.time()
        nxt = max(_last.get(venue, 0) + MIN_INTERVAL.get(venue, 1.0), _cool.get(venue, 0))
        wait = nxt - now
        _last[venue] = max(now, nxt)
    if wait > 0:
        budget.nap(wait, stats)


def _retry_after(v):
    """Seconds from a Retry-After header value (delta-seconds or HTTP date); None if absent or unreadable."""
    v = (v or "").strip()
    if not v:
        return None
    if v.isdigit():
        return float(v)
    try:
        from email.utils import parsedate_to_datetime
        return max(0.0, (parsedate_to_datetime(v) - datetime.now(timezone.utc)).total_seconds())
    except Exception:
        return None


def _host_backoff(venue, stats, retry_after=None):
    """Cool one host after a 403/challenge/429 (Retry-After wins when given). Returns the seconds it is cooled for."""
    with _lock:
        if retry_after is not None:
            secs = retry_after
        else:
            lvl = _level.get(venue, 0) + 1
            _level[venue] = lvl
            secs = min(BACKOFF_MAX, BACKOFF_BASE * 2 ** (lvl - 1))
        _cool[venue] = max(_cool.get(venue, 0), time.time() + secs)
    _bump(stats, "retry_after_waits" if retry_after is not None else "host_backoffs")
    return secs


def _served(venue):
    with _lock:
        if _level.get(venue):
            _level[venue] -= 1


def _is_challenge(code, body):
    return code in (403, 503) and ("Just a moment" in body[:3000] or "cf-chl" in body[:6000] or "challenge-platform" in body[:6000])


def fetch(url, venue, stats=None, retries=3, curl=False):
    """GET with an honest UA, per-venue pacing. Returns (status, text). A Cloudflare challenge counts as 'blocked' and is retried later
    (at most `retries` attempts in all, with growing pauses); it is never solved or bypassed.
    C1: a collector's stats may carry "_deadline" (budget.py): past it, Deadline is raised.
    V2: a 403/challenge/429 cools this host only (BACKOFF_BASE doubling, <= BACKOFF_MAX; Retry-After honoured), the next attempt waits
    in _pace; 429: at most budget.TRIES_429 tries, then the request is given up and counted."""
    code, body, n429 = 0, "", 0
    ok, why = robots.check(url, stats)       # I3 (O6/E3): robots.txt (enforced in collection processes); a disallowed URL is never requested
    if not ok:
        return ROBOTS_CODE, f"robots.txt disallows ({why})"
    for attempt in range(retries):
        budget.check(stats)
        _pace(venue, stats)
        _bump(stats, "requests")
        ra = None
        try:
            if curl and CURL:
                r = subprocess.run([CURL, "-s", "-L", "--max-time", "40", "-A", UA, "-w", "\n%{http_code} %header{retry-after}", url], capture_output=True)
                out = r.stdout.decode("utf-8", "replace")
                body, _, tail = out.rpartition("\n")
                c, _, h = tail.strip().partition(" ")
                code = int(c) if c.isdigit() else 0
                ra = None if "%header" in h else _retry_after(h)
            else:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,text/html"}), timeout=40) as resp:
                    code, body = resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            code, body = e.code, e.read().decode("utf-8", "replace") if e.fp else ""
            ra = _retry_after(e.headers.get("Retry-After") if e.headers else None)
        except Exception as e:  # network error
            _bump(stats, "errors")
            code, body = 0, f"{type(e).__name__}"
            budget.nap(3, stats)
            continue
        if code == 200:
            _bump(stats, "ok")
            _served(venue)
            if stats is not None:
                stats["_consec_fail"] = 0
            return code, body
        if _is_challenge(code, body):
            _bump(stats, "blocked")
            _host_backoff(venue, stats, ra)          # this host only; the retry waits in _pace
            if ra is not None and ra > MAX_RETRY_AFTER_WAIT:
                return code, body
            continue
        if code == 429:
            n429 += 1
            _bump(stats, "rate_limited")
            _host_backoff(venue, stats, ra)
            if n429 >= budget.TRIES_429 or (ra is not None and ra > MAX_RETRY_AFTER_WAIT):
                _bump(stats, "rate_limit_gave_up")
                return code, body
            continue
        if code in (403,):
            _bump(stats, "blocked")
            _host_backoff(venue, stats, ra)
            return code, body
        if code == 503 and ra is not None:
            _host_backoff(venue, stats, ra)
        _bump(stats, f"http_{code}")
        if code in (404, 410, 400):
            return code, body
        budget.nap(3, stats)
    if code != 200 and not _is_challenge(code, body):
        budget.failed(stats)
    return code, body


def html_to_text(s):
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmlmod.unescape(s).replace("\xa0", " ")
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in s.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def _with_subject(subject, body):
    """Board posts carry a subject line the author wrote; keep it when it is not just the start of the body (iHub fills it from the body)."""
    s, b = html_to_text(subject), html_to_text(body)
    probe = re.sub(r"\W+", "", s)[:30].lower()
    if s and probe and probe not in re.sub(r"\W+", "", b).lower():
        return s + "\n" + b
    return b


def _rec(venue, pid, url, text, author, date_iso, row, **extra):
    return {"id": f"{venue}:{pid}", "venue": venue, "url": url, "text": text, "author": author, "date": date_iso, "followers": extra.pop("followers", None),
            "ticker_hint": row["ticker"], "name_hint": row["name"], "fetched_at": now_iso(), **extra}


def _iso(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).isoformat(timespec="seconds")


def _name_ok(board_name, row):
    ok, _, _ = match_company(board_name, "\u0000", row["name"])     # name evidence only; a reused ticker with another company's board fails
    return ok


# ---------------------------------------------------------------- InvestorsHub
IH = "https://investorshub.advfn.com"
_LW = re.compile(r'wire:initial-data="([^"]*)"')


def _wire(page):
    for m in _LW.finditer(page):
        try:
            yield json.loads(htmlmod.unescape(m.group(1)))
        except Exception:
            continue


def ihub_find_board(row, stats):
    t = row["ticker"].upper()
    code, page = fetch(f"{IH}/boards/getboards.aspx?searchstr={urllib.parse.quote(t)}", "ihub", stats, curl=True)
    if code == ROBOTS_CODE:
        return None, "robots"            # I3 (O6): iHub's robots.txt disallows the board search (/*?searchstr=); a board URL must come from elsewhere
    if code != 200:
        return None, f"search {code}"
    best = None
    for tr in re.findall(r"(?s)<tr>(.*?)</tr>", page):
        tk = re.search(r"<span>\s*([A-Za-z0-9.\-]+)\s*</span>", tr)
        ln = re.search(r'<a href="(/[A-Za-z0-9.\-]+-(\d+))">([^<]+)</a>', tr)
        if not tk or not ln or tk.group(1).upper() != t:
            continue
        slug, name = ln.group(1), htmlmod.unescape(ln.group(3)).strip()
        if not re.search(r"-" + re.escape(t) + r"-\d+$", slug, re.I):
            continue
        cnt = re.findall(r"<td>\s*([\d,]+)\s*</td>", tr)
        n = int(cnt[0].replace(",", "")) if cnt else 0
        if not _name_ok(name, row):
            _bump(stats, "board_name_mismatch")
            continue
        if not best or n > best[2]:
            best = (slug, name, n)
    return best, "ok" if best else "no board"


def ihub_board_posts(row, slug, cutoff, pages, stats, start=None):
    """V1: start resumes at an older page (nextStart); stats["_ihub_next"] is where to resume (None = window start reached)."""
    out, nxt = [], start
    if stats is not None:
        stats["_ihub_next"] = start
    for _ in range(pages):
        try:
            code, page = fetch(IH + slug + (f"?nextStart={nxt}" if nxt else ""), "ihub", stats, curl=True)
        except Deadline as e:
            stats["_stop"] = e         # return the pages already read; ihub() writes them and stops
            break
        if code != 200:
            break
        oldest, older = None, None
        raw_on_page = 0
        for d in _wire(page):
            name = d.get("fingerprint", {}).get("name")
            data = d.get("serverMemo", {}).get("data", {})
            if name == "board.message-list-container":
                older = ((data.get("report") or {}).get("olderStartPostNumber"))
            if name != "board.full-message" or not isinstance(data.get("post"), dict):
                continue
            raw_on_page += 1
            p = data["post"]
            if p.get("stickyPost"):
                continue
            dt = _iso(p["msgDate"])
            oldest = dt if oldest is None or dt < oldest else oldest
            out.append(_rec("ihub", p["msgid"], f"{IH}/boards/read_msg.aspx?message_id={p['msgid']}", _with_subject(p.get("subject") or "", p.get("fullMessage") or ""),
                            p.get("originatorAlias"), dt, row, board=data.get("boardName"), post_number=p.get("postNumber")))
        _raw(stats, raw_on_page)
        if not older or (oldest and oldest < cutoff):
            if stats is not None:
                stats["_ihub_next"] = None
            break
        nxt = older
        if stats is not None:
            stats["_ihub_next"] = nxt
    return out


def ihub(rows, write, cutoff, pages, stats, log=None):
    for row in rows:
        board, why = ihub_find_board(row, stats)
        if not board:
            _bump(stats, "no_board" if why == "no board" else "lookup_failed")
            continue
        _bump(stats, "boards")
        for r in ihub_board_posts(row, board[0], cutoff, pages, stats):
            write(r)
        _bump(stats, "tickers")
        stop = stats.pop("_stop", None)
        if stop:
            raise stop


def ihub_live(pid):
    code, page = fetch(f"{IH}/boards/read_msg.aspx?message_id={pid}", "ihub", None, retries=5, curl=True)
    if code != 200:
        return None
    for d in _wire(page):
        if d.get("fingerprint", {}).get("name") == "message.message-card":
            m = d["serverMemo"]["data"].get("singleMessage") or {}
            if str(m.get("msgId")) == str(pid) and m.get("status", "Visible") == "Visible":
                return _with_subject(m.get("msgSubject") or "", m.get("msgMessage") or ""), _iso(m["msgDate"]), m.get("msgFromName"), f"live: InvestorsHub message page (board {m.get('boardTicker')})"
    return None


# ---------------------------------------------------------------- TradingView minds
TV = "https://www.tradingview.com"
EXCH = {"NasdaqCM": "NASDAQ", "NasdaqGM": "NASDAQ", "NasdaqGS": "NASDAQ", "NYSE": "NYSE", "NYSE American": "AMEX"}


def tradingview(rows, write, cutoff, pages, stats, log=None):
    for row in rows:
        ex = EXCH.get(row.get("exchange") or "", "NASDAQ")
        url = f"{TV}/api/v1/minds/?symbol={urllib.parse.quote(ex + ':' + row['ticker'])}"
        n = 0
        for _ in range(pages):
            code, body = fetch(url, "tradingview", stats)
            if code != 200:
                break
            try:
                d = json.loads(body)
            except Exception:
                _bump(stats, "bad_json"); break
            res = d.get("results") or []
            _raw(stats, len(res))
            for m in res:
                if m.get("hidden") or m.get("access") != "public":
                    continue
                write(_rec("tradingview", m["uid"], m["url"], m.get("text") or "", (m.get("author") or {}).get("username"), m["created"], row))
                n += 1
            if not res or res[-1]["created"] < cutoff or not d.get("prev"):
                break
            url = TV + d["prev"]
        _bump(stats, "tickers")
        if n:
            _bump(stats, "tickers_with_posts")


def tradingview_live(pid):
    code, body = fetch(f"{TV}/api/v1/minds/{pid}/", "tradingview", None)
    if code != 200:
        return None
    m = json.loads(body)
    if m.get("uid") != pid or m.get("hidden"):
        return None
    return m.get("text") or "", m["created"], (m.get("author") or {}).get("username"), "live: TradingView minds API"


# ---------------------------------------------------------------- Bluesky
BSKY = "https://api.bsky.app/xrpc"


def bluesky(rows, write, cutoff, pages, stats, log=None):
    since = cutoff if cutoff.endswith("Z") else cutoff + "Z"
    for row in rows:
        n = 0
        for _ in range(1):      # one page: the public AppView answers 403 to cursor paging without login, and we do not work around it
            q = {"q": "$" + row["ticker"], "sort": "latest", "limit": 100, "since": since}
            code, body = fetch(f"{BSKY}/app.bsky.feed.searchPosts?" + urllib.parse.urlencode(q), "bluesky", stats)
            if code != 200:
                break
            d = json.loads(body)
            posts = d.get("posts") or []
            _raw(stats, len(posts))
            for p in posts:
                rkey = p["uri"].rsplit("/", 1)[-1]
                handle = p["author"]["handle"]
                write(_rec("bluesky", p["uri"], f"https://bsky.app/profile/{handle}/post/{rkey}", p["record"].get("text") or "", handle, p["record"]["createdAt"], row))
                n += 1
            if d.get("cursor"):
                _bump(stats, "tickers_truncated_at_100")
        _bump(stats, "tickers")
        if n:
            _bump(stats, "tickers_with_posts")


def bluesky_live(uri):
    code, body = fetch(f"{BSKY}/app.bsky.feed.getPosts?" + urllib.parse.urlencode({"uris": uri}), "bluesky", None)
    if code != 200:
        return None
    ps = json.loads(body).get("posts") or []
    if not ps:
        return None
    p = ps[0]
    return p["record"].get("text") or "", p["record"]["createdAt"], p["author"]["handle"], "live: Bluesky public AppView (getPosts)"


# ---------------------------------------------------------------- Stockhouse bullboards
SH = "https://stockhouse.com"
try:
    from zoneinfo import ZoneInfo
    _VAN = ZoneInfo("America/Vancouver")
except Exception:  # no tz database: fixed Pacific standard offset (the window gate works at day level)
    _VAN = timezone(timedelta(hours=-8))


def _sh_date(s):
    s = re.sub(r"\s+", " ", s.strip())
    dt = datetime.strptime(s.upper(), "%b %d, %Y %I:%M%p").replace(tzinfo=_VAN)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _sh_body(block):
    m = re.search(r'(?s)class="cobbtopicbody">(.*?)</div>\s*<div class="cobb(?:msgfooter|msgactionbtns)', block) or re.search(r'(?s)class="cobbtopicbody">(.*?)</div>', block)
    b = m.group(1) if m else ""
    return re.sub(r'(?s)<span style="display:none">.*?</span>', "", b, count=1)


def _sh_us(page, t):
    return re.search(r"\b(NDAQ|NYSE|AMEX|NASDAQ):" + re.escape(t) + r"\b", page) is not None


def stockhouse(rows, write, cutoff, pages, stats, log=None):
    for row in rows:
        t = row["ticker"].upper()
        # A challenge is a source block, not a reason to spend the collection
        # window retrying the same page. A later ticker is the one spare probe.
        code, page = fetch(f"{SH}/companies/bullboard?symbol={urllib.parse.quote(t.lower())}", "stockhouse", stats, retries=1, curl=True)
        _bump(stats, "tickers")
        if code != 200 or not _sh_us(page, t):
            _bump(stats, "no_board")
            continue
        n = 0
        cards = re.findall(r'(?s)id="post(\d+)" class="cobbuserarea">(.*?)(?=id="post\d+" class="cobbuserarea">|$)', page)
        _raw(stats, len(cards))
        for pid, block in cards:
            au = re.search(r'class="cobbusername"><a href="/members/[^"]+">([^<]+)</a>', block)
            dt = re.search(r"</span>\s*(?:<span[^>]*>)?\s*on ([A-Za-z]{3} \d{1,2}, \d{4} \d{1,2}:\d{2}\s*[ap]m)", block)
            sj = re.search(r'(?s)class="cobbpostsubject">\s*<a [^>]*>(.*?)</a>', block)
            if not (au and dt):
                continue
            write(_rec("stockhouse", pid, f"{SH}/companies/bullboard?symbol={t.lower()}&postid={pid}", _with_subject(sj.group(1) if sj else "", _sh_body(block)),
                       htmlmod.unescape(au.group(1)), _sh_date(dt.group(1)), row))
            n += 1
        if n:
            _bump(stats, "tickers_with_posts")


def stockhouse_live(pid, url):
    code, page = fetch(url, "stockhouse", None, retries=5, curl=True)
    if code != 200 or f"Post# {pid}" not in page:
        return None
    au = re.search(r'class="cobbusername"><a href="/members/[^"]+">([^<]+)</a>', page)
    dt = re.search(r"on ([A-Za-z]{3} \d{1,2}, \d{4} \d{1,2}:\d{2}\s*[ap]m)", page)
    sj = re.search(r'(?s)<span class="subject">(.*?)</span>', page)
    if not (au and dt):
        return None
    return _with_subject(sj.group(1) if sj else "", _sh_body(page)), _sh_date(dt.group(1)), htmlmod.unescape(au.group(1)), "live: Stockhouse bullboard post page"


# ---------------------------------------------------------------- dispatch
COLLECT = {"ihub": ihub, "tradingview": tradingview, "bluesky": bluesky, "stockhouse": stockhouse}


def live_copy(rec):
    """(text, date_iso, author, route) from the post's own source, or None."""
    venue, pid = rec["venue"], rec["id"].split(":", 1)[1]
    try:
        if venue == "ihub":
            return ihub_live(pid)
        if venue == "tradingview":
            return tradingview_live(pid)
        if venue == "bluesky":
            return bluesky_live(pid)
        if venue == "stockhouse":
            return stockhouse_live(pid, rec["url"])
    except Exception:
        return None
    return None
