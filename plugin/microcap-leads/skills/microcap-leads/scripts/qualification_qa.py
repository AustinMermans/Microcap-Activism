"""Independent current-rule qualification review for a state-graph loop.

  python qualification_qa.py prep --round RUN/loop_N
  # A fresh reviewer writes qa/verdict.json from qa/review_input.json.
  python qualification_qa.py apply --round RUN/loop_N --reviewer ROLE

The code validates full coverage, input fingerprints, decision consistency and literal
evidence. It cannot decide whether a nuanced holder or grievance claim is true; the
reviewer must apply the current rubric independently of the judge and grader.
"""
import argparse
import hashlib
import json
from pathlib import Path

RUBRIC = "holder-and-independent-grievance-v6"
HOLDER = {"explicit", "implied", "no", "unclear"}
GRIEVANCE = {"yes", "no", "unclear"}


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def leads_at(round_dir):
    path = round_dir / "leads.json"
    leads = read(path)
    if not isinstance(leads, list):
        raise ValueError(f"Missing or invalid gate-passed leads: {path}")
    return leads


def fingerprint(lead):
    fields = {key: lead.get(key) for key in ("id", "ticker", "venue", "author", "text", "quote", "post_date", "url")}
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def inputs(leads):
    out = []
    seen = set()
    for i, lead in enumerate(leads):
        identity = (lead.get("id"), lead.get("ticker"), lead.get("venue"))
        if not all(identity) or identity in seen or not lead.get("text"):
            raise ValueError(f"Gate-passed lead {i} has a missing or duplicate identity/text")
        seen.add(identity)
        out.append({"i": i, "fingerprint": fingerprint(lead), "ticker": lead.get("ticker"),
                    "venue": lead.get("venue"), "author": lead.get("author"), "url": lead.get("url"),
                    "text": lead.get("text"),
                    "verified_same_author_holding_context": lead.get("verified_same_author_holding_context")})
    return out


def input_digest(rows):
    return hashlib.sha256("\n".join(x["fingerprint"] for x in rows).encode("ascii")).hexdigest()


def prep(round_dir):
    leads = leads_at(round_dir)
    rows = inputs(leads)
    qa = round_dir / "qa"
    payload = {"rubric": RUBRIC, "n": len(rows), "input_digest": input_digest(rows), "items": rows}
    prior = read(qa / "review_input.json")
    if prior and prior.get("input_digest") != payload["input_digest"] and (qa / "decisions.json").is_file():
        raise ValueError("Gate-passed leads changed after qualification review; archive or reset the stale QA ledger explicitly")
    save(qa / "review_input.json", payload)
    if not rows:
        empty = {"rubric": RUBRIC, "n": 0, "input_digest": payload["input_digest"],
                 "reviewer": "automatic-empty", "items": [], "counts": {"accepted": 0, "rejected": 0}}
        save(qa / "decisions.json", empty)
        save(round_dir / "qualified_leads.json", [])
    return {"round": str(round_dir), "gate_passed": len(rows), "review_input": str(qa / "review_input.json"),
            "verdict_path": str(qa / "verdict.json"), "automatic_empty": not bool(rows)}


def evidence_in(span, lead):
    span = " ".join(str(span or "").split()).casefold()
    if len(span) < 8:
        return False
    texts = [lead.get("text") or "", lead.get("verified_same_author_holding_context") or ""]
    return any(span in " ".join(str(text).split()).casefold() for text in texts)


def validate(round_dir, verdict, reviewer):
    leads = leads_at(round_dir)
    source = inputs(leads)
    expected = input_digest(source)
    prepared = read(round_dir / "qa" / "review_input.json")
    if not isinstance(prepared, dict) or prepared.get("input_digest") != expected:
        raise ValueError("Review input missing or stale; run qualification_qa.py prep again")
    if not isinstance(verdict, dict) or verdict.get("rubric") != RUBRIC or verdict.get("n") != len(source) or verdict.get("input_digest") != expected:
        raise ValueError("Verdict rubric, count or input digest does not match the current gate-passed leads")
    items = verdict.get("items")
    if not isinstance(items, list) or len(items) != len(source):
        raise ValueError("Verdict must contain exactly one decision for every gate-passed lead")
    by_i = {}
    for item in items:
        if not isinstance(item, dict) or type(item.get("i")) is not int or item["i"] in by_i:
            raise ValueError("Verdict has a duplicate or invalid index")
        by_i[item["i"]] = item
    clean = []
    accepted = []
    for i, (lead, inp) in enumerate(zip(leads, source)):
        item = by_i.get(i)
        if not item or item.get("fingerprint") != inp["fingerprint"]:
            raise ValueError(f"Verdict missing or stale for lead {i}")
        holder = item.get("current_holder")
        grievance = item.get("independent_grievance")
        decision = item.get("quality")
        if holder not in HOLDER or grievance not in GRIEVANCE or decision not in {"good", "bad"}:
            raise ValueError(f"Invalid qualification labels for lead {i}")
        should_pass = holder in {"explicit", "implied"} and grievance == "yes"
        if (decision == "good") != should_pass:
            raise ValueError(f"Inconsistent qualification decision for lead {i}")
        if not str(item.get("reason") or "").strip():
            raise ValueError(f"Missing decision reason for lead {i}")
        if decision == "good" and (not evidence_in(item.get("holder_evidence"), lead)
                                   or not evidence_in(item.get("grievance_evidence"), lead)):
            raise ValueError(f"Good decision for lead {i} needs literal holder and independent-grievance evidence")
        clean.append({key: item.get(key) for key in ("i", "fingerprint", "current_holder", "independent_grievance",
                                                  "quality", "holder_evidence", "grievance_evidence", "reason")})
        if decision == "good":
            accepted.append(lead)
    return {"rubric": RUBRIC, "n": len(source), "input_digest": expected,
            "reviewer": reviewer, "items": clean,
            "counts": {"accepted": len(accepted), "rejected": len(source) - len(accepted)}}, accepted


def accepted_at(round_dir):
    leads = leads_at(round_dir)
    source = inputs(leads)
    saved = read(round_dir / "qa" / "decisions.json")
    if not isinstance(saved, dict) or not saved.get("reviewer"):
        raise ValueError(f"Independent qualification QA missing for {round_dir}; run qualification_qa.py prep/apply")
    checked, accepted = validate(round_dir, saved, saved["reviewer"])
    stored = read(round_dir / "qualified_leads.json")
    if stored != accepted:
        raise ValueError(f"Qualified lead file missing or stale for {round_dir}")
    return accepted, checked["counts"]


def apply(round_dir, reviewer):
    if not reviewer or reviewer == "automatic-empty":
        raise ValueError("Name the independent review agent with --reviewer")
    verdict = read(round_dir / "qa" / "verdict.json")
    result, accepted = validate(round_dir, verdict, reviewer)
    save(round_dir / "qa" / "decisions.json", result)
    save(round_dir / "qualified_leads.json", accepted)
    return {"round": str(round_dir), "gate_passed": result["n"], **result["counts"],
            "reviewer": reviewer, "qualified_file": str(round_dir / "qualified_leads.json")}


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest="command", required=True)
    for name in ("prep", "show", "apply", "check"):
        action = actions.add_parser(name)
        action.add_argument("--round", required=True)
        if name == "apply":
            action.add_argument("--reviewer", required=True)
        if name == "show":
            action.add_argument("--from", dest="start", type=int, required=True)
            action.add_argument("--to", dest="end", type=int, required=True)
    args = parser.parse_args()
    round_dir = Path(args.round).resolve()
    if args.command == "prep":
        out = prep(round_dir)
    elif args.command == "show":
        prepared = read(round_dir / "qa" / "review_input.json")
        if not isinstance(prepared, dict) or prepared.get("input_digest") != input_digest(inputs(leads_at(round_dir))):
            raise ValueError("Review input missing or stale; run prep")
        if args.start < 0 or args.end > prepared["n"] or args.end <= args.start or args.end - args.start > 20:
            raise ValueError("Show at most 20 leads in one valid slice")
        out = {"rubric": RUBRIC, "n": prepared["n"], "input_digest": prepared["input_digest"],
               "items": prepared["items"][args.start:args.end]}
    elif args.command == "apply":
        out = apply(round_dir, args.reviewer)
    else:
        rows, counts = accepted_at(round_dir)
        out = {"round": str(round_dir), "accepted": len(rows), **counts}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
