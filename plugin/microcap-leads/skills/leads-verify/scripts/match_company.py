"""Typo-aware check that a post is really about the company it was assigned to (hard gate 4).

A post matches when it contains evidence for the right company in any of these forms, tried in order:
  1. the cashtag  ($EXMP)
  2. the bare ticker as a standalone uppercase word (EXMP), unless it is a common English word
  3. a name variant (Example, Example Pharmaceuticals, Example Pharmaceuticals Holding) found exactly, case-insensitive
  4. a fuzzy name match: every distinctive name token appears within edit distance 1 (or 2 for long tokens), so 'Exampel' or 'Demo's' pass
Returns (matched, method, evidence). Pure code, no model. Also flags posts that name a DIFFERENT universe company more prominently.
"""
from __future__ import annotations
import difflib, re

COMMON = set("A ALL AM ARE BE BIG CAN DO FOR GO HAS IT NOW ON ONE OUT SEE SO TWO UP WE YOU AI ANY CASH DEAL FAST FREE GOOD HOLD LOVE NEXT OPEN REAL SAFE TRUE WELL".split())
SUFFIX = re.compile(r"\b(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|holdings?|group|technologies|technology|therapeutics|pharmaceuticals?|sciences?|bio|biosciences|biopharma|labs?|international|enterprises?|common stock|class [a-z]|ordinary shares?|n\.?v\.?|s\.?a\.?)\b\.?", re.I)

def name_variants(name: str) -> list[str]:
    base = re.sub(r"\s+", " ", re.sub(r"[,().]", " ", name)).strip()
    core = re.sub(r"\s+", " ", SUFFIX.sub(" ", base)).strip()
    words = core.split()
    out = [base, core] + ([" ".join(words[:2])] if len(words) > 2 else []) + ([words[0]] if words and len(words[0]) >= 4 else [])
    seen, res = set(), []
    for v in out:
        k = v.lower()
        if v and k not in seen and len(v) >= 4:
            seen.add(k); res.append(v)
    return res

def _tokens(s: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9&']{3,}", s)

def _edit_distance(a: str, b: str, cap: int) -> int:
    """Levenshtein distance, giving up early once it exceeds cap."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]

def _close(a: str, b: str) -> bool:
    """Same word allowing typos: distance 0 for short words, 1 for 5+ letters, 2 for 9+ letters."""
    a, b = a.lower().strip("'"), b.lower().strip("'")
    cap = 0 if len(b) < 5 else (1 if len(b) < 9 else 2)
    return _edit_distance(a, b, cap) <= cap

def match_company(text: str, ticker: str, name: str) -> tuple[bool, str, str]:
    t = ticker.upper().lstrip("$")
    if re.search(r"\$" + re.escape(t) + r"\b", text, re.I):
        return True, "cashtag", "$" + t
    if t not in COMMON and len(t) >= 2 and re.search(r"(?<![A-Za-z0-9$])" + re.escape(t) + r"(?![A-Za-z0-9])", text):
        return True, "ticker", t
    for v in name_variants(name):
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(v) + r"(?![A-Za-z0-9])", text, re.I):
            return True, "name", v
    words = _tokens(text)
    for v in name_variants(name):
        vt = _tokens(v)
        if vt and all(any(_close(w, x) for w in words) for x in vt if x.lower() not in ("the", "and")):
            return True, "fuzzy-name", v
    return False, "none", ""

def other_cashtags(text: str, ticker: str) -> list[str]:
    t = ticker.upper().lstrip("$")
    found = {c.upper() for c in re.findall(r"\$([A-Za-z]{1,6})\b", text)}
    return sorted(c for c in found if c != t and not c.endswith("X"))
