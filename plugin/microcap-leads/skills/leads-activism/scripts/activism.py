"""Activism exclusion list: which universe companies already have an activist, per Schedule 13D Item 4 and contested-proxy filings.

Not a lead source. The client does not want leads at companies where an activist is already engaged, so verify_leads.py
drops leads at companies marked activist=true here (reason 'activism: existing activist 13D').

  recheck python activism.py recheck --out LIST --tickers T1,T2 --work DIR [--months 24] [--decisions decisions.json]
          G1: re-scan only these companies (no full rescan) and replace their rows in LIST (asof unchanged; each rechecked row gets
          rechecked: <date>). A contested proxy or a rule-activist 13D marks the company activist; an ambiguous 13D needs a decision in
          --decisions (refuses otherwise); a company with no 13D and no contest in the window is dropped from LIST.
  fresh   python activism.py fresh --out LIST [--max-age-days 30]
          Prints {exists, asof, age_days, fresh, activist}. The orchestrator rebuilds the list only when it is missing or stale.
  scan    python activism.py scan --universe universe.json --work DIR [--months 24] [--rps 7]
          For every ticker: map to CIK (sec.gov/files/company_tickers.json), read data.sec.gov/submissions/CIK##########.json
          (lists filings where the company is the subject, including 13Ds filed by others), keep 'SC 13D', 'SC 13D/A',
          'SCHEDULE 13D', 'SCHEDULE 13D/A' filed inside the window, fetch each filing and extract Item 4 (Purpose of Transaction).
          Structured filings (2025+): raw primary_doc.xml, <item4><transactionPurpose>. Older HTML/TXT: text between 'Item 4' and 'Item 5',
          filer from the .hdr.sgml header. Amendments that do not restate Item 4 fall back to up to 6 older 13Ds of the same company.
          A contested-proxy filing (PREC14A, DEFC14A, DFAN14A, PRRN14A, PREC14C, DEFC14C; G1: was PREC14A/DEFC14A only) inside the
          window marks the company activist without reading any 13D, whether or not the company also has a 13D.
          G1: submissions are cached per day (a reused work dir never serves a stale filing list).
          Keyword rules classify each Item 4: activist | passive | ambiguous (insider/control signals or soft activist words).
          Writes DIR/activism_raw.json and DIR/ambiguous.json (the excerpts a model must read). Raw HTTP responses cached in DIR/cache.
  decide  python activism.py decide --work DIR --decisions decisions.json --out LIST
          decisions.json = {"<accession>": {"activist": true|false, "why": "..."}} written after reading ambiguous.json.
          Every ambiguous filing must have a decision (the command refuses otherwise). Writes one row per company with any 13D.

SEC fair access: <= --rps requests/second (default 7, cap 8), User-Agent with contact email.
"""
import argparse, html, json, os, re, sys, time, urllib.error, urllib.request
from datetime import date, datetime, timedelta

UA = "microcap-leads research (contact: amermans@ucsd.edu)"
FORMS = {"SC 13D", "SC 13D/A", "SCHEDULE 13D", "SCHEDULE 13D/A"}
CONTESTED = {"PREC14A", "DEFC14A", "DFAN14A", "PRRN14A", "PREC14C", "DEFC14C"}   # G1: all contested-solicitation forms

# ------------------------------------------------------------------ HTTP (rate limited, cached)
_last = [0.0]
STATS = {"requests": 0, "cache_hits": 0, "errors": 0}


def fetch(url, cache_dir, rps, as_json=False):
    key = re.sub(r"[^A-Za-z0-9._-]", "_", url.split("://", 1)[1])[-180:]
    if "data.sec.gov/submissions/" in url or url.endswith("company_tickers.json"):
        key = date.today().isoformat() + "_" + key       # G1: filing lists change daily; documents never do
    cf = os.path.join(cache_dir, key)
    if os.path.exists(cf):
        STATS["cache_hits"] += 1
        raw = open(cf, encoding="utf-8").read()
        return json.loads(raw) if as_json and raw else (raw or None)
    for attempt in range(4):
        wait = 1.0 / min(rps, 8.0) - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=40) as r:
                STATS["requests"] += 1
                raw = r.read().decode("utf-8", "replace")
            open(cf, "w", encoding="utf-8").write(raw)
            return json.loads(raw) if as_json else raw
        except urllib.error.HTTPError as e:
            STATS["requests"] += 1
            if e.code == 404:
                open(cf, "w", encoding="utf-8").write("")
                return None
            if e.code in (403, 429):        # SEC throttle: back off, never bypass
                time.sleep(15 * (attempt + 1))
            else:
                time.sleep(2)
        except Exception:
            time.sleep(2)
    STATS["errors"] += 1
    return None


# ------------------------------------------------------------------ Item 4 extraction
def strip_html(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s).replace("\xa0", " ")
    return re.sub(r"[ \t\r\f\v]+", " ", s)


def xml_tag(x, tag):
    m = re.search(rf"(?s)<{tag}>(.*?)</{tag}>", x)
    return html.unescape(m.group(1)).strip() if m else ""


def item4_from_text(t):
    starts = [m for m in re.finditer(r"(?i)item\s*4\s*[\.:\-–—]?\s*(\(?[a-z]?\)?\s*)?purpose", t)]
    if not starts:
        starts = [m for m in re.finditer(r"(?i)\bitem\s*4\b", t)]
    if not starts:
        return ""
    s = starts[0].start()
    end = re.compile(r"(?i)\bitem\s*5\b")
    m = end.search(t, s + 20)
    return re.sub(r"\s+", " ", t[s:(m.start() if m else s + 6000)]).strip()


def parse_filing(cik, acc, primary, cache, rps):
    """Returns dict(filer, item4, filer_text) for one 13D filing."""
    nod = acc.replace("-", "")
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{nod}/"
    if primary.endswith(".xml"):
        x = fetch(base + primary.split("/")[-1], cache, rps) or ""
        persons = re.findall(r"(?s)<reportingPersonName>(.*?)</reportingPersonName>", x)
        it2 = xml_tag(x, "item2"); it6 = xml_tag(x, "item6")
        return {"filer": "; ".join(dict.fromkeys(html.unescape(p).strip() for p in persons))[:200],
                "item4": re.sub(r"\s+", " ", xml_tag(xml_tag(x, "item4") and x, "transactionPurpose")).strip(),
                "context": re.sub(r"\s+", " ", strip_html(it2 + " " + it6))[:3000], "doc": base + primary}
    doc = fetch(base + primary, cache, rps) or ""
    t = strip_html(doc)
    hdr = fetch(base + acc + ".hdr.sgml", cache, rps) or ""
    m = re.search(r"(?s)<FILED-BY>.*?<CONFORMED-NAME>([^\n<]+)", hdr) or re.search(r"(?s)FILED BY:.*?COMPANY CONFORMED NAME:\s*([^\n]+)", hdr)
    m2 = re.search(r"(?is)item\s*2\b.{0,3000}", t)
    return {"filer": (m.group(1).strip() if m else ""), "item4": item4_from_text(t), "context": (m2.group(0) if m2 else "")[:3000], "doc": base + primary}


# ------------------------------------------------------------------ classification
STRONG = [  # specific actions to influence control or management (not the generic (a)-(j) reservation list)
    (r"\b(delivered|sent|issued|submitted|wrote|publicly released)\b[^.]{0,60}\bletter\b", "letter to the board/company"),
    (r"\bletter (to|addressed to) the (board|company|issuer|shareholders|stockholders)", "letter to the board/company"),
    (r"proxy (contest|fight|solicitation)|solicit(ing|ation of)? proxies|(preliminary|definitive) proxy statement|consent solicitation", "proxy contest / solicitation"),
    (r"notice of (its |their |his )?(intent(ion)?|intent) to nominate|nomination notice|notice of nomination|(intends|intend|plans) to nominate|nominated? (\w+ ){0,4}(candidates|nominees) for (election|the board)", "board nominations"),
    (r"cooperation agreement|nomination agreement|settlement agreement with the (company|issuer)|board representation agreement", "settlement / cooperation agreement"),
    (r"(call|request(ed)?|demand(ed)?)\b[^.]{0,40}special meeting|special meeting\b[^.]{0,40}(request|demand)", "special meeting request"),
    (r"section 220|books and records|stockholder list demand|shareholder list demand", "books-and-records demand"),
    (r"(urg(e|es|ed|ing)|call(s|ed)? (on|upon)|press(ed|ing)?|demand(s|ed)?) the (board|company|issuer|management)", "urging the board"),
    (r"(withhold|vote against)\b[^.]{0,60}(director|nominee|proposal|say.on.pay)", "vote-no campaign"),
    (r"(remov(e|al) of|replac(e|ing|ement of)) (\w+ ){0,3}(directors?|the board|chief executive|ceo|management)", "replace directors or management"),
    (r"(explore|pursue|evaluate|undertake)\b[^.]{0,40}(sale of the (company|issuer)|strategic alternatives)\b[^.]{0,80}(urg|recommend|believe|call|should)", "pushing a sale / strategic alternatives"),
]
SOFT = [  # words that also appear in activist filings but need a reader
    (r"\b(has|have|had) (engaged|held|participated) in (discussions|conversations|communications|meetings) with (members of )?(management|the board)", "past discussions with management/board"),
    (r"strategic alternatives|sale of the (company|issuer)|unsolicited|non-binding (proposal|indication|offer)|proposal to acquire|going.private", "sale / takeover / going-private"),
    (r"board (seat|representation)|appointed to the board|right to designate|designat(e|ed) (\w+ ){0,3}director", "board seat / designation"),
    (r"undervalued|underperform|poor (performance|governance)|corporate governance (concerns|deficiencies)|capital allocation", "criticism"),
    (r"\bnominat", "nomination word"),
    (r"\bproxy\b", "proxy word"),
]
INSIDER = r"(chief executive|chief financial|chief operating|president|chairman|chairwoman|co-founder|founder|executive officer|officer and director|serves as (a )?director|member of the board|director of the (issuer|company))"
CONTROL = r"merger agreement|agreement and plan of merger|securities purchase agreement|share exchange|stock purchase agreement|voting agreement|support agreement|business combination|change (of|in) control of the issuer|private placement|subscription agreement"


def classify(item4, context=""):
    low = item4.lower()
    strong = sorted({lab for p, lab in STRONG if re.search(p, low)})
    soft = sorted({lab for p, lab in SOFT if re.search(p, low)})
    insider = bool(re.search(INSIDER, (low + " " + context.lower())))
    control = bool(re.search(CONTROL, low))
    if not item4:
        return "unknown", [], "no Item 4 text"
    if strong and not insider and not control:
        return "activist", strong, "keyword: " + ", ".join(strong)
    if strong or soft:
        tags = strong + soft + (["insider"] if insider else []) + (["control transaction"] if control else [])
        return "ambiguous", tags, "needs reading: " + ", ".join(tags)
    if insider or control:
        return "passive", [], "insider/control holder, no activist plans" if insider else "control transaction, no activist plans"
    return "passive", [], "investment purposes, generic reservation of rights"


def excerpt(item4, tags):
    """<=300 chars around the first activist/soft hit, or the start."""
    low = item4.lower()
    pos = None
    for p, _ in STRONG + SOFT:
        m = re.search(p, low)
        if m and (pos is None or m.start() < pos):
            pos = m.start()
    s = max(0, (pos or 0) - 100)
    return (("..." if s else "") + item4[s:s + 290]).strip()[:300]


# ------------------------------------------------------------------ scan
def filings_in(sub, cache, rps):
    rec = sub["filings"]["recent"]
    out = [(rec["form"][i], rec["filingDate"][i], rec["accessionNumber"][i], rec["primaryDocument"][i]) for i in range(len(rec["form"]))]
    oldest = rec["filingDate"][-1] if rec["filingDate"] else "9999"
    return out, oldest, sub["filings"].get("files", [])


def scan_company(t, name, cik, cache, rps, cutoff):
    """One company's 13D / contested-proxy record (None if SEC has no submissions for the CIK)."""
    sub = fetch(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", cache, rps, as_json=True)
    if not sub:
        return None
    fl, oldest, files = filings_in(sub, cache, rps)
    if oldest > cutoff:   # recent block does not reach back to the window start: read the older pages that overlap it
        for f in files:
            if f.get("filingTo", "0") >= cutoff:
                d = fetch("https://data.sec.gov/submissions/" + f["name"], cache, rps, as_json=True) or {}
                if d.get("form"):
                    fl += [(d["form"][i], d["filingDate"][i], d["accessionNumber"][i], d["primaryDocument"][i]) for i in range(len(d["form"]))]
    d13 = sorted({x for x in fl if x[0] in FORMS}, key=lambda x: x[1], reverse=True)
    inwin = [x for x in d13 if x[1] >= cutoff]
    contested = sorted({x for x in fl if x[0] in CONTESTED and x[1] >= cutoff}, key=lambda x: x[1], reverse=True)
    if not inwin and not contested:
        return {"ticker": t, "name": name, "cik": cik, "n_13d_in_window": 0, "filings": []}
    older = [x for x in d13 if x[1] < cutoff][:6]
    parsed = []
    if contested:     # a proxy contest is activism by itself; no need to read the 13Ds
        form, filed, acc, prim = contested[0]
        parsed.append({"form": form, "filed": filed, "accession": acc, "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{prim}",
                       "filer": "", "item4": "", "kind": "activist", "tags": ["contested proxy"], "why": f"contested-proxy filing {form} on {filed}", "in_window": True})
        inwin = []
    for form, filed, acc, prim in inwin:
        p = parse_filing(cik, acc, prim, cache, rps)
        kind, tags, why = classify(p["item4"], p["context"])
        parsed.append({"form": form, "filed": filed, "accession": acc, "url": p["doc"], "filer": p["filer"], "item4": p["item4"][:4000],
                       "kind": kind, "tags": tags, "why": why, "in_window": True})
        if kind == "activist":
            break           # one confirmed activist filing is enough for the exclusion
    if not contested and not any(x["kind"] != "unknown" for x in parsed):   # amendments only, none restating Item 4: read older 13Ds
        for form, filed, acc, prim in older:
            p = parse_filing(cik, acc, prim, cache, rps)
            kind, tags, why = classify(p["item4"], p["context"])
            parsed.append({"form": form, "filed": filed, "accession": acc, "url": p["doc"], "filer": p["filer"], "item4": p["item4"][:4000],
                           "kind": kind, "tags": tags, "why": why + " (Item 4 from an older 13D; in-window amendments did not restate it)", "in_window": False})
            if kind != "unknown":
                break
    return {"ticker": t, "name": name, "cik": cik, "n_13d_in_window": len(inwin), "filings": parsed}


def scan(a):
    cache = os.path.join(a.work, "cache"); os.makedirs(cache, exist_ok=True)
    rows = json.load(open(a.universe, encoding="utf-8"))["rows"]
    today = date.today(); cutoff = (today - timedelta(days=int(a.months * 30.44))).isoformat()
    ct = fetch("https://www.sec.gov/files/company_tickers.json", cache, a.rps, as_json=True) or {}
    tmap = {v["ticker"].upper(): int(v["cik_str"]) for v in ct.values()}
    if a.limit:
        rows = rows[: a.limit]
    companies, nocik, t0 = [], [], time.time()
    for n, r in enumerate(rows):
        t = r["ticker"].upper()
        cik = tmap.get(t) or tmap.get(t.replace("-", ".")) or tmap.get(t.replace(".", "-"))
        if not cik:
            nocik.append(t); continue
        c = scan_company(t, r["name"], cik, cache, a.rps, cutoff)
        if c is None:
            nocik.append(t); continue
        if not c["filings"]:
            continue
        companies.append(c)
        if n % 100 == 0:
            print(json.dumps({"progress": n, "with_13d": len(companies), **STATS, "s": round(time.time() - t0)}), file=sys.stderr, flush=True)
    amb = [{"ticker": c["ticker"], "name": c["name"], "accession": f["accession"], "filer": f["filer"], "form": f["form"], "filed": f["filed"], "tags": f["tags"],
            "item4": f["item4"][:2500]} for c in companies if not any(f["kind"] == "activist" for f in c["filings"]) for f in c["filings"] if f["kind"] == "ambiguous"]
    doc = {"asof": today.isoformat(), "window_months": a.months, "cutoff": cutoff, "checked": len(rows) - len(nocik), "no_cik": nocik, "companies": companies, "http": STATS}
    json.dump(doc, open(os.path.join(a.work, "activism_raw.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(amb, open(os.path.join(a.work, "ambiguous.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"universe": len(rows), "checked": doc["checked"], "no_cik": len(nocik), "with_13d": len(companies),
                      "activist_by_rule": sum(any(f["kind"] == "activist" for f in c["filings"]) for c in companies),
                      "ambiguous_filings": len(amb), "ambiguous_companies": len({x["ticker"] for x in amb}), **STATS, "seconds": round(time.time() - t0)}))


# ------------------------------------------------------------------ fresh
def fresh(a):
    if not os.path.exists(a.out):
        print(json.dumps({"exists": False, "fresh": False, "out": a.out})); return
    d = json.load(open(a.out, encoding="utf-8-sig"))
    asof = d.get("asof") if isinstance(d, dict) else None
    try:
        age = (date.today() - date.fromisoformat(asof)).days
    except Exception:
        age = None
    rows = d.get("companies", []) if isinstance(d, dict) else d
    print(json.dumps({"exists": True, "asof": asof, "age_days": age, "fresh": age is not None and age <= a.max_age_days,
                      "companies": len(rows), "activist": sum(1 for r in rows if isinstance(r, dict) and r.get("activist")), "out": a.out}))


# ------------------------------------------------------------------ decide
def decide(a):
    raw = json.load(open(os.path.join(a.work, "activism_raw.json"), encoding="utf-8"))
    dec = json.load(open(a.decisions, encoding="utf-8")) if a.decisions and os.path.exists(a.decisions) else {}
    out, missing, n_read = [], [], 0
    for c in raw["companies"]:
        fs = c["filings"]
        for f in fs:
            if f["kind"] == "ambiguous":
                d = dec.get(f["accession"])
                if d is None:
                    if not any(x["kind"] == "activist" for x in fs):
                        missing.append(f["accession"])
                    continue
                f["kind"] = "activist" if d["activist"] else "passive"
                f["why"] = "read: " + d["why"]; n_read += 1
        act = [f for f in fs if f["kind"] == "activist"]
        pick = act[0] if act else next((f for f in fs if f["kind"] != "unknown"), fs[0])
        out.append({"ticker": c["ticker"], "name": c["name"], "cik": c["cik"], "activist": bool(act), "filer": pick["filer"], "form": pick["form"],
                    "filed": pick["filed"], "url": pick["url"], "item4_excerpt": excerpt(pick["item4"], pick["tags"]) if pick["item4"] else "",
                    "why": pick["why"], "n_13d_in_window": c["n_13d_in_window"]})
    if missing and not a.allow_undecided:
        raise SystemExit(f"{len(missing)} ambiguous filings have no decision, e.g. {missing[:5]}; read ambiguous.json and add them to {a.decisions}")
    out.sort(key=lambda r: (not r["activist"], r["ticker"]))
    doc = {"asof": raw["asof"], "window_months": raw["window_months"], "source": "SEC EDGAR submissions + Schedule 13D Item 4", "checked": raw["checked"],
           "companies": out}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(doc, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"checked": raw["checked"], "with_13d": len(out), "activist": sum(r["activist"] for r in out), "decided_by_reading": n_read,
                      "undecided": len(missing)}))


# ------------------------------------------------------------------ recheck (G1: a few companies, no full rescan)
def recheck(a):
    cache = os.path.join(a.work, "cache"); os.makedirs(cache, exist_ok=True)
    doc = json.load(open(a.out, encoding="utf-8-sig"))
    rows = doc.get("companies", []) if isinstance(doc, dict) else doc
    by_t = {r["ticker"].upper(): r for r in rows if isinstance(r, dict) and r.get("ticker")}
    dec = json.load(open(a.decisions, encoding="utf-8")) if a.decisions and os.path.exists(a.decisions) else {}
    cutoff = (date.today() - timedelta(days=int(a.months * 30.44))).isoformat()
    ct = fetch("https://www.sec.gov/files/company_tickers.json", cache, a.rps, as_json=True) or {}
    tmap = {v["ticker"].upper(): (int(v["cik_str"]), v.get("title") or "") for v in ct.values()}
    out, missing = {}, []
    for t in [x.strip().upper() for x in a.tickers.split(",") if x.strip()]:
        cik, title = tmap.get(t) or ((by_t.get(t) or {}).get("cik"), "")
        if not cik:
            out[t] = {"error": "no CIK"}; continue
        c = scan_company(t, (by_t.get(t) or {}).get("name") or title, int(cik), cache, a.rps, cutoff)
        if c is None:
            out[t] = {"error": "no submissions"}; continue
        fs = c["filings"]
        if not fs:
            by_t.pop(t, None); out[t] = {"activist": False, "why": "no 13D or contested proxy in the window (row removed)"}; continue
        for f in fs:
            if f["kind"] == "ambiguous" and not any(x["kind"] == "activist" for x in fs):
                d = dec.get(f["accession"])
                if d is None:
                    missing.append(f["accession"]); continue
                f["kind"] = "activist" if d["activist"] else "passive"; f["why"] = "read: " + d["why"]
        actf = [f for f in fs if f["kind"] == "activist"]
        pick = actf[0] if actf else next((f for f in fs if f["kind"] != "unknown"), fs[0])
        by_t[t] = {"ticker": t, "name": c["name"], "cik": c["cik"], "activist": bool(actf), "filer": pick["filer"], "form": pick["form"],
                   "filed": pick["filed"], "url": pick["url"], "item4_excerpt": excerpt(pick["item4"], pick["tags"]) if pick["item4"] else "",
                   "why": pick["why"], "n_13d_in_window": c["n_13d_in_window"], "rechecked": date.today().isoformat()}
        out[t] = {"activist": bool(actf), "form": pick["form"], "filed": pick["filed"], "why": pick["why"]}
    if missing:
        raise SystemExit(f"{len(missing)} ambiguous filings need a decision (read them, add to --decisions): {missing[:5]}")
    new_rows = sorted(by_t.values(), key=lambda r: (not r.get("activist"), r["ticker"]))
    if isinstance(doc, dict):
        doc["companies"] = new_rows
        doc.setdefault("rechecks", []).append({"on": date.today().isoformat(), "tickers": sorted(out)})
    else:
        doc = new_rows
    json.dump(doc, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"rechecked": out, **STATS}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("scan"); s.add_argument("--universe", required=True); s.add_argument("--work", required=True)
    s.add_argument("--months", type=float, default=24); s.add_argument("--rps", type=float, default=7); s.add_argument("--limit", type=int, default=0)
    d = sp.add_parser("decide"); d.add_argument("--work", required=True); d.add_argument("--decisions", default=""); d.add_argument("--out", required=True)
    d.add_argument("--allow-undecided", action="store_true")
    rc = sp.add_parser("recheck"); rc.add_argument("--out", required=True); rc.add_argument("--tickers", required=True); rc.add_argument("--work", required=True)
    rc.add_argument("--months", type=float, default=24); rc.add_argument("--rps", type=float, default=7); rc.add_argument("--decisions", default="")
    f = sp.add_parser("fresh"); f.add_argument("--out", required=True); f.add_argument("--max-age-days", type=int, default=30)
    a = ap.parse_args()
    if a.cmd == "scan":
        os.makedirs(a.work, exist_ok=True); scan(a)
    elif a.cmd == "fresh":
        fresh(a)
    elif a.cmd == "recheck":
        os.makedirs(a.work, exist_ok=True); recheck(a)
    else:
        decide(a)
