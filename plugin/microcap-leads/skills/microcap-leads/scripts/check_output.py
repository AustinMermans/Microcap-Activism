"""Code checks over a delivered leads.json (V1). No network: it re-checks what the gates already proved, on the file the client gets.

  python check_output.py --leads leads.json [--days 90] [--cap-max 3e8] [--out checks.json]

Checks (each lead): a link (http/https), a non-empty quote found verbatim in the post text (same normalization as gate 3), a market cap
<= cap-max with its source and as-of date, a post date inside the window, ticker and company present. List: at least one lead,
one lead per person (site + author), at least 2 sites; with --history-persons (O0) no person from the delivery history; with --events
(O2) event_attached: every lead at a company in RUN/events.json carries that company's top event (type, form, date, url) and no other
lead carries one. Prints and writes {"all_pass": bool, "n": N, "checks": {...}, "failures": [...]}.
"""
import argparse, json, os, sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "leads-verify", "scripts"))
from gates import quote_in_text, date_in_window, cap_in_range  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--leads", required=True); ap.add_argument("--days", type=int, default=90); ap.add_argument("--cap-max", type=float, default=3e8)
    ap.add_argument("--out", default="")
    ap.add_argument("--history-persons", default="", help="O0: person keys (venue:author) that must not be delivered (delivery history)")
    ap.add_argument("--events", default="", help="O2: RUN/events.json; checks that each lead carries its company's top SEC event")
    a = ap.parse_args()
    leads = json.load(open(a.leads, encoding="utf-8"))
    now = datetime.now(timezone.utc)
    names = ("link", "quote_in_text", "cap_with_source_date", "date_in_window", "ticker_company")
    bad = {k: [] for k in names}
    for l in leads:
        i = l.get("id") or l.get("url")
        if not str(l.get("url") or "").startswith(("http://", "https://")):
            bad["link"].append(i)
        if not quote_in_text(l.get("quote"), l.get("text") or "")[0]:
            bad["quote_in_text"].append(i)
        if not (cap_in_range(l.get("market_cap_usd"), 0.0, a.cap_max)[0] and l.get("market_cap_source") and l.get("market_cap_asof")):
            bad["cap_with_source_date"].append(i)
        try:
            okd = date_in_window(l.get("post_date"), now, a.days)[0]
        except Exception:
            okd = False
        if not okd:
            bad["date_in_window"].append(i)
        if not (l.get("ticker") and l.get("company")):
            bad["ticker_company"].append(i)
    people = [((l.get("venue") or l.get("site") or "") + ":" + (l.get("author") or "")).lower() for l in leads]
    sites = sorted({l.get("venue") or l.get("site") for l in leads})
    checks = {k: not v for k, v in bad.items()}
    checks["has_leads"] = len(leads) > 0
    checks["one_per_person"] = len(people) == len(set(people))
    checks["two_plus_sites"] = len(sites) >= 2
    if a.history_persons and os.path.exists(a.history_persons):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import registry
        hk = {x.strip() for x in open(a.history_persons, encoding="utf-8") if x.strip()}
        rep_ = [l.get("id") for l in leads if registry.person_key(l.get("venue"), l.get("author"), l.get("id")) in hk]
        checks["no_history_repeat"] = not rep_
        if rep_:
            bad["no_history_repeat"] = rep_
    if a.events and os.path.exists(a.events):
        evmap = (json.load(open(a.events, encoding="utf-8")) or {}).get("events") or {}
        badev = []
        for l in leads:
            top = (evmap.get((l.get("ticker") or "").upper()) or {}).get("top")
            want = (top["type"], top["form"], top["date"], top["url"]) if top else (None, None, None, None)
            if (l.get("event_type"), l.get("event_form"), l.get("event_date"), l.get("event_url")) != want:
                badev.append(l.get("id"))
        checks["event_attached"] = not badev
        if badev:
            bad["event_attached"] = badev
    out = {"all_pass": all(checks.values()), "n": len(leads), "sites": sites, "checks": checks,
           "failures": {k: v[:20] for k, v in bad.items() if v}}
    if a.out:
        json.dump(out, open(a.out, "w", encoding="utf-8"), indent=1)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
