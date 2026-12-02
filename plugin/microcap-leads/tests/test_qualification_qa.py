"""Critical QA gate: stale or incomplete review cannot reach final delivery."""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / "skills" / "microcap-leads" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import state  # noqa: E402
QA = SCRIPTS / "qualification_qa.py"
FINAL = SCRIPTS / "final.py"
METRICS = SCRIPTS / "run_metrics.py"
STATE = SCRIPTS / "state.py"
DELIVER = SCRIPTS / "deliver.py"


def call(script, *args, ok=True):
    result = subprocess.run([sys.executable, str(script), *map(str, args)], text=True, capture_output=True)
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1]) if ok else result


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


with tempfile.TemporaryDirectory() as tmp:
    run = Path(tmp) / "run"
    loop = run / "loop_1"
    good = {"id": "post-1", "ticker": "ZXQA", "company": "QA Company", "venue": "reddit_archive", "author": "holder_one",
            "text": "I own 500 shares. Management broke its public revenue promise and hid the delay for months.",
            "quote": "Management broke its public revenue promise", "post_date": "2026-11-12T00:00:00Z",
            "url": "https://example.com/post-1", "market_cap_usd": 10000000, "market_cap_source": "test", "market_cap_asof": "2026-11-12",
            "owner_evidence": "explicit", "strength": 3}
    bad = {**good, "id": "post-2", "ticker": "ZXQB", "author": "holder_two", "url": "https://example.com/post-2",
           "text": "I own shares and dislike the reverse split.", "quote": "I own shares and dislike the reverse split."}
    write(loop / "leads.json", [good, bad])
    (loop / "candidates.jsonl").write_text("\n".join(json.dumps(x) for x in (good, bad)) + "\n", encoding="utf-8")
    write(run / "run.json", {"qualification_qa_required": True, "target": 2,
                             "started": time.time(), "time_budget_s": 1500, "tpl_stop": 40000,
                             "token_ceiling": 1300000, "run_id": "synthetic-i9",
                             "model": "gpt-6-sol", "effort": "high",
                             "sources": str(Path(tmp) / "sources.json")})
    write(run / "companies.json", {ticker: {"ticker": ticker, "stage": "unseen", "hits": 0, "leads": 0,
                                         "posts": 0, "searches": {}, "pages": {}, "last_loop": 0}
                                   for ticker in ("ZXQA", "ZXQB", "ZXQC")})
    write(run / "sites.json", {site: {"site": site, "kind": "site", "state": "candidate", "searches": 0,
                                      "posts": 0, "keeps": 0, "leads": 0, "requests": 0, "blocked": 0,
                                      "dry_loops": 0, "history": []}
                                for site in state.SITES})
    (run / "history_persons.txt").write_text("", encoding="utf-8")
    call(FINAL, "--round", run, "--target", 2, ok=False)
    call(STATE, "status", "--run", run, ok=False)
    prepared = call(QA, "prep", "--round", loop)
    inp = json.loads(Path(prepared["review_input"]).read_text(encoding="utf-8"))
    verdict = {"rubric": inp["rubric"], "n": inp["n"], "input_digest": inp["input_digest"],
               "items": [
                   {"i": 0, "fingerprint": inp["items"][0]["fingerprint"], "current_holder": "explicit",
                    "independent_grievance": "yes", "quality": "good", "holder_evidence": "I own 500 shares",
                    "grievance_evidence": "Management broke its public revenue promise", "reason": "Broken revenue promise and hidden delay"},
                   {"i": 1, "fingerprint": inp["items"][1]["fingerprint"], "current_holder": "explicit",
                    "independent_grievance": "no", "quality": "bad", "holder_evidence": "I own shares",
                    "grievance_evidence": "", "reason": "Reverse split alone"}]}
    write(loop / "qa" / "verdict.json", {**verdict, "items": verdict["items"][:1]})
    call(QA, "apply", "--round", loop, "--reviewer", "test/qa", ok=False)
    write(loop / "qa" / "verdict.json", verdict)
    applied = call(QA, "apply", "--round", loop, "--reviewer", "test/qa")
    assert applied["accepted"] == 1 and applied["rejected"] == 1
    assert state.accepted_authors_before(str(run), 2) == {"holder_one"}
    update = call(STATE, "update", "--run", run)
    assert update["gate_passed"] == 2 and update["leads"] == 1
    call(STATE, "note", "--run", run, "--role", "test/qa-1", "--tokens", 123,
         "--seconds", 5, "--model", "gpt-6-sol", "--effort", "high")
    companies = json.loads((run / "companies.json").read_text(encoding="utf-8"))
    assert companies["ZXQA"]["leads"] == 1 and companies["ZXQB"]["leads"] == 0
    final = call(FINAL, "--round", run, "--target", 2)
    assert final["delivered"] == 1 and final["qualification_qa"] == {"reviewed": 2, "accepted": 1, "rejected": 1}
    assert [x["id"] for x in json.loads((run / "delivered.json").read_text(encoding="utf-8"))] == ["post-1"]
    status = call(STATE, "status", "--run", run)
    assert status["delivered"] == 1, status
    output = Path(tmp) / "output"
    call(DELIVER, "--run", run, "--out-dir", output, ok=False)
    checks = json.loads((output / "checks.json").read_text(encoding="utf-8"))
    assert not checks["all_pass"] and not checks["checks"]["two_plus_sites"]
    assert not (Path(tmp) / "microcap-leads-history.jsonl").exists()
    call(METRICS, "--run", run, "--leads", run / "delivered.json", "--out", run / "run_metrics.json")
    measured = json.loads((run / "run_metrics.json").read_text(encoding="utf-8"))
    assert measured["funnel"]["qualification_qa"]["reviewed_occurrences"] == 2
    assert measured["funnel"]["independent_qualification_qa"] == 1
    assert measured["scorecard"]["human_approved_contacts_final"] is None
    assert measured["model"] == "gpt-6-sol" and measured["effort"] == "high"
    assert measured["tokens"]["by_model_effort"]["gpt-6-sol / high"]["tokens_noted"] == 123
    loop2 = run / "loop_2"
    good2 = {**good, "id": "post-3", "venue": "stocktwits", "author": "holder_three", "ticker": "ZXQC",
             "url": "https://example.com/post-3",
             "text": "I hold 800 shares. The board promised a launch date and then concealed a six-month delay.",
             "quote": "The board promised a launch date"}
    write(loop2 / "leads.json", [good2])
    (loop2 / "candidates.jsonl").write_text(json.dumps(good2) + "\n", encoding="utf-8")
    p2 = call(QA, "prep", "--round", loop2)
    i2 = json.loads(Path(p2["review_input"]).read_text(encoding="utf-8"))
    write(loop2 / "qa" / "verdict.json", {"rubric": i2["rubric"], "n": 1, "input_digest": i2["input_digest"],
         "items": [{"i": 0, "fingerprint": i2["items"][0]["fingerprint"], "current_holder": "explicit",
                    "independent_grievance": "yes", "quality": "good", "holder_evidence": "I hold 800 shares",
                    "grievance_evidence": "The board promised a launch date", "reason": "Board concealed promised launch delay"}]})
    call(QA, "apply", "--round", loop2, "--reviewer", "test/qa-2")
    update2 = call(STATE, "update", "--run", run)
    assert update2["gate_passed"] == 1 and update2["leads"] == 1
    status = call(STATE, "status", "--run", run)
    assert status["delivered"] == 2 and status["stop"]
    good_output = Path(tmp) / "good_output"
    delivered = call(DELIVER, "--run", run, "--out-dir", good_output)
    assert delivered["leads"] == 2 and delivered["checks_all_pass"]
    call(METRICS, "--run", run, "--leads", good_output / "leads.json", "--out", good_output / "run_metrics.json")
    final_metrics = json.loads((good_output / "run_metrics.json").read_text(encoding="utf-8"))
    assert final_metrics["funnel"]["qualification_qa"]["reviewed_occurrences"] == 3
    assert final_metrics["funnel"]["qualification_qa"]["rejected_occurrences"] == 1
    assert final_metrics["funnel"]["independent_qualification_qa"] == 2
    history = (Path(tmp) / "microcap-leads-history.jsonl").read_text(encoding="utf-8")
    assert "holder_one" in history and "holder_three" in history and "holder_two" not in history
    # A quota block during a later loop preserves approved leads but cannot deliver unfinished QA.
    config = json.loads((run / "run.json").read_text(encoding="utf-8"))
    write(run / "run.json", {**config, "target": 3})
    write(run / "loop_3" / "leads.json", [{**good, "author": "awaiting_review", "id": "post-4"}])
    partial = call(STATE, "status", "--run", run, "--weekly-quota-exhausted")
    assert partial["stop"] and partial["weekly_quota_exhausted"] and partial["delivered"] == 2
    assert partial["pending_qa_rounds"] == ["loop_3"]
    call(DELIVER, "--run", run, "--out-dir", good_output)
    result = json.loads((good_output / "run_report.json").read_text(encoding="utf-8"))
    assert result["leads"] == 2 and result["target"] == 3 and result["pending_qa_rounds"] == ["loop_3"]
    revised = [{**good, "text": good["text"] + " More detail."}, bad]
    write(loop / "leads.json", revised)
    call(FINAL, "--round", run, "--target", 2, ok=False)

print("I9 independent QA gate, rejection and stale-input checks passed")
