"""I2: four venues for the per-company snowball (venue probe 2026-10-23, results/venue_probe/RANKING.md items 3-6): collectors AND
live re-fetch (verify_leads imports live_copy from here, so collector and gate build a post's text with the same function and
verbatim quotes survive).

Every request goes through fetch(): the host's robots.txt is read first (robots.py, RFC 9309; '*' group and the microcap-leads
group must both allow the URL; a refused URL is never requested and is counted as robots_disallowed), then boards.fetch (honest
User-Agent, per-venue spacing, a 403/challenge/429 cools that host only, never bypassed; past a collector's deadline it raises
budget.Deadline).

  substack           Discovery: GET https://substack.com/api/v1/top/search?query=<q>[&cursor=<nextCursor>] for '$TICKER' and the
                     company name (2 pages each; results are relevance-ranked, so dates are filtered here). An item is kept only when
                     its text carries the cashtag or the company name (ticker-only queries hit 'circ desk', 'workshop', TDnet URLs).
                     Notes -> posts. Posts -> GET https://<pub>.substack.com/api/v1/posts/<slug> (title, subtitle, preview and the
                     paragraphs that carry complaint keywords), and with comments -> GET https://<pub>.substack.com/api/v1/post/<id>/
                     comments?all_comments=true&sort=newest_first (each in-window comment naming the company is a post). Comment
                     permalinks <canonical_url>/comment/<id> are recorded, never fetched (robots: Disallow /p/*/comment/*).
                     Live copy: https://substack.com/api/v1/reader/comment/<id> (Notes and comments), /api/v1/posts/<slug> (posts).
  changeorg          Petition pages only: GET https://www.change.org/p/<slug>, inline __HYDRATION_DATA__ JSON (displayTitle,
                     description, createdAt, user.displayName, supporterCommentsConnection.nodes). The petition (starter) and each
                     in-window supporter comment are posts; the petition URL is every record's link (comments have no permalink).
                     Discovery: /topic/wallstreet-en-us (server-rendered list, once per run) and petition URLs the orchestrator adds
                     from its web search (snowball_venues.py changeorg-add). /p/*/sign, /u/, /api-proxy/ are never fetched (robots).
                     Live copy: the same page, the same parse.
  wallstreet_online  German retail threads. Stock page /aktien/<name>-aktie (name slug from the company name; must show
                     'symbol value">TICKER') links the company thread /diskussion/<tid>-1/<slug> (newest 20 posts); older posts from
                     /diskussion/500-beitraege/<tid>-<start>-<end>/<slug> (500 posts a page, at most 2). Posts div.posting[data-id]
                     [data-nick], .timestamp dd.mm.yy HH:MM:SS (Europe/Berlin), .postingText. Cheap filter at collection: only posts
                     with a German (or English) complaint keyword are kept (Verwaesserung, Kapitalerhoehung, Vorstand, Reverse Split,
                     ...). Search pages (/suche?, /*?q=) and /_rpc/ are robots-disallowed and never used. Live copy: the 500-post page
                     that holds the post number.
  bluesky (filtered) api.bsky.app searchPosts for '$TICKER' and the company name (sort latest, since the window start, one page: cursor
                     paging answers 403 without login); a post is kept only if its text matches \\$TICKER\\b; authors with 4+ hits across
                     tickers (bots: quant-hub, tapeboard, ...) are dropped when the snowball hands posts to a loop. Venue 'bluesky',
                     collector 'bluesky_filtered'; live copy is the existing boards.bluesky_live route.

Records use the standard candidate schema: id (<venue>:<pid>), venue, url, text, author, date, ticker_hint, name_hint, collector
(+ fetched_at, kind). No identity work: the author is the handle or display name the site shows, nothing else.
"""
from __future__ import annotations
import html as htmlmod, json, os, re, sys, urllib.parse
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "leads-verify", "scripts"))
import boards  # noqa: E402
import robots  # noqa: E402
from match_company import name_variants, SUFFIX  # noqa: E402
from keywords import MG, CONC  # noqa: E402

VENUES = ("substack", "changeorg", "wallstreet_online")          # new venues: live copy routed here by verify_leads
COLLECTOR = {"substack": "substack", "changeorg": "changeorg", "wallstreet_online": "wallstreet_online", "bluesky": "bluesky_filtered"}
COLLECTORS = tuple(COLLECTOR.values())
boards.MIN_INTERVAL.update({"substack": 3.0, "changeorg": 3.0, "wallstreet_online": 2.0})     # probe spacing (3 s Substack)
BOT_DENY = {"quant-hub.bsky.social", "tapeboard.bsky.social", "liquiditynews.bsky.social", "merlintrader.bsky.social",
            "tickertap.bsky.social", "marketwire.bsky.social", "zackssmallcap.bsky.social", "secwatch.bsky.social"}
BSKY_BOT_HITS = 4
# German complaint keywords for wallstreet-online.de (the judge reads German; this only decides what is worth handing to a loop)
DE_KW = re.compile(r"(verw[aä]sser\w*|kapitalerh[oö]h\w*|kapitalma[sß]nahme\w*|reverse[- ]?split|aktienzusammenlegung|zusammenlegung|"
                   r"vorstand\w*|aufsichtsrat\w*|management|ceo|cfo|f[uü]hrung\w*|gesch[aä]ftsf[uü]hr\w*|hauptversammlung|\bhv\b|"
                   r"abstimmung\w*|stimmrecht\w*|aktion[aä]r\w*|neue aktien|genehmigte\w* kapital|wandelanleihe\w*|warrants?|"
                   r"optionsschein\w*|insider\w*|geh[aä]lt\w*|verg[uü]tung\w*|boni|bonus\w*|abzocke\w*|betrug\w*|betr[uü]ger\w*|"
                   r"gelogen|l[uü]ge\w*|versprech\w*|versprochen|verarsch\w*|unf[aä]hig\w*|inkompetent\w*|transparen\w*|"
                   r"kommunikation|finanzierung|atm\b|offering|dilution|dilut\w*|pleite|insolvenz)", re.I)
UTC = timezone.utc
try:
    from zoneinfo import ZoneInfo
    _BER = ZoneInfo("Europe/Berlin")
except Exception:      # no tz database: fixed CET offset (the window gate works at day level)
    _BER = timezone(timedelta(hours=1))


def now_iso():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _bump(stats, k, n=1):
    if stats is not None:
        stats[k] = stats.get(k, 0) + n


def robots_ok(url, stats=None):
    """robots.txt decides every fetch of these venues, in collection AND in the gates' re-fetch (always checked here)."""
    try:
        pol = robots.policy(url)
    except Exception as ex:      # never fetch on a broken check
        pol = {"allowed": False, "rule": f"robots check failed: {type(ex).__name__}"}
    if pol.get("allowed"):
        return True
    if stats is not None:
        _bump(stats, "robots_disallowed")
        ex_ = stats.setdefault("robots_examples", [])
        if len(ex_) < 5:
            ex_.append({"url": url[:200], "rule": pol.get("rule")})
    return False


def fetch(url, venue, stats=None, retries=3):
    """(status, text) or (None, reason) when robots.txt refuses the URL (never requested)."""
    if not robots_ok(url, stats):
        return None, "robots_disallowed"
    return boards.fetch(url, venue, stats, retries=retries)


def fetch_json(url, venue, stats=None):
    code, body = fetch(url, venue, stats)
    if code != 200:
        return None
    try:
        return json.loads(body)
    except Exception:
        _bump(stats, "bad_json")
        return None


def _rec(venue, pid, url, text, author, date_iso, row, **extra):
    return {"id": f"{venue}:{pid}", "venue": venue, "url": url, "text": text, "author": author, "date": date_iso, "followers": None,
            "ticker_hint": row["ticker"], "name_hint": row["name"], "collector": COLLECTOR[venue], "fetched_at": now_iso(), **extra}


def core_name(name):
    """'Tonix Pharmaceuticals Holding Corp.' -> 'Tonix'; 'Ocean Power Technologies, Inc.' -> 'Ocean Power'."""
    base = re.sub(r"\s+", " ", re.sub(r"[,().]", " ", name or "")).strip()
    return re.sub(r"\s+", " ", SUFFIX.sub(" ", base)).strip() or base


def relevant(text, ticker, name):
    """Cashtag, or the company name: a name variant of 2+ words, or the one-word core name ('Ocugen', 'MicroVision') when the
    name has no second word. A bare ticker or a lone first word ('Ocean') is not enough."""
    text = text or ""
    if re.search(r"\$" + re.escape(ticker.upper()) + r"\b", text, re.I):
        return "cashtag"
    core = core_name(name)
    for v in name_variants(name):
        if len(v.split()) >= 2 or (v.lower() == core.lower() and len(core.split()) == 1 and len(core) >= 5):
            if re.search(r"(?<![A-Za-z0-9])" + re.escape(v) + r"(?![A-Za-z0-9])", text, re.I):
                return "name"
    return None


def _kw(text):
    return bool(MG.search(text) or CONC.search(text) or DE_KW.search(text))


def _raw(stats, n):
    """Count post/comment response items before relevance, date, and dedupe filters."""
    _bump(stats, "raw_items_seen", n)
    _bump(stats, "raw_item_pages")


# ---------------------------------------------------------------- Substack
SS = "https://substack.com/api/v1"


def ss_post_parts(p):
    """(head, paragraphs) of a post object from /api/v1/posts/<slug>: head = title, subtitle, preview; paragraphs = body text lines."""
    head = "\n\n".join(x.strip() for x in (p.get("title"), p.get("subtitle"), p.get("truncated_body_text")) if x and x.strip())
    paras = [x for x in boards.html_to_text(p.get("body_html") or "").split("\n") if x.strip()]
    return head, paras


def ss_post_text(p, keep_all=False, max_paras=8, max_chars=4000):
    """Collection text: head + up to max_paras body paragraphs with complaint keywords (each verbatim). Live copy: head + every paragraph,
    so any quote from the collected text is found verbatim in the live text."""
    head, paras = ss_post_parts(p)
    if keep_all:
        return "\n\n".join([head] + paras).strip()
    out, n = [head], len(head)
    for x in paras:
        if len(out) > max_paras or n > max_chars:
            break
        if _kw(x) and x not in head:
            out.append(x); n += len(x)
    return "\n\n".join(out).strip()


def _ss_flat(comments):
    for c in comments or []:
        yield c
        yield from _ss_flat(c.get("children"))


def substack_company(row, after_iso, stats, write, pages=2, max_posts=6, seen=None):
    """One company: '$T' and name searches; Notes, posts (full text) and post comments that name the company, dated in the window."""
    t, name = row["ticker"].upper(), row["name"]
    seen = seen if seen is not None else set()
    posts_read = 0
    n = 0
    for q in ("$" + t, core_name(name)):
        cursor = None
        for _ in range(pages):
            url = f"{SS}/top/search?query={urllib.parse.quote(q)}" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else "")
            d = fetch_json(url, "substack", stats)
            if not d:
                break
            _bump(stats, "searches")
            _raw(stats, sum(it.get("type") in ("comment", "post") for it in d.get("items") or []))
            for it in d.get("items") or []:
                if it.get("type") == "comment" and it.get("comment"):
                    c = it["comment"]
                    pid = f"c-{c['id']}"
                    _bump(stats, "items")
                    if pid in seen or (c.get("date") or "") < after_iso:
                        continue
                    if not relevant(c.get("body"), t, name):
                        _bump(stats, "not_relevant"); continue
                    seen.add(pid)
                    write(_rec("substack", pid, f"https://substack.com/@{c.get('handle')}/note/c-{c['id']}", c.get("body") or "", c.get("handle"),
                               c["date"], row, kind="note", match=relevant(c.get("body"), t, name)))
                    n += 1
                elif it.get("type") == "post" and it.get("post"):
                    p = it["post"]
                    pub = (it.get("publication") or {}).get("subdomain")
                    _bump(stats, "items")
                    pid = f"p-{pub}/{p.get('slug')}"
                    if not pub or pid in seen or (p.get("post_date") or "") < after_iso:
                        continue
                    preview = "\n".join(x for x in (p.get("title"), p.get("subtitle"), p.get("truncated_body_text")) if x)
                    if not relevant(preview, t, name):
                        _bump(stats, "not_relevant"); continue
                    seen.add(pid)
                    if posts_read >= max_posts:
                        _bump(stats, "posts_capped"); continue
                    posts_read += 1
                    full_response = fetch_json(f"https://{pub}.substack.com/api/v1/posts/{urllib.parse.quote(p['slug'])}", "substack", stats)
                    if full_response:
                        _raw(stats, 1)
                    full = full_response or p
                    by = (full.get("publishedBylines") or p.get("publishedBylines") or [{}])[0] or {}
                    canon = full.get("canonical_url") or p.get("canonical_url")
                    write(_rec("substack", pid, canon, ss_post_text(full), by.get("handle") or pub, full.get("post_date") or p["post_date"], row,
                               kind="post", match=relevant(preview, t, name)))
                    n += 1
                    if int(full.get("comment_count") or p.get("comment_count") or 0) > 0:
                        cd = fetch_json(f"https://{pub}.substack.com/api/v1/post/{full.get('id') or p['id']}/comments?all_comments=true&sort=newest_first",
                                        "substack", stats)
                        comments = list(_ss_flat((cd or {}).get("comments")))
                        if cd is not None:
                            _raw(stats, len(comments))
                        for c in comments:
                            cid = f"c-{c.get('id')}"
                            if cid in seen or c.get("deleted") or not c.get("body") or (c.get("date") or "") < after_iso:
                                continue
                            _bump(stats, "comments_read")
                            if not relevant(c["body"], t, name):
                                _bump(stats, "comments_not_naming_company"); continue
                            seen.add(cid)
                            # recorded permalink; robots disallows /p/*/comment/*, so it is never fetched (live copy uses the API)
                            write(_rec("substack", cid, f"{canon}/comment/{c['id']}", c["body"], c.get("handle") or c.get("name"), c["date"], row,
                                       kind="post_comment", post_url=canon))
                            n += 1
            cursor = d.get("nextCursor")
            if not cursor or not d.get("items"):
                break
    return n


def substack_live(pid):
    if pid.startswith("c-"):
        d = fetch_json(f"{SS}/reader/comment/{pid[2:]}", "substack", None)
        c = ((d or {}).get("item") or {}).get("comment") or {}
        if not c or c.get("deleted") or str(c.get("id")) != pid[2:]:
            return None
        return c.get("body") or "", c.get("date"), c.get("handle") or c.get("name"), "live: Substack API (reader/comment)"
    if pid.startswith("p-") and "/" in pid:
        pub, slug = pid[2:].split("/", 1)
        p = fetch_json(f"https://{pub}.substack.com/api/v1/posts/{urllib.parse.quote(slug)}", "substack", None)
        if not p or p.get("slug") != slug:
            return None
        by = (p.get("publishedBylines") or [{}])[0] or {}
        return ss_post_text(p, keep_all=True), p.get("post_date"), by.get("handle") or pub, "live: Substack API (posts/<slug>)"
    return None


# ---------------------------------------------------------------- change.org
CO = "https://www.change.org"
CO_SLUG = re.compile(r"^https?://(?:www\.)?change\.org/p/([A-Za-z0-9_-]+)")


def co_slug(url):
    m = CO_SLUG.match((url or "").strip())
    return m.group(1) if m else None


def _find_petition(o, slug, depth=0):
    if depth > 40:
        return None
    if isinstance(o, dict):
        if o.get("displayTitle") and o.get("slug") == slug and "description" in o:
            return o
        for v in o.values():
            r = _find_petition(v, slug, depth + 1)
            if r:
                return r
    elif isinstance(o, list):
        for v in o:
            r = _find_petition(v, slug, depth + 1)
            if r:
                return r
    return None


def co_parse(page, slug):
    """Petition dict from the page's inline data, or None. The hydration blob is a JS literal (it holds `undefined`), so each
    '"petition":{' object inside it is decoded on its own as JSON."""
    k = page.find("__HYDRATION_DATA__=")
    if k < 0:
        return None
    dec = json.JSONDecoder()
    for m in re.finditer(r'"petition":\{', page[k:]):
        try:
            obj, _ = dec.raw_decode(page, k + m.end() - 1)
        except Exception:
            continue
        p = _find_petition(obj, slug)
        if p:
            return p
    return None


def co_text(p):
    return (htmlmod.unescape(p.get("displayTitle") or "") + "\n\n" + boards.html_to_text(p.get("description") or "")).strip()


def co_comments(p):
    out = []
    for c in ((p.get("supporterCommentsConnection") or {}).get("nodes") or []):
        out.append({"id": str(c.get("id")), "text": htmlmod.unescape(c.get("text") or "").strip(), "date": c.get("createdAt"),
                    "author": ((c.get("user") or {}).get("displayName") or "").strip()})
    return out


def co_fetch(slug, stats):
    code, page = fetch(f"{CO}/p/{slug}", "changeorg", stats)
    if code != 200:
        return None
    petition = co_parse(page, slug)
    if petition:
        _raw(stats, 1 + len(co_comments(petition)))
    else:
        stats["raw_item_count_incomplete"] = True
    return petition


def co_topic_slugs(stats, topic="wallstreet-en-us"):
    code, page = fetch(f"{CO}/topic/{topic}", "changeorg", stats)
    if code != 200:
        return []
    return sorted(set(re.findall(r'href="/p/([A-Za-z0-9_-]+)[?"]', page)) | set(re.findall(r'change\.org/p/([A-Za-z0-9_-]+)[?"]', page)))


def co_match(p, rows):
    """Universe rows a petition names (cashtag, or a 2+ word name variant / one-word core name) in its title or description."""
    text = co_text(p)
    return [r for r in rows if relevant(text, r["ticker"], r["name"])]


def changeorg_petition(p, row, after_iso, write, stats):
    """Petition (starter) and in-window supporter comments as posts for one company. Returns posts written."""
    slug, url = p["slug"], f"{CO}/p/{p['slug']}"
    n = 0
    created = p.get("createdAt") or p.get("publishedAt") or ""
    starter = ((p.get("user") or {}).get("displayName") or "").strip()
    if created >= after_iso:
        write(_rec("changeorg", slug, url, co_text(p), starter, created, row, kind="petition",
                   signatures=((p.get("signatureState") or {}).get("signatureCount") or {}).get("total")))
        n += 1
    for c in co_comments(p):
        if (c["date"] or "") < after_iso or not c["text"]:
            continue
        write(_rec("changeorg", f"{slug}/c-{c['id']}", url, c["text"], c["author"], c["date"], row, kind="supporter_comment",
                   petition_title=p.get("displayTitle")))
        n += 1
    _bump(stats, "petitions_read")
    return n


def changeorg_live(pid):
    slug, _, cid = pid.partition("/c-")
    code, page = fetch(f"{CO}/p/{slug}", "changeorg", None)
    if code != 200:
        return None
    p = co_parse(page, slug)
    if not p:
        return None
    if not cid:
        return co_text(p), p.get("createdAt") or p.get("publishedAt"), ((p.get("user") or {}).get("displayName") or "").strip(), "live: change.org petition page (inline JSON)"
    for c in co_comments(p):
        if c["id"] == cid:
            return c["text"], c["date"], c["author"], "live: change.org petition page (inline JSON, supporter comment)"
    return None


# ---------------------------------------------------------------- wallstreet-online.de
WO = "https://www.wallstreet-online.de"
_LEGAL = re.compile(r"\b(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|class [a-z]|common stock)\b\.?", re.I)


def _slugify(s):
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


def wo_slugs(name):
    base = re.sub(r"\s+", " ", re.sub(r"[,().]", " ", name or "")).strip()
    a = re.sub(r"\s+", " ", _LEGAL.sub(" ", base)).strip()
    c = core_name(name)
    out = []
    for v in (a, c, " ".join(a.split()[:2])):
        s = _slugify(v)
        if s and len(s) >= 3 and s not in out:
            out.append(s)
    return out[:3]


def wo_find(row, stats):
    """-> {"stock": url, "tid": thread id, "tslug": thread slug} or None. A stock page counts only if it shows this ticker."""
    t = row["ticker"].upper()
    for s in wo_slugs(row["name"]):
        code, page = fetch(f"{WO}/aktien/{s}-aktie", "wallstreet_online", stats)
        if code != 200 or not page:
            continue
        if not re.search(r'symbol value">\s*' + re.escape(t) + r"\b", page):
            _bump(stats, "stock_page_other_symbol")
            continue
        links = re.findall(r'href="/diskussion/(\d+)-1/([^"#?]+)#neuster_beitrag"', page)
        cnt = {}
        for tid, ts in links:
            if ts.startswith("tages-trading"):
                continue
            cnt[(tid, ts)] = cnt.get((tid, ts), 0) + 1
        if not cnt:
            return {"stock": f"{WO}/aktien/{s}-aktie", "tid": None, "tslug": None}
        (tid, ts), _ = max(cnt.items(), key=lambda kv: kv[1])
        return {"stock": f"{WO}/aktien/{s}-aktie", "tid": tid, "tslug": ts}
    return None


def _wo_date(s):
    dt = datetime.strptime(s.strip(), "%d.%m.%y %H:%M:%S").replace(tzinfo=_BER)
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def wo_posts(page):
    """Postings on a thread page: [{pid, nick, date, num, text}] (newest first on -1 pages, oldest first on 500-post pages)."""
    starts = [m.start() for m in re.finditer(r'<div class="posting" data-id="\d', page)] + [len(page)]
    out = []
    for a, b in zip(starts, starts[1:]):
        blk = page[a:b]
        m = re.search(r'data-id="(\d+)" data-nick="([^"]*)"', blk)
        ts = re.search(r'class="timestamp[^"]*">\s*(\d\d\.\d\d\.\d\d \d\d:\d\d:\d\d)', blk)
        num = re.search(r"#beitrag_\d+', this, '#([\d.]+)'", blk)
        body = re.search(r'(?s)<div class="postingText bodyText">(.*?)</div>\s*<span class="(?:product-footnote|postingFooter)', blk)
        if not (m and ts and body):
            continue
        b_ = re.sub(r'(?s)<div class="s8 replyTo.*?</div>', " ", body.group(1))
        out.append({"pid": m.group(1), "nick": htmlmod.unescape(m.group(2)), "date": _wo_date(ts.group(1)),
                    "num": int(num.group(1).replace(".", "")) if num else None, "text": boards.html_to_text(b_)})
    return out


def _wo_block(tid, tslug, num):
    start = ((num - 1) // 500) * 500 + 1
    return f"{WO}/diskussion/500-beitraege/{tid}-{start}-{start + 499}/{tslug}", start


def wallstreet_company(row, after_iso, stats, write, cache, max_blocks=2):
    """One company: its thread's newest page, then up to max_blocks 500-post pages while the window continues."""
    t = row["ticker"].upper()
    th = cache.get(t)
    if th is None:
        th = wo_find(row, stats) or {"tid": None}
        cache[t] = th
    if not th.get("tid"):
        _bump(stats, "no_thread")
        return 0
    _bump(stats, "threads")
    code, page = fetch(f"{WO}/diskussion/{th['tid']}-1/{th['tslug']}", "wallstreet_online", stats)
    if code != 200:
        return 0
    posts = wo_posts(page)
    _raw(stats, len(posts))
    seen = {p["pid"] for p in posts}
    oldest = min(posts, key=lambda p: p["date"]) if posts else None
    blocks = 0
    while oldest and oldest["date"] >= after_iso and (oldest["num"] or 0) > 1 and blocks < max_blocks:
        url, start = _wo_block(th["tid"], th["tslug"], oldest["num"] - 1)
        code, bp = fetch(url, "wallstreet_online", stats)
        blocks += 1
        if code != 200:
            break
        block_posts = wo_posts(bp)
        _raw(stats, len(block_posts))
        more = [p for p in block_posts if p["pid"] not in seen]
        if not more:
            break
        posts += more
        seen |= {p["pid"] for p in more}
        oldest = min(more, key=lambda p: p["date"])
        if start <= 1:
            break
    n = 0
    for p in posts:
        if p["date"] < after_iso:
            continue
        _bump(stats, "in_window")
        if not _kw(p["text"]):
            _bump(stats, "no_complaint_keyword"); continue
        write(_rec("wallstreet_online", f"{th['tid']}/{p['num']}/{p['pid']}", f"{WO}/diskussion/{th['tid']}-1/{th['tslug']}#beitrag_{p['pid']}",
                   p["text"], p["nick"], p["date"], row, kind="thread_post", thread=th["tslug"], post_number=p["num"], language="de"))
        n += 1
    return n


def wallstreet_live(pid, url):
    tid, num, post = pid.split("/")
    m = re.search(r"/diskussion/\d+-1/([^#?]+)", url or "")
    if not m or not num.isdigit():
        return None
    burl, _ = _wo_block(tid, m.group(1), int(num))
    code, page = fetch(burl, "wallstreet_online", None)
    if code != 200:
        return None
    for p in wo_posts(page):
        if p["pid"] == post:
            return p["text"], p["date"], p["nick"], "live: wallstreet-online.de thread (500-post page)"
    return None


# ---------------------------------------------------------------- Bluesky (filtered)
def bluesky_company(row, after_iso, stats, write):
    """'$T' and name searches; only posts whose text matches \\$T\\b. Bot filtering (4+ hits across tickers) happens at hand-over."""
    t = row["ticker"].upper()
    rx = re.compile(r"\$" + re.escape(t) + r"\b", re.I)
    since = after_iso[:19] + "Z"
    seen, n = set(), 0
    for q in ("$" + t, core_name(row["name"])):
        url = f"{boards.BSKY}/app.bsky.feed.searchPosts?" + urllib.parse.urlencode({"q": q, "sort": "latest", "limit": 100, "since": since})
        code, body = fetch(url, "bluesky", stats, retries=2)
        if code != 200:
            continue
        try:
            d = json.loads(body)
        except Exception:
            _bump(stats, "bad_json"); continue
        posts = d.get("posts") or []
        _raw(stats, len(posts))
        for p in posts:
            if p["uri"] in seen:
                continue
            seen.add(p["uri"])
            _bump(stats, "items")
            text = (p.get("record") or {}).get("text") or ""
            if not rx.search(text):
                _bump(stats, "dropped_no_cashtag"); continue
            handle = p["author"]["handle"]
            rkey = p["uri"].rsplit("/", 1)[-1]
            write(_rec("bluesky", p["uri"], f"https://bsky.app/profile/{handle}/post/{rkey}", text, handle, p["record"]["createdAt"], row, kind="post"))
            n += 1
    return n


# ---------------------------------------------------------------- live copy dispatch (verify_leads)
def live_copy(rec):
    """(text, date_iso, author, route) from the post's own source, or None. robots.txt is checked for every re-fetch."""
    venue, pid = rec["venue"], rec["id"].split(":", 1)[1]
    try:
        if venue == "substack":
            return substack_live(pid)
        if venue == "changeorg":
            return changeorg_live(pid)
        if venue == "wallstreet_online":
            return wallstreet_live(pid, rec.get("url"))
    except Exception:
        return None
    return None
