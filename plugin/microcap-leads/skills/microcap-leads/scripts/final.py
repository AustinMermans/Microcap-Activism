"""Final selection: merge reviewed leads from the seed and snowball rounds. Pure code over live-gated leads.

  python final.py --round DIR [--target 100] [--max-share 0.6] [--min-non-stocktwits 0.2] [--activism LIST] [--non-us LIST]

1. merge     DIR/leads.json, DIR/expand/leads.json and (V1) every DIR/loop_<n>/leads.json (any may be missing).
             When RUN/run.json requires qualification QA, every nonempty round must have a complete, current independent
             review ledger. After a confirmed weekly quota stop, unreviewed rounds can be left out. Only approved leads enter delivery.
2. lists     drop leads at activist=true companies and at non-U.S. companies again (cheap; a list may have been refreshed between the
             finishes). Defaults: the plugin's snapshots <plugin>/data/activism.json and non_us.json; a missing activism list or --activism none stops (gate 5 fails closed).
2b. history  (O0) people in RUN/history_persons.txt (the delivery history loaded by state.py init) are dropped, unless the run was
             started with --include-history-repeats (counted as dropped_history_person / history_repeat_leads_allowed)
3. person    one lead per person (site + author): the best by the ranking key below
4. rank      V2: the judge's crit_score (1-5), then owner_score (1-5), then tier (A, B, C), owner evidence (explicit, implied, weak),
             complaint strength, recency. Scores are joined from each round's judged list (judged_pregrade.jsonl / judged.jsonl);
             leads without scores rank after scored ones of the same tier order.
5. target    at most --target leads (cut from the bottom of the ranking)
6. diversity (C1, requirements section 5) NO lead that passed the gates is deleted for a site share. The list should come from at least
             2 sites, no site above --max-share (60 percent) and at least --min-non-stocktwits (20 percent) from sites other than StockTwits.
             The script reports site shares and sets needs_widening=true (with the reasons) when the list misses any of these; the
             orchestrator then widens other venues and the snowball before delivering, and says so if the list stays narrow.
7. events    (O2) when DIR/events.json exists (events.py scan, the EVENTS step), each lead at a company with a fresh SEC event gets the
             company's top event, written by code from the scan: event_type, event_label, event_form, event_date, event_url, event_score,
             event_types (to show the filing context for the lead); leads_from_event_companies and their share are reported.
             Events never change selection or ranking.
Writes DIR/delivered.json (lead fields plus tier and rank) and DIR/stages/final.json; prints delivered, per-site counts and shares, tiers,
single_site, needs_widening and why.
"""
import argparse, glob, json, os, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collections import Counter

DATA = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "data"))

TIER = {"A": 2, "B": 1, "C": 0}
OWNER = {"explicit": 2, "implied": 1, "strong": 1, "weak": 0}


def load(p):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else []


def tier_of(l):
    if l.get("tier") in TIER:
        return l["tier"]
    o = l.get("owner_evidence") or {"strong": "implied"}.get(l.get("ownership"), l.get("ownership"))
    s = int(l.get("strength") or (2 if l.get("complaint") == "specific" else 1))
    return "A" if o == "explicit" and s >= 2 else "B" if (o == "implied" and s >= 2) or (o == "explicit" and s == 1) else "C"


def score(x):
    try:
        v = int(x)
        return v if 1 <= v <= 5 else 0
    except (TypeError, ValueError):
        return 0


def key(l):
    # V2: the judge's 1-5 criticism score first, then its 1-5 owner score, then the rubric tier, owner evidence, strength, recency
    return (score(l.get("crit_score")), score(l.get("owner_score")), TIER[l["tier"]], OWNER.get(l.get("owner_evidence") or l.get("ownership"), 0),
            int(l.get("strength") or 1), l.get("post_date") or "")


def judge_scores(d):
    """(id, ticker) -> (owner_score, crit_score) from a round's judged list (the judge's verdict fields; finish does not copy them)."""
    out = {}
    for fn in ("judged_pregrade.jsonl", "judged.jsonl"):
        p = os.path.join(d, fn)
        if not os.path.exists(p):
            continue
        for line in open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                j = r.get("judge") or {}
                if j.get("owner_score") is not None or j.get("crit_score") is not None:
                    out[(r["id"], (r.get("ticker_hint") or "").upper())] = (j.get("owner_score"), j.get("crit_score"))
    return out


def attach_scores(leads, d):
    sc = judge_scores(d)
    for l in leads:
        o, c = sc.get((l.get("id"), (l.get("ticker") or "").upper()), (l.get("owner_score"), l.get("crit_score")))
        l["owner_score"], l["crit_score"] = score(o) or None, score(c) or None
    return leads


def widening(leads, max_share, min_non_st):
    """Site-diversity check without deleting anything. Returns (needs_widening, reasons)."""
    n = len(leads)
    if not n:
        return True, ["no leads"]
    c = Counter(l["venue"] for l in leads)
    why = []
    if len(c) < 2:
        why.append(f"only one site ({next(iter(c))})")
    site, top = c.most_common(1)[0]
    if len(c) >= 2 and top > max_share * n + 1e-9:
        why.append(f"{site} supplies {top / n:.0%} (> {max_share:.0%})")
    non_st = n - c.get("stocktwits", 0)
    if non_st < min_non_st * n - 1e-9:
        why.append(f"sites other than StockTwits supply {non_st / n:.0%} (< {min_non_st:.0%})")
    return bool(why), why


def ticker_set(path, default, key):
    path = path or default
    if path == "none" or not os.path.exists(path):
        return set(), ("none" if path == "none" else f"missing: {path}")
    d = json.load(open(path, encoding="utf-8-sig"))
    rows = d.get("companies", []) if isinstance(d, dict) else d
    return {r["ticker"].upper() for r in rows if isinstance(r, dict) and r.get("ticker") and key(r)}, path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", required=True); ap.add_argument("--target", type=int, default=100)
    ap.add_argument("--max-share", type=float, default=0.6); ap.add_argument("--min-non-stocktwits", type=float, default=0.2)
    ap.add_argument("--activism", default=""); ap.add_argument("--non-us", default="")
    ap.add_argument("--allow-incomplete-qa", action="store_true", help="Skip unreviewed batches after a confirmed weekly quota stop")
    a = ap.parse_args()
    R = os.path.abspath(a.round)
    cfg = load(os.path.join(R, "run.json")) or {}
    qa_required = bool(isinstance(cfg, dict) and cfg.get("qualification_qa_required"))
    qa_counts = Counter()
    pending_qa_rounds = []
    def round_leads(d):
        raw = load(os.path.join(d, "leads.json"))
        if not qa_required or not raw:
            return raw
        if a.allow_incomplete_qa and not all(Path(d, name).is_file() for name in ("qa/decisions.json", "qualified_leads.json")):
            pending_qa_rounds.append(os.path.relpath(d, R))
            return []
        import qualification_qa
        try:
            accepted, counts = qualification_qa.accepted_at(Path(d))
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        qa_counts.update({"reviewed": counts["accepted"] + counts["rejected"],
                          "accepted": counts["accepted"], "rejected": counts["rejected"]})
        return accepted
    seed, snow = attach_scores(round_leads(R), R), attach_scores(round_leads(os.path.join(R, "expand")), os.path.join(R, "expand"))
    for l in seed:
        l.setdefault("found_by", "seed")
    for l in snow:
        l.setdefault("found_by", "snowball")
    # V1 state-graph runs: every RUN/loop_<n>/leads.json (loop 1 is the seed; later loops mix snowball and exploration)
    for d in sorted(glob.glob(os.path.join(R, "loop_*")), key=lambda p: int(os.path.basename(p)[5:]) if os.path.basename(p)[5:].isdigit() else 0):
        part = attach_scores(round_leads(d), d)
        for l in part:
            l.setdefault("found_by", os.path.basename(d))
        (seed if os.path.basename(d) == "loop_1" else snow).extend(part)
    if a.activism == "none":
        raise SystemExit("gate 5 (no existing activist) cannot be skipped")
    act, act_src = ticker_set(a.activism, os.path.join(DATA, "activism.json"), lambda r: r.get("activist"))
    if act_src.startswith("missing"):
        raise SystemExit(f"gate 5 (no existing activist) needs the activism list; {act_src}")
    if a.non_us == "none":
        raise SystemExit("the U.S.-HQ list cannot be skipped")
    nus, nus_src = ticker_set(a.non_us, os.path.join(DATA, "non_us.json"), lambda r: True)
    if nus_src.startswith("missing"):
        raise SystemExit(f"gate 6 (U.S. headquarters) needs the non-U.S. list; {nus_src}")
    merged = [l for l in seed + snow if l["ticker"].upper() not in act]
    n_act = len(seed) + len(snow) - len(merged)
    n0 = len(merged)
    merged = [l for l in merged if l["ticker"].upper() not in nus]
    n_nus = n0 - len(merged)
    # Exclude leads scored 1 on ownership or criticism.
    n1 = len(merged)
    merged = [l for l in merged if not (l.get("owner_score") == 1 or l.get("crit_score") == 1)]
    n_score1 = n1 - len(merged)
    # O0: people in the delivery history (RUN/history_persons.txt, written by state.py init) are never delivered again unless the run
    # was started with --include-history-repeats (backstop: prefilter already dropped their posts)
    n_hist, repeats = 0, 0
    hp = os.path.join(R, "history_persons.txt")
    if isinstance(cfg, dict) and os.path.exists(hp):
        import registry
        hk = {x.strip() for x in open(hp, encoding="utf-8") if x.strip()}
        if cfg.get("include_history_repeats"):
            repeats = sum(1 for l in merged if registry.person_key(l.get("venue"), l.get("author"), l.get("id")) in hk)
        else:
            n2 = len(merged)
            merged = [l for l in merged if registry.person_key(l.get("venue"), l.get("author"), l.get("id")) not in hk]
            n_hist = n2 - len(merged)
    best = {}
    for l in merged:
        l["tier"] = tier_of(l)
        k = ((l.get("venue") or "") + ":" + (l.get("author") or "")).lower()
        if k not in best or key(l) > key(best[k]):
            best[k] = l
    ranked = sorted(best.values(), key=key, reverse=True)
    sites = {l["venue"] for l in ranked}
    single = len(sites) == 1
    final = ranked[: a.target]          # C1: no deletion for site share; widen instead
    need, why = widening(final, a.max_share, a.min_non_stocktwits)
    for i, l in enumerate(final, 1):
        l["rank"] = i
    # O2: the company's top SEC event (events.py scan) on each lead; code copies it from RUN/events.json, never a model
    evd = load(os.path.join(R, "events.json"))
    evmap = (evd.get("events") if isinstance(evd, dict) else None) or {}
    for l in final:
        c = evmap.get((l.get("ticker") or "").upper())
        top = (c or {}).get("top") or {}
        l.update({"event_type": top.get("type"), "event_label": top.get("label"), "event_form": top.get("form"), "event_date": top.get("date"),
                  "event_url": top.get("url"), "event_score": (c or {}).get("score"), "event_types": ",".join((c or {}).get("types") or []) or None})
    os.makedirs(os.path.join(R, "stages"), exist_ok=True)
    json.dump(final, open(os.path.join(R, "delivered.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    per_site = dict(Counter(l["venue"] for l in final))
    tiers = {t: sum(1 for l in final if l["tier"] == t) for t in "ABC"}
    n = len(final)
    out = {"delivered": n, "sites": per_site, "site_shares": {s: round(c / n, 3) for s, c in per_site.items()} if n else {},
           "qualification_qa_required": qa_required, "qualification_qa": dict(qa_counts) if qa_required else None,
           "pending_qa_rounds": pending_qa_rounds,
           "tiers": tiers, "crit_scores": dict(sorted(Counter(l.get("crit_score") or 0 for l in final).items())),
           "owner_scores": dict(sorted(Counter(l.get("owner_score") or 0 for l in final).items())), "quality_ab_share": round((tiers["A"] + tiers["B"]) / n, 3) if n else None, "a_share": round(tiers["A"] / n, 3) if n else None,
           "single_site": single, "needs_widening": need, "widening_why": why,
           "non_stocktwits_share": round(1 - per_site.get("stocktwits", 0) / n, 3) if n else None, "from_seed": len(seed), "from_snowball": len(snow), "found_by": dict(Counter(l["found_by"] for l in final)),
           "dropped_duplicate_person": len(merged) - len(ranked), "dropped_activism": n_act, "dropped_non_us": n_nus, "dropped_score_1": n_score1, "dropped_history_person": n_hist, "history_repeat_leads_allowed": repeats,
           "cut_to_target": max(0, len(ranked) - a.target), "activism_list": act_src, "non_us_list": nus_src, "companies": len({l["ticker"] for l in final}),
           "companies_with_2plus": sum(1 for v in Counter(l["ticker"] for l in final).values() if v >= 2)}
    if evmap or isinstance(evd, dict) and evd:
        ne = sum(1 for l in final if l.get("event_type"))
        out.update({"events_scanned": True, "companies_with_events": len(evmap), "leads_from_event_companies": ne,
                    "event_lead_share": round(ne / n, 3) if n else None,
                    "event_companies_with_leads": len({l["ticker"] for l in final if l.get("event_type")}),
                    "lead_event_types": dict(Counter(l["event_type"] for l in final if l.get("event_type")))})
    if need:
        out["action"] = ("widen before delivering: another slice with search.py seed and/or search.py expand with more pages on the "
                         "under-represented venues; never delete leads for a share. Say so if the list stays narrow.")
    if n < a.target:
        out["short_by"] = a.target - n
    json.dump(out, open(os.path.join(R, "stages", "final.json"), "w"), indent=1)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
