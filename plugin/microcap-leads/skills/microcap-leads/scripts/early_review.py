"""Optional overlap of collection and judging without changing the final shortlist.

prepare: snapshot complete candidate lines during collection, run the ordinary free
screen, and make at most 75 ranked plus 75 other-source full-text judge posts.
reconcile: after the normal final prefilter and tier-1 cut, reuse exact preview
verdicts and send every remaining final post to the normal judge chunks.
"""
import argparse
import json
import math
import re
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
sys.path.insert(0, str(SKILLS / "leads-judge" / "scripts"))
import chunks as judge_chunks  # noqa: E402
import person_packets  # noqa: E402
import ranker  # noqa: E402
import registry  # noqa: E402
import search  # noqa: E402
import state  # noqa: E402


def jsonl(path):
    """Read only complete, valid JSON lines from a possibly active collector."""
    if not Path(path).exists():
        return []
    rows = []
    with open(path, "rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                break
            try:
                rows.append(json.loads(line.decode("utf-8")))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
    return rows


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def key(row):
    return str(row.get("id")), str(row.get("ticker_hint") or "").upper()


def fingerprint(row):
    return (str(row.get("venue") or ""), str(row.get("author") or ""), str(row.get("text") or ""))


def choose(rows, limit):
    if not rows or limit <= 0:
        return []
    probabilities = ranker.score([row.get("text") or "" for row in rows])
    scores = []
    for row, value in zip(rows, probabilities):
        p = min(0.9999, max(0.0001, float(value)))
        scores.append(math.log(p / (1 - p)) + ranker.PRIORITY_WEIGHT * person_packets.priority(row))
    order = sorted(range(len(rows)), key=lambda i: -scores[i])
    return [rows[i] for i in order[:limit]]


def prepare(args):
    run = Path(args.run).resolve()
    loop = args.loop or state.loops(str(run))[-1]
    folder = run / f"loop_{loop}"
    preview = folder / "early_review"
    if preview.exists():
        raise SystemExit(f"early review already prepared: {preview}")
    if not (folder / "plan.json").exists():
        raise SystemExit("no loop plan; run state.py pick first")
    try:
        ranker.load()
    except Exception as exc:
        raise SystemExit(f"free ranker unavailable; preview skipped: {type(exc).__name__}: {exc}") from exc
    cfg = state.jload(str(run / "run.json"))
    search.prepare(str(preview))
    seen, records = set(), []
    for file in sorted(folder.glob("cand_*.jsonl")):
        for row in jsonl(file):
            k = key(row)
            if k not in seen:
                seen.add(k)
                records.append(row)
    history = {s.strip() for s in search.lines(str(run / "history_persons.txt"))}
    if history and not cfg.get("include_history_repeats"):
        records = [row for row in records if registry.person_key(row.get("venue"), row.get("author"), row.get("id")) not in history]
    prior_ids = set(search.lines(cfg.get("exclude_ids")))
    prior_authors = {s.lower() for s in search.lines(cfg.get("exclude_authors"))}
    for old in state.loops(str(run)):
        if old < loop:
            prior_ids.update(row["id"] for row in jsonl(run / f"loop_{old}/candidates.jsonl"))
    prior_authors.update(state.accepted_authors_before(str(run), loop))
    write_jsonl(preview / "candidates.jsonl", records)
    (preview / "exclude_ids.txt").write_text("\n".join(sorted(prior_ids)) + "\n", encoding="utf-8")
    (preview / "exclude_authors.txt").write_text("\n".join(sorted(prior_authors)) + "\n", encoding="utf-8")
    out = search.screen_and_chunk(str(preview), {}, str(preview / "exclude_authors.txt"),
                                  str(preview / "exclude_ids.txt"), cfg.get("days", 90),
                                  10000, True, 12, rank=None, t0_trim=1)
    screened = jsonl(preview / "shortlist.jsonl")
    ranked = [row for row in screened if not ranker.exempt(row)]
    other = [row for row in screened if ranker.exempt(row)]
    try:
        selected = choose(ranked, args.ranked_slots) + choose(other, args.other_slots)
    except Exception as exc:
        raise SystemExit(f"free ranker unavailable; preview skipped: {type(exc).__name__}: {exc}") from exc
    write_jsonl(preview / "shortlist.jsonl", selected)
    for file in (preview / "chunks").glob("*"):
        if file.is_file():
            file.unlink()
    if selected:
        judge_chunks.split(SimpleNamespace(inp=str(preview / "shortlist.jsonl"), outdir=str(preview / "chunks"),
                                          size=args.chunk_size, trim=0))
    summary = {"snapshot_candidates": len(records), "screened": len(screened), "selected": len(selected),
               "ranked": sum(not ranker.exempt(row) for row in selected), "other": sum(ranker.exempt(row) for row in selected),
               "ordinary_screen": {k: out[k] for k in ("with_company_evidence", "prefiltered", "cheap_filter_dropped")},
               "note": "Preview verdicts are reused only for exact posts in the later final shortlist; normal gates and QA remain required."}
    (preview / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({**summary, "chunk_dir": str(preview / "chunks")}))


def preview_decisions(preview):
    decisions = {}
    for file in sorted((preview / "chunks").glob("chunk_*.json")):
        match = re.fullmatch(r"chunk_(\d+)\.json", file.name)
        if not match:
            continue
        number = match.group(1)
        full = jsonl(preview / "chunks" / f"chunk_{number}_full.jsonl")
        verdict_path = preview / "chunks" / f"verdict_{number}.json"
        if not verdict_path.exists():
            raise SystemExit(f"missing preview verdict: {verdict_path}")
        verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
        if verdict.get("n") != len(full):
            raise SystemExit(f"preview chunk {number}: verdict count mismatch")
        kept = {}
        for item in verdict.get("keeps", []):
            i = int(item["i"])
            if i < 0 or i >= len(full) or i in kept:
                raise SystemExit(f"preview chunk {number}: invalid keep index")
            kept[i] = item
        for i, row in enumerate(full):
            k = key(row)
            if k in decisions:
                raise SystemExit(f"duplicate preview post {k}")
            decisions[k] = (fingerprint(row), kept.get(i))
    return decisions


def reconcile(args):
    run = Path(args.run).resolve()
    loop = args.loop or state.loops(str(run))[-1]
    folder = run / f"loop_{loop}"
    preview = folder / "early_review"
    chunks = folder / "chunks"
    if not (preview / "summary.json").exists():
        raise SystemExit("early review was not prepared")
    if (preview / "reconcile.json").exists():
        raise SystemExit("already reconciled; do not re-cut judged chunks")
    if any(chunks.glob("verdict_*.json")):
        raise SystemExit("final judge verdicts already exist; reconcile before judging final chunks")
    original_files = sorted(file for file in chunks.glob("chunk_*.json") if re.fullmatch(r"chunk_\d+\.json", file.name))
    if not original_files:
        raise SystemExit("no final tier-1 chunks; run normal prefilter and staged.py tier1 first")
    decisions = preview_decisions(preview)
    prepared = json.loads((preview / "summary.json").read_text(encoding="utf-8"))
    if len(decisions) != prepared.get("selected"):
        raise SystemExit("preview verdict coverage does not match the prepared shortlist")
    final, fresh, reused, reused_keeps = [], [], [], []
    for file in original_files:
        number = re.fullmatch(r"chunk_(\d+)\.json", file.name).group(1)
        for row in jsonl(chunks / f"chunk_{number}_full.jsonl"):
            final.append(row)
            found = decisions.get(key(row))
            if not found or found[0] != fingerprint(row):
                fresh.append(row)
            else:
                reused.append(row)
                if found[1] is not None:
                    reused_keeps.append((len(reused) - 1, found[1]))
    if len({key(row) for row in final}) != len(final):
        raise SystemExit("final judge chunks contain duplicate post keys")
    snapshot = preview / "final_chunks_before_reconcile"
    shutil.copytree(chunks, snapshot)
    for file in original_files:
        file.unlink()
        full_file = chunks / f"{file.stem}_full.jsonl"
        full_file.unlink()
    remaining = preview / "final_remaining.jsonl"
    write_jsonl(remaining, fresh)
    if fresh:
        judge_chunks.split(SimpleNamespace(inp=str(remaining), outdir=str(chunks),
                                          size=search.even_size(len(fresh), args.chunk_size), trim=0))
    if reused:
        number = len(list(chunks.glob("chunk_*.json")))
        (chunks / f"chunk_{number}.json").write_text(json.dumps([
            {"i": i, "ticker": row["ticker_hint"], "company": row.get("name_hint"), "text": row["text"]}
            for i, row in enumerate(reused)], ensure_ascii=False), encoding="utf-8")
        write_jsonl(chunks / f"chunk_{number}_full.jsonl", reused)
        (chunks / f"verdict_{number}.json").write_text(json.dumps({"n": len(reused), "keeps": [
            {**item, "i": i} for i, item in reused_keeps], "by": "early_review_exact_reuse"}, ensure_ascii=False), encoding="utf-8")
    remaining_sizes = [len(jsonl(chunks / f"{file.stem}_full.jsonl")) for file in sorted(chunks.glob("chunk_*.json"))
                       if re.fullmatch(r"chunk_\d+\.json", file.name)
                       and not (chunks / f"verdict_{file.stem.removeprefix('chunk_')}.json").exists()]
    summary = {"final_posts": len(final), "reused": len(reused), "reused_keeps": len(reused_keeps),
               "remaining_to_judge": len(fresh), "preview_extra": len(decisions) - len(reused),
               "remaining_chunk_sizes": remaining_sizes,
               "final_post_ids_preserved": len(final) == len(reused) + len(fresh),
               "normal_gates_and_qa_required": True}
    (preview / "reconcile.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({**summary, "chunk_dir": str(chunks)}))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--run", required=True)
    p.add_argument("--loop", type=int)
    p.add_argument("--ranked-slots", type=int, default=75)
    p.add_argument("--other-slots", type=int, default=75)
    p.add_argument("--chunk-size", type=int, default=150)
    r = sub.add_parser("reconcile")
    r.add_argument("--run", required=True)
    r.add_argument("--loop", type=int)
    r.add_argument("--chunk-size", type=int, default=150)
    args = parser.parse_args()
    (prepare if args.command == "prepare" else reconcile)(args)


if __name__ == "__main__":
    main()
