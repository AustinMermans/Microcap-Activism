"""Write a source/stage/contact funnel without treating missing telemetry as zero.

Usage: python run_metrics.py --run RUN --out run_metrics.json [--human-labels contact_labels.csv]
Human labels: id,human_quality_decision,contact_decision (Good/Bad/Unclear;
Yes/No/Unclear). A contact Yes counts only after a Good quality decision.
Works on standard plugin runs and the 2026-11-10 segmented run audit.
"""
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path


def read_json(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def records(path):
    if not path.is_file():
        return
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def rate(numerator, denominator):
    return round(numerator / denominator, 6) if isinstance(numerator, (int, float)) and denominator else None


def loop_dirs(run):
    paths = list(run.glob("loop_*")) + list(run.glob("segment_*/loop_*"))
    return [path for path in paths if path.is_dir() and (path / "candidates.jsonl").is_file()]


def person_key(row):
    author = str(row.get("author") or "").strip().lower()
    return (str(row.get("venue") or row.get("site") or "unknown").lower(), author if author and author not in ("[deleted]", "deleted", "unknown") else str(row.get("id") or ""))


def people_counts(run):
    collected, judged, judged_post_ids = set(), set(), set()
    for loop in loop_dirs(run):
        for row in records(loop / "candidates.jsonl"):
            collected.add(person_key(row))
        for verdict_path in (loop / "chunks").glob("verdict_*.json"):
            chunk = verdict_path.stem.split("_")[-1]
            for row in records(loop / "chunks" / f"chunk_{chunk}_full.jsonl"):
                judged.add(person_key(row))
                if row.get("id"):
                    judged_post_ids.add(row["id"])
    return {"unique_collected_site_authors": len(collected), "unique_judged_site_authors": len(judged),
            "unique_judge_read_post_ids": len(judged_post_ids)}


def qa_stage(run):
    cfg = read_json(run / "run.json", {}) or {}
    if not cfg.get("qualification_qa_required"):
        return {"required": False, "complete": False, "reviewed_occurrences": None,
                "accepted_occurrences": None, "rejected_occurrences": None, "unique_accepted_people": None}
    reviewed = accepted = rejected = 0
    people = set()
    complete = True
    for loop in loop_dirs(run):
        gates = read_json(loop / "leads.json", []) or []
        if not gates:
            continue
        decision = read_json(loop / "qa" / "decisions.json", {}) or {}
        counts = decision.get("counts") or {}
        qualified = read_json(loop / "qualified_leads.json")
        qa_accepted, qa_rejected = counts.get("accepted"), counts.get("rejected")
        if (not isinstance(qualified, list) or type(qa_accepted) is not int or type(qa_rejected) is not int
                or qa_accepted != len(qualified) or qa_accepted + qa_rejected != len(gates)):
            complete = False
            continue
        reviewed += len(gates)
        accepted += len(qualified)
        rejected += qa_rejected
        people.update(person_key(lead) for lead in qualified)
    return {"required": True, "complete": complete, "reviewed_occurrences": reviewed,
            "accepted_occurrences": accepted, "rejected_occurrences": rejected,
            "unique_accepted_people": len(people) if complete else None}


def loop_yield(run):
    rows = []
    seen_people = set()
    qa_required = bool((read_json(run / "run.json", {}) or {}).get("qualification_qa_required"))
    for loop in sorted(loop_dirs(run), key=lambda p: (p.parent.name, int(p.name[5:]) if p.name[5:].isdigit() else 10**9)):
        req = sum(int((read_json(path, {}) or {}).get("requests") or 0) for path in (loop / "collect_stats").glob("*.json"))
        new = 0
        for lead in read_json(loop / ("qualified_leads.json" if qa_required else "leads.json"), []) or []:
            key = person_key(lead)
            if key not in seen_people:
                new += 1
                seen_people.add(key)
        rows.append({"loop": str(loop.relative_to(run)), "collector_reported_requests": req,
                     "new_gate_passed_people": new if not qa_required else None,
                     "new_qa_accepted_people": new if qa_required else None,
                     "new_people_for_pivot": new, "pivot_basis": "independent qualification QA" if qa_required else "live gates",
                     "new_people_per_100_reported_requests": round(100 * new / req, 3) if req else None})
    return rows


def pivot_checkpoints(rows, min_requests=500, max_new_people=1):
    """Diagnostic only: sustained low yield calls for a source pivot, not automatic deletion or a quality veto."""
    out = []
    for first, second in zip(rows, rows[1:]):
        requests = first["collector_reported_requests"] + second["collector_reported_requests"]
        people = first["new_people_for_pivot"] + second["new_people_for_pivot"]
        if requests >= min_requests and people <= max_new_people:
            out.append({"after_loop": second["loop"], "two_loop_requests_reported": requests,
                        "two_loop_new_people": people, "basis": second["pivot_basis"],
                        "action": "pause this source mix; try a bounded new permitted source or saved-author evidence before more of the same"})
    return out


def standard_funnel(run):
    counts = Counter()
    packet_rows = []
    ids = {"candidate": set(), "shortlist": set(), "judge": set(), "gate": set()}
    loops = sorted(loop_dirs(run), key=lambda p: (p.parent.name, int(p.name[5:]) if p.name[5:].isdigit() else 10**9))
    for loop in loops:
        packet = read_json(loop / "stages" / "person_packets.json")
        if isinstance(packet, dict):
            packet_rows.append(packet)
        for stage, name in (("candidate", "candidates.jsonl"), ("shortlist", "shortlist.jsonl")):
            for row in records(loop / name):
                counts[stage + "_occurrences"] += 1
                if row.get("id"):
                    ids[stage].add(row["id"])
        for verdict_path in sorted((loop / "chunks").glob("verdict_*.json")):
            chunk = verdict_path.stem.split("_")[-1]
            full = list(records(loop / "chunks" / f"chunk_{chunk}_full.jsonl"))
            verdict = read_json(verdict_path, {}) or {}
            if verdict.get("n") != len(full):
                raise ValueError(f"Judge verdict count mismatch: {verdict_path}")
            counts["judge_read_occurrences"] += len(full)
            counts["judge_kept_occurrences"] += len(verdict.get("keeps") or [])
            ids["judge"].update(row["id"] for row in full if row.get("id"))
        for gate in records(loop / "gate_results.jsonl"):
            if not gate.get("failures"):
                counts["gate_pass_occurrences"] += 1
                if gate.get("id"):
                    ids["gate"].add(gate["id"])
    return {
        "collection_occurrences": counts["candidate_occurrences"],
        "unique_collected_post_ids": len(ids["candidate"]),
        "shortlist_occurrences": counts["shortlist_occurrences"],
        "unique_shortlisted_post_ids": len(ids["shortlist"]),
        "judge_read_occurrences": counts["judge_read_occurrences"],
        "unique_judge_read_post_ids": len(ids["judge"]),
        "judge_kept_occurrences": counts["judge_kept_occurrences"],
        "gate_pass_occurrences": counts["gate_pass_occurrences"],
        "unique_live_gate_passed_post_ids": len(ids["gate"]),
        "person_packets": {"coverage": f"{len(packet_rows)} of {len(loops)} loops",
                           "packet_occurrences": sum(x.get("packets", 0) for x in packet_rows) if len(packet_rows) == len(loops) else None,
                           "multi_post_packet_occurrences": sum(x.get("multi_post_packets", 0) for x in packet_rows) if len(packet_rows) == len(loops) else None,
                           "posts_after_top_two_occurrences": sum(x.get("posts_after_top_two", 0) for x in packet_rows) if len(packet_rows) == len(loops) else None},
        "loop_count": len(loops),
    }


def early_review_counts(run):
    prepared = []
    reconciled = []
    for loop in loop_dirs(run):
        summary = read_json(loop / "early_review" / "summary.json")
        if isinstance(summary, dict):
            prepared.append((loop, summary))
            merged = read_json(loop / "early_review" / "reconcile.json")
            if isinstance(merged, dict):
                reconciled.append(merged)
    if not prepared:
        return {"status": "not_used", "preview_reads": 0, "reused_final_reads": 0, "extra_reads": 0,
                "coverage": "0 loops"}
    complete = len(prepared) == len(reconciled)
    return {"status": "complete" if complete else "incomplete",
            "preview_reads": sum(x.get("selected", 0) for _, x in prepared),
            "reused_final_reads": sum(x.get("reused", 0) for x in reconciled) if complete else None,
            "extra_reads": sum(x.get("preview_extra", 0) for x in reconciled) if complete else None,
            "coverage": f"{len(reconciled)} of {len(prepared)} prepared loops reconciled"}


def repeated_judge_reads(run, accepted_ids):
    """Count completed judge reads of a post ID already judged in this run.

    This is a cost diagnostic, not a safe exclusion list: a later read may use
    new same-author evidence or a revised qualification rule.
    """
    seen = {}
    by_segment = Counter()
    repeat_ids = set()
    repeated = prior_segment = 0
    loops = sorted(loop_dirs(run), key=lambda p: (p.parent.name, int(p.name[5:]) if p.name[5:].isdigit() else 10**9))
    for loop in loops:
        segment = loop.parent.name if loop.parent != run else "segment_1"
        for verdict_path in sorted((loop / "chunks").glob("verdict_*.json")):
            chunk = verdict_path.stem.split("_")[-1]
            full = list(records(loop / "chunks" / f"chunk_{chunk}_full.jsonl"))
            verdict = read_json(verdict_path, {}) or {}
            if verdict.get("n") != len(full):
                raise ValueError(f"Judge verdict count mismatch: {verdict_path}")
            for row in full:
                post_id = row.get("id")
                if not post_id:
                    continue
                if post_id in seen:
                    repeated += 1
                    repeat_ids.add(post_id)
                    by_segment[segment] += 1
                    if seen[post_id] != segment:
                        prior_segment += 1
                else:
                    seen[post_id] = segment
    return {"repeat_judge_read_occurrences": repeated,
            "repeat_judge_reads_from_prior_segments": prior_segment,
            "repeat_judge_reads_by_segment": dict(by_segment),
            "accepted_post_ids_with_repeat_reads": len(repeat_ids & accepted_ids),
            "note": "Repeated IDs are an upper bound on avoidable reads; later context or rule changes may make a re-read useful."}


def source_counts(run, official):
    ledger = read_json(run / "scrape_ledger.json", {}) or {}
    rows = [row for row in ledger.get("rows", []) if row.get("row_type") == "Source Pass"]
    if rows:
        by_venue = Counter()
        known_items = 0
        item_coverage = 0
        for row in rows:
            by_venue[row.get("venue") or "unknown"] += int(row.get("requests") or 0)
            if row.get("posts_read") is not None:
                known_items += int(row["posts_read"])
                item_coverage += 1
        return {"tracked_requests": sum(by_venue.values()), "requests_by_venue": dict(by_venue),
                "raw_items_fetched": known_items if item_coverage == len(rows) else None,
                "raw_items_partial_sum": known_items, "raw_items_rows_reported": item_coverage,
                "source_pass_rows": len(rows), "coverage": "additive source passes; routine live-gate and cap/SEC requests may be outside the ledger"}
    by_venue = Counter()
    rows = 0
    raw_sum = raw_pages = covered = 0
    missing = []
    direct = {"stocktwits", "reddit_archive", "company_subs", "ihub", "stockhouse", "tradingview", "bluesky"}
    derived = Counter()

    def add_raw(name, stats):
        nonlocal rows, raw_sum, raw_pages, covered
        rows += 1
        if (stats.get("raw_items_seen") is None or stats.get("raw_item_count_incomplete")
                or stats.get("bad_json") or stats.get("error") or stats.get("running")):
            missing.append(name)
            return
        covered += 1
        raw_sum += int(stats["raw_items_seen"])
        raw_pages += int(stats.get("raw_item_pages") or 0)

    for loop in run.glob("loop_*"):
        for path in (loop / "collect_stats").glob("*.json"):
            stats = read_json(path, {}) or {}
            by_venue[path.stem] += int(stats.get("requests") or 0)
            if path.stem in direct:
                add_raw(f"{loop.name}/{path.stem}", stats)
            elif path.stem != "SEC EDGAR":
                derived[path.stem] += int(stats.get("requests") or 0)
    for name in ("sweep", "snowball"):
        path = run / name / "state.json"
        if path.is_file():
            add_raw(name, read_json(path, {}) or {})
    venue_state = read_json(run / "venues" / "state.json", {}) or {}
    if venue_state.get("running"):
        missing.append("venues/running")
    for venue, stats in (venue_state.get("venue_stats") or {}).items():
        if int(stats.get("requests") or 0) or int(stats.get("raw_item_pages") or 0):
            add_raw(f"venues/{venue}", stats)
    for name, requests in derived.items():
        if not requests:
            continue
        owner = (run / "sweep" / "state.json").is_file() if name == "reddit_pennystocks_sweep" else (
            (run / "snowball" / "state.json").is_file() if name in ("company_subs_snowball", "company_subs_history", "reddit_ticker_search") else
            ("bluesky" if name == "bluesky_filtered" else name) in (venue_state.get("venue_stats") or {}))
        if not owner:
            missing.append(f"unaccounted/{name}")
    return {"tracked_requests": sum(by_venue.values()) if rows else None, "requests_by_venue": dict(by_venue),
            "raw_items_fetched": raw_sum if rows and not missing else None,
            "raw_items_partial_sum": raw_sum if covered else None,
            "raw_item_pages": raw_pages if covered else None,
            "raw_items_rows_reported": covered, "source_pass_rows": rows,
            "raw_items_missing_buckets": missing,
            "raw_item_semantics": "source post/comment response item occurrences before eligibility filters; repeated response items count again; discovery, SEC, and live verification excluded",
            "coverage": "direct loop collectors plus cumulative sweep, Reddit snowball, and new-venue source states; request total may exclude background, gate, cap, and SEC calls"}


def venue_family(name):
    key = str(name or "").lower().replace(" ", "_")
    if "stocktwits" in key and "reddit" in key:
        return "Mixed Reddit/StockTwits"
    if "stocktwits" in key:
        return "StockTwits"
    if key.startswith("reddit") or key.startswith("company_subs"):
        return "Reddit"
    if "substack" in key:
        return "Substack"
    if "bluesky" in key:
        return "Bluesky"
    if "changeorg" in key or "change.org" in key:
        return "Change.org"
    if "tradingview" in key:
        return "TradingView"
    if "stockhouse" in key:
        return "Stockhouse"
    if "ihub" in key:
        return "iHub"
    if "wallstreet" in key:
        return "Wallstreet Online"
    if "sec_edgar" in key:
        return "SEC research overhead"
    return "Other/unknown"


def venue_yield(source, accepted):
    requests = Counter()
    for name, n in source.get("requests_by_venue", {}).items():
        requests[venue_family(name)] += n
    people = Counter(venue_family(x.get("site") or x.get("venue")) for x in accepted)
    return {venue: {"tracked_source_requests": requests[venue], "qualified_new_people": people[venue],
                    "qualified_people_per_100_requests": round(100 * people[venue] / requests[venue], 3) if requests[venue] else None}
            for venue in sorted(set(requests) | set(people))}


def human_counts(path, lead_ids, run_id=None):
    if not path:
        return {"quality_reviewed": None, "quality_accepted": None, "quality_decisions": None,
                "quality_acceptance_rate_of_clear_decisions": None,
                "reviewed": None, "approved_contacts": None, "decisions": None,
                "approval_rate_of_clear_decisions": None, "approval_rate_of_all_qualified": None,
                "contact_decisions_outside_good": None, "final_contact_count_ready": False,
                "coverage": "no human labels supplied"}
    labels = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames or []
        has_quality = "human_quality_decision" in headers or "Human Quality Decision" in headers
        has_run_id = "Run ID" in headers or "run_id" in headers
        for row in reader:
            key = (row.get("id") or row.get("Lead ID") or "").strip()
            row_run = (row.get("run_id") or row.get("Run ID") or "").strip()
            if has_run_id and run_id and row_run != run_id:
                continue
            if has_run_id and not run_id and key not in lead_ids:
                continue  # An exported review tab can contain several runs.
            contact = (row.get("contact_decision") or row.get("Contact Decision") or "").strip().lower()
            quality = (row.get("human_quality_decision") or row.get("Human Quality Decision") or "").strip().lower()
            holder = (row.get("human_shareholder_assessment") or row.get("Human Shareholder Assessment") or "").strip().lower()
            if (not key or key in labels or key not in lead_ids or contact not in ("", "yes", "no", "unclear")
                    or quality not in ("", "good", "bad", "unclear") or holder not in ("", "explicit", "implicit", "unlikely")):
                raise ValueError(f"Invalid, duplicate, or unknown human label: {key}")
            if holder == "unlikely" and quality == "good":
                raise ValueError(f"Unlikely shareholder cannot be a Good quality lead: {key}")
            labels[key] = (quality, contact)
    qualities = Counter(q for q, _ in labels.values() if q) if has_quality else Counter()
    quality_reviewed = sum(qualities.values()) if has_quality else None
    quality_clear = qualities["good"] + qualities["bad"]
    contact_outside_good = sum(bool(c) and q != "good" for q, c in labels.values()) if has_quality else None
    decisions = Counter(c for q, c in labels.values() if c and (q == "good" or not has_quality))
    reviewed = sum(decisions.values())
    clear = decisions["yes"] + decisions["no"]
    complete = bool(has_quality and quality_clear == len(lead_ids) and clear == qualities["good"]
                    and not contact_outside_good)
    return {"quality_reviewed": quality_reviewed, "quality_accepted": qualities["good"] if quality_reviewed else None,
            "quality_decisions": {k: qualities[k] for k in ("good", "bad", "unclear")} if has_quality else None,
            "quality_acceptance_rate_of_clear_decisions": rate(qualities["good"], quality_clear) if has_quality else None,
            "reviewed": reviewed, "approved_contacts": decisions["yes"] if reviewed or (has_quality and quality_clear == len(lead_ids)) else None,
            "decisions": {k: decisions[k] for k in ("yes", "no", "unclear")},
            "approval_rate_of_clear_decisions": rate(decisions["yes"], clear),
            "approval_rate_of_all_qualified": rate(decisions["yes"], len(lead_ids)) if complete else None,
            "contact_decisions_outside_good": contact_outside_good,
            "final_contact_count_ready": complete,
            "coverage": f"{quality_reviewed if has_quality else 'unavailable'} of {len(lead_ids)} have human quality decisions; "
                        f"Good leads with contact decisions: {reviewed} ({clear} yes/no); "
                        f"contact decisions outside Good: {contact_outside_good if has_quality else 'unavailable'}"}


def noted_agent_usage(run):
    path = run / "agents.jsonl"
    if not path.is_file():
        return {"notes": 0, "subagent_tokens_noted": None, "subagent_seconds_noted_sum": None,
                "token_notes_with_values": 0, "second_notes_with_values": 0,
                "model_effort_notes_with_values": 0, "by_model_effort": {}}
    notes = list(records(path))
    token_values = [x["tokens"] for x in notes if isinstance(x.get("tokens"), (int, float))]
    second_values = [x["seconds"] for x in notes if isinstance(x.get("seconds"), (int, float))]
    by_model = {}
    for row in notes:
        key = f"{row.get('model') or 'unknown'} / {row.get('effort') or 'unknown'}"
        bucket = by_model.setdefault(key, {"agent_notes": 0, "tokens_noted": 0, "seconds_noted_sum": 0,
                                           "token_notes_with_values": 0, "second_notes_with_values": 0})
        bucket["agent_notes"] += 1
        if isinstance(row.get("tokens"), (int, float)):
            bucket["tokens_noted"] += row["tokens"]
            bucket["token_notes_with_values"] += 1
        if isinstance(row.get("seconds"), (int, float)):
            bucket["seconds_noted_sum"] += row["seconds"]
            bucket["second_notes_with_values"] += 1
    return {"notes": len(notes), "subagent_tokens_noted": sum(token_values) if token_values else None,
            "subagent_seconds_noted_sum": sum(second_values) if second_values else None,
            "token_notes_with_values": len(token_values), "second_notes_with_values": len(second_values),
            "model_effort_notes_with_values": sum(bool(x.get("model") and x.get("effort")) for x in notes),
            "by_model_effort": by_model}


def build(run, human_labels=None, leads_path=None, priority_path=None, report_path=None, human_run_id=None):
    official = read_json(run / "funnel_metrics.json", {}) or {}
    funnel = (official.get("totals") or standard_funnel(run)).copy()
    funnel.update(people_counts(run))
    source = source_counts(run, bool(official))
    accepted = read_json(Path(leads_path)) if leads_path else read_json(run / "accepted_union" / "accepted_leads.json")
    if accepted is None:
        accepted = read_json(run / "leads.json")
    if accepted is None:
        accepted = read_json(run / "delivered.json", []) or []
    lead_ids = {x.get("id") for x in accepted if x.get("id")}
    if len(lead_ids) != len(accepted):
        raise ValueError("Qualified leads contain duplicate or missing IDs")
    repeat_review = repeated_judge_reads(run, lead_ids)
    priority = read_json(Path(priority_path), {}) if priority_path else read_json(run / "contact_priority_report.json", {})
    priority = priority or {}
    model_high = priority.get("high_contact_count")
    context = read_json(run / "context_candidates.json", {}) or {}
    summary = read_json(run / "sheet_run_summary.json", {}) or (read_json(Path(report_path), {}) if report_path else None) or read_json(run / "run_report.json", {}) or {}
    review_run_id = human_run_id or summary.get("run_id") or (read_json(run / "run.json", {}) or {}).get("run_id")
    human = human_counts(human_labels, lead_ids, review_run_id)
    qa = qa_stage(run)
    gap = read_json(run / "ORCHESTRATION_GAP.json", {}) or {}
    agent_usage = noted_agent_usage(run)
    run_cfg = read_json(run / "run.json", {}) or {}
    wall = summary.get("wall_seconds", summary.get("seconds"))
    idle = gap.get("idle_gap_after_source_end_seconds_approx")
    total_tokens = summary.get("new_tokens")
    if not isinstance(total_tokens, (int, float)):
        total_tokens = summary.get("tokens")
    if not isinstance(total_tokens, (int, float)):
        total_tokens = None
    segments = []
    if official:
        requests = Counter()
        for row in (read_json(run / "scrape_ledger.json", {}) or {}).get("rows", []):
            if row.get("row_type") == "Source Pass":
                requests[row.get("segment") or "unknown"] += int(row.get("requests") or 0)
        def segment_of(lead):
            name = lead.get("official_segment") or "unknown"
            return name.split("_loop_", 1)[0] if name.startswith("segment_") else name
        people = Counter(segment_of(x) for x in accepted)
        for segment in sorted(requests):
            n = people.get(segment, 0)
            segments.append({"segment": segment, "source_requests": requests[segment], "accepted_new_people": n,
                             "people_per_100_requests": round(100 * n / requests[segment], 3) if requests[segment] else None})
        unassigned = {k: v for k, v in people.items() if k not in requests and v}
    else:
        unassigned = {}
    loop_rows = loop_yield(run)
    early = early_review_counts(run)
    result = {
        "run_id": summary.get("run_id") or (read_json(run / "run.json", {}) or {}).get("run_id"),
        "model": summary.get("model") or run_cfg.get("model"),
        "effort": summary.get("effort") or run_cfg.get("effort"),
        "count_semantics": {"collection": "candidate post occurrences entering prefilter, not all raw fetched items",
                            "distinct": "unique source post IDs across collected candidates",
                            "judge": "completed final judge verdict reads; early preview extras appear separately in review_overlap",
                            "qualified": "people in the measured lead list; standard I9 delivery requires independent qualification QA, while older runs need separate evidence",
                            "contact": "model high priority and human approved are separate; null means not measured"},
        "funnel": {**funnel, "qualified_new_people": len(accepted),
                   "independent_qualification_qa": (funnel.get("independently_accepted_unique_people") if official else qa["unique_accepted_people"]),
                   "qualification_qa": qa,
                   "model_high_priority_contacts": model_high,
                   "saved_author_context_candidates": context.get("targets_with_saved_holding_candidate"),
                   "human_quality_reviewed": human["quality_reviewed"],
                   "human_quality_accepted": human["quality_accepted"],
                   "human_quality_decisions": human["quality_decisions"],
                   "human_contact_reviewed": human["reviewed"], "human_approved_contacts": human["approved_contacts"],
                   "human_contact_decisions": human["decisions"],
                   "contact_decisions_outside_good": human["contact_decisions_outside_good"]},
        "source": source,
        "time": {"wall_seconds": wall, "known_idle_gap_seconds_approx": idle,
                 "wall_less_known_idle_seconds": wall - idle if isinstance(wall, (int, float)) and isinstance(idle, (int, float)) else None,
                 "active_agent_seconds": summary.get("agent_seconds"),
                 "subagent_seconds_noted_sum": agent_usage["subagent_seconds_noted_sum"],
                 "subagent_seconds_coverage": f"{agent_usage['second_notes_with_values']} of {agent_usage['notes']} agent notes; sum may overlap in wall time",
                 "note": "Wall less known idle is not active work; source processes may include waits and interruptions."},
        "tokens": {"total": total_tokens,
                   "subagent_tokens_noted": agent_usage["subagent_tokens_noted"],
                   "subagent_token_coverage": f"{agent_usage['token_notes_with_values']} of {agent_usage['notes']} agent notes; excludes unnoted/orchestrator usage",
                   "by_model_effort": agent_usage["by_model_effort"],
                   "model_effort_coverage": f"{agent_usage['model_effort_notes_with_values']} of {agent_usage['notes']} agent notes",
                   "coverage": summary.get("token_coverage") or summary.get("tokens_note") or "unavailable"},
        "rates": {"judged_share_of_distinct_collected": rate(funnel.get("unique_judge_read_post_ids"), funnel.get("unique_collected_post_ids")),
                  "repeat_judge_read_share": rate(repeat_review["repeat_judge_read_occurrences"], funnel.get("judge_read_occurrences")),
                  "judged_people_share_of_collected_people": rate(funnel.get("unique_judged_site_authors"), funnel.get("unique_collected_site_authors")),
                  "qualified_share_of_judged_people": rate(len(accepted), funnel.get("unique_judged_site_authors")),
                  "human_quality_acceptance_rate_of_clear_decisions": human["quality_acceptance_rate_of_clear_decisions"],
                  "human_contact_approval_rate_of_clear_decisions": human["approval_rate_of_clear_decisions"],
                  "human_contact_approval_rate_of_all_qualified": human["approval_rate_of_all_qualified"],
                  "qualified_people_per_1000_distinct_collected": round(1000 * len(accepted) / funnel["unique_collected_post_ids"], 3) if funnel.get("unique_collected_post_ids") else None,
                  "qualified_people_per_100_source_requests": round(100 * len(accepted) / source["tracked_requests"], 3) if source.get("tracked_requests") else None},
        "segments": segments, "unassigned_segment_people": unassigned,
        "venue_yield": venue_yield(source, accepted),
        "venue_yield_note": "Published-post venue is matched to collector request families; mixed and research calls are separate. Rates are directional because supporting requests may be outside the ledger.",
        "loop_yield": loop_rows,
        "review_overlap": early,
        "repeat_review": repeat_review,
        "pivot_checkpoints": pivot_checkpoints(loop_rows),
        "human_label_run_id": review_run_id if human_labels else None,
        "human_label_coverage": human["coverage"],
    }
    result["scorecard"] = {
        "raw_source_items": source["raw_items_fetched"],
        "raw_source_items_partial_sum": source["raw_items_partial_sum"],
        "raw_source_coverage": f"{source['raw_items_rows_reported']} of {source['source_pass_rows']} source buckets"
                               if source.get("raw_items_rows_reported") is not None else "unavailable",
        "candidate_occurrences": funnel.get("collection_occurrences"),
        "distinct_candidate_post_ids": funnel.get("unique_collected_post_ids"),
        "shortlist_occurrences": funnel.get("shortlist_occurrences"),
        "judge_read_occurrences": funnel.get("judge_read_occurrences"),
        "early_preview_extra_reads": early["extra_reads"],
        "judge_reads_including_preview_extras": (funnel["judge_read_occurrences"] + early["extra_reads"]
                                                 if isinstance(funnel.get("judge_read_occurrences"), int)
                                                 and isinstance(early["extra_reads"], int) else None),
        "distinct_judged_post_ids": funnel.get("unique_judge_read_post_ids"),
        "repeat_judge_reads": repeat_review["repeat_judge_read_occurrences"],
        "qualified_new_people": len(accepted),
        "independent_qa_accepted_people": (funnel.get("independently_accepted_unique_people") if official else qa["unique_accepted_people"]),
        "human_good_people_observed": human["quality_accepted"],
        "human_approved_contacts_observed": human["approved_contacts"],
        "human_approved_contacts_final": human["approved_contacts"] if human["final_contact_count_ready"] else None,
        "human_contact_count_status": "complete" if human["final_contact_count_ready"] else
                                      ("partial" if human["quality_reviewed"] or human["reviewed"] else "unreviewed"),
        "human_label_coverage": human["coverage"],
    }
    return result


def render_scorecard(result):
    score = result["scorecard"]
    def shown(value):
        return f"{value:,}" if isinstance(value, int) else "Unknown"
    rows = [
        ("Raw source post/comment items", score["raw_source_items"], score["raw_source_coverage"]),
        ("Candidate occurrences", score["candidate_occurrences"], "company-matched items entering prefilter"),
        ("Distinct candidate post IDs", score["distinct_candidate_post_ids"], "deduplicated source IDs"),
        ("Shortlist occurrences", score["shortlist_occurrences"], "sent to first-pass review"),
        ("Judge read occurrences", score["judge_read_occurrences"], "completed verdict reads"),
        ("Distinct judged post IDs", score["distinct_judged_post_ids"], "unique reviewed source IDs"),
        ("Repeat judge reads", score["repeat_judge_reads"], "included in judge read occurrences"),
        ("People in measured list", score["qualified_new_people"], "supplied lead list or run delivery; QA shown separately"),
        ("Independent QA accepted people", score["independent_qa_accepted_people"],
         "current-rule review; Unknown when no independent QA ledger exists"),
        ("Human Good people", score["human_good_people_observed"], score["human_label_coverage"]),
        ("Human-approved contacts (final)", score["human_approved_contacts_final"], score["human_contact_count_status"]),
    ]
    if result["review_overlap"]["status"] != "not_used":
        rows[5:5] = [("Early preview extra reads", score["early_preview_extra_reads"],
                      result["review_overlap"]["coverage"]),
                     ("Judge reads including preview extras", score["judge_reads_including_preview_extras"],
                      "final judge reads plus early posts outside the final shortlist")]
    lines = [f"# Run scorecard: {result.get('run_id') or 'unknown run'}", "",
             f"Model: {result.get('model') or 'Unknown'}; effort: {result.get('effort') or 'Unknown'}.", "",
             "| Stage | Count | Basis / coverage |", "| --- | ---: | --- |"]
    for label, value, note in rows:
        lines.append(f"| {label} | {shown(value)} | {str(note).replace('|', '/')} |")
    lines += ["", f"Tracked source requests: {shown(result['source'].get('tracked_requests'))}."]
    if score["raw_source_items"] is None and score["raw_source_items_partial_sum"] is not None:
        lines.append(f"Partial raw-item sum: {shown(score['raw_source_items_partial_sum'])}; do not use it as the run total.")
    if score["human_contact_count_status"] != "complete":
        lines.append(f"Observed human contact Yes decisions: {shown(score['human_approved_contacts_observed'])}; final contact count awaits complete Good/Bad and Yes/No review.")
    lines.append("Raw items count successful source response post/comment occurrences before filtering; discovery, SEC research, and live verification are separate.")
    return "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--human-labels")
    p.add_argument("--human-run-id", help="Run ID used in an exported multi-run Lead Review sheet")
    p.add_argument("--leads", help="delivered leads.json when it lives outside RUN")
    p.add_argument("--priority-report", help="contact_priority_report.json when it lives outside RUN")
    p.add_argument("--report-file", help="run_report.json when it lives outside RUN")
    p.add_argument("--scorecard-out", help="Markdown scorecard path; defaults to the --out path with .md suffix")
    a = p.parse_args()
    result = build(Path(a.run), a.human_labels, a.leads, a.priority_report, a.report_file, a.human_run_id)
    Path(a.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    Path(a.scorecard_out or Path(a.out).with_suffix(".md")).write_text(render_scorecard(result), encoding="utf-8")
    print(json.dumps({"funnel": result["funnel"], "source": {k: result["source"].get(k) for k in ("tracked_requests", "raw_items_fetched", "raw_items_rows_reported", "source_pass_rows")},
                      "time": result["time"], "rates": result["rates"]}))


if __name__ == "__main__":
    main()
