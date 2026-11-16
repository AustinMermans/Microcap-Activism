"""O6: robots.txt compliance for every AUTOMATED collection request (team rule, generation O).
I2: copied from node F2 into this lineage for the new snowball venues (snowvenues.py checks policy() for every collection request
and every gate re-fetch of a Substack, change.org, wallstreet-online.de or Bluesky URL).
I3: enforced for the older venues too, as in O6/E3: collect.get_json (StockTwits, Arctic Shift) and boards.fetch (iHub, Stockhouse,
TradingView, Bluesky) call check() in every collection process (collector tools, autocollect, batch search, the background snowball
and sweep); TEAM_EXCEPTIONS stays limited to the StockTwits API's public symbol streams and single messages.

Before the first automated fetch of a host, its /robots.txt is read (in-process cache plus RUN/robots_cache.json, valid
24 h for a served policy and 60 s for an unreachable policy) and a URL is fetched only when BOTH the group for our product token ("microcap-leads", the token in every User-Agent this plugin
sends) and the '*' group allow it. Matching follows RFC 9309 (Google's syntax): '*' matches any run of characters, a trailing '$' anchors
the end, the longest matching rule wins and Allow wins a tie; an empty Disallow allows everything. The path tested is path + '?query'.
  robots.txt 2xx            parsed
  404 / 410 (and other 4xx) no rules: everything allowed (RFC 9309)
  401 / 403                 treated as "disallow all" (we never work around access controls)
  5xx / unreachable         treated as "disallow all" (RFC 9309 'unreachable'), robots.txt retried after 60 s
The check is enforced only in collection processes (collector tools, analyst tools, batch search: robots.enforce(run_dir)); the hard gates'
re-fetch of an already collected post is verification and keeps its own code (gates are never changed).

policy(url) -> {"host", "robots": found|none|blocked|unreachable, "allowed": bool, "rule": the deciding line or None}
check(url, stats) -> (ok, why). A refused URL is never requested; stats["robots_disallowed"] is counted instead.
Known hosts at build time (2026-10-22, live check): api.stocktwits.com (redirects to api-gw-prd.stocktwits.com/robots.txt) disallows
"/*?" for '*', so a symbol stream's first page is allowed and the older pages (?max=) are not; investorshub.advfn.com disallows
"/*?searchstr=" (the board search), board pages and ?nextStart= are allowed; www.reddit.com disallows everything (the plugin never
fetches it: Reddit posts come from the Arctic Shift archive, which allows all); stockhouse.com allows /companies/bullboard;
www.tradingview.com allows /api/v1/minds/; api.bsky.app allows all.
"""
from __future__ import annotations
import json, os, re, shutil, subprocess, threading, time, urllib.error, urllib.parse, urllib.request

TOKEN = "microcap-leads"
UA = "script:microcap-leads:v0.4 (research; contact: amermans@ucsd.edu)"
CURL = shutil.which("curl") or shutil.which("curl.exe")
TTL = 24 * 3600
UNREACHABLE_TTL = 60  # Fail closed, but retry a transient robots fetch within the same run.
ENFORCE = False
_cache: dict = {}
_cache_path = None
_lock = threading.Lock()


def _fresh(entry):
    ttl = UNREACHABLE_TTL if entry.get("robots") == "unreachable" else TTL
    return time.time() - float(entry.get("at", 0)) < ttl


def enforce(run_dir=None):
    """Turn the check on for this process; with a run folder, robots files are cached in RUN/robots_cache.json for the whole run."""
    global ENFORCE, _cache_path
    ENFORCE = True
    if run_dir:
        _cache_path = os.path.join(os.path.abspath(run_dir), "robots_cache.json")
        try:
            disk = json.load(open(_cache_path, encoding="utf-8"))
            for k, v in disk.items():
                if _fresh(v):
                    _cache.setdefault(k, v)
        except Exception:
            pass


def _save():
    if not _cache_path:
        return
    try:
        # merge with what other processes of the same run wrote
        try:
            disk = json.load(open(_cache_path, encoding="utf-8"))
        except Exception:
            disk = {}
        disk.update(_cache)
        tmp = _cache_path + f".{os.getpid()}.tmp"
        json.dump(disk, open(tmp, "w", encoding="utf-8"), indent=1)
        os.replace(tmp, _cache_path)
    except Exception:
        pass


def parse(text):
    """robots.txt -> list of groups {"agents": [lowercase tokens], "rules": [[allow(bool), pattern]]}."""
    groups, cur, last_was_agent = [], None, False
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip().lower(), v.strip()
        if k == "user-agent":
            if cur is None or not last_was_agent:
                cur = {"agents": [], "rules": []}
                groups.append(cur)
            cur["agents"].append(v.lower())
            last_was_agent = True
        elif k in ("allow", "disallow"):
            last_was_agent = False
            if cur is None:
                continue
            if k == "disallow" and v == "":
                continue                   # empty Disallow: allows everything
            cur["rules"].append([k == "allow", v])
        else:
            last_was_agent = False if k not in ("crawl-delay",) else last_was_agent
    return groups


def _rx(pattern):
    anchored = pattern.endswith("$")
    p = pattern[:-1] if anchored else pattern
    return re.compile(".*".join(re.escape(x) for x in p.split("*")) + ("$" if anchored else ""))


def _decide(rules, path):
    """Longest matching rule wins; Allow wins ties; no match -> allowed. Returns (allowed, deciding rule text or None)."""
    best = None
    for allow, pat in rules:
        if not pat:
            continue
        if _rx(pat).match(path):
            ln = len(pat)
            if best is None or ln > best[0] or (ln == best[0] and allow and not best[1]):
                best = (ln, allow, pat)
    if best is None:
        return True, None
    return best[1], ("Allow: " if best[1] else "Disallow: ") + best[2]


def _groups_for(groups, token):
    if token == "*":
        return [g for g in groups if "*" in g["agents"]]
    return [g for g in groups if any(a.split("/")[0].strip() == token for a in g["agents"])]     # RFC 9309: product token, case-insensitive


def _fetch_robots(base):
    """-> (status_kind, text). status_kind: found | none | blocked | unreachable."""
    url = base + "/robots.txt"
    code, body = 0, ""
    if CURL:
        try:
            r = subprocess.run([CURL, "-s", "-L", "--max-redirs", "5", "--max-time", "20", "-A", UA, "-w", "\n%{http_code}", url], capture_output=True)
            out = r.stdout.decode("utf-8", "replace")
            body, _, c = out.rpartition("\n")
            code = int(c) if c.strip().isdigit() else 0
        except Exception:
            code = 0
    if not code:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
                code, body = r.status, r.read(500_000).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            code = e.code
        except Exception:
            code = 0
    if 200 <= code < 300:
        low = body[:3000]
        if "Just a moment" in low or "cf-chl" in low:           # a challenge page instead of robots.txt: no rules can be read
            return "unreachable", ""
        return "found", body
    if code in (401, 403):
        return "blocked", ""
    if 400 <= code < 500:
        return "none", ""
    return "unreachable", ""


def _entry(base):
    with _lock:
        e = _cache.get(base)
        if e and _fresh(e):
            return e
    kind, text = _fetch_robots(base)
    e = {"at": time.time(), "robots": kind, "groups": parse(text) if kind == "found" else []}
    with _lock:
        _cache[base] = e
    _save()
    return e


def base_of(url):
    p = urllib.parse.urlparse(url)
    return f"{p.scheme or 'https'}://{p.netloc.lower()}"


def host_of(url):
    h = urllib.parse.urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


# Team exception (decided 2026-10-22, recorded in requirements.md and PROCESS_LOG.md): StockTwits API paging of public symbol streams and
# single-message lookups, although the API host's robots.txt disallows "/*?" for '*'. Public API, within its rate limits, honest
# User-Agent, nothing bypassed. Every other host and path keeps the robots.txt check (E3 check: conversation streams removed;
# they are not in the recorded exception and no tool used them).
TEAM_EXCEPTIONS = {
    "api.stocktwits.com": ("/api/2/streams/symbol/", "/api/2/messages/show/"),
    "api-gw-prd.stocktwits.com": ("/api/2/streams/symbol/", "/api/2/messages/show/"),
}


def policy(url):
    """Decide one URL (always reads the policy, enforced or not)."""
    p = urllib.parse.urlparse(url)
    path = (p.path or "/") + (("?" + p.query) if p.query else "")
    allow_prefixes = TEAM_EXCEPTIONS.get(p.netloc.lower(), ())
    if any((p.path or "").startswith(x) for x in allow_prefixes):
        return {"host": p.netloc.lower(), "robots": "team_exception", "allowed": True,
                "rule": "team exception 2026-10-22: StockTwits public API paging (robots.txt disallows /*? for '*')"}
    e = _entry(base_of(url))
    out = {"host": p.netloc.lower(), "robots": e["robots"], "allowed": True, "rule": None}
    if e["robots"] in ("blocked", "unreachable"):
        out.update(allowed=False, rule=f"robots.txt {e['robots']}: treated as disallow all")
        return out
    for token in (TOKEN, "*"):
        rules = [r for g in _groups_for(e["groups"], token) for r in g["rules"]]
        ok, rule = _decide(rules, path)
        if not ok:
            out.update(allowed=False, rule=f"{rule} (User-agent: {token})")
            return out
    return out


def check(url, stats=None):
    """-> (ok, why). Not enforced in this process -> (True, 'not enforced'). A refusal is counted in stats and never requested."""
    if not ENFORCE:
        return True, "not enforced"
    try:
        pol = policy(url)
    except Exception as ex:      # never fetch on a broken check
        pol = {"allowed": False, "rule": f"robots check failed: {type(ex).__name__}"}
    if pol["allowed"]:
        return True, "allowed"
    if stats is not None:
        stats["robots_disallowed"] = stats.get("robots_disallowed", 0) + 1
        ex_ = stats.setdefault("robots_examples", [])
        if len(ex_) < 5:
            ex_.append({"url": url[:200], "rule": pol.get("rule")})
    return False, pol.get("rule") or "disallowed"


if __name__ == "__main__":
    import sys
    for u in sys.argv[1:]:
        print(json.dumps({"url": u, **policy(u)}))
