import contextlib
import io
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/microcap-leads/scripts"))
import state  # noqa: E402


def progress(run, *, delivered=5, quota_exhausted=False, **details):
    report = {"delivered": delivered, "sites": {"stocktwits": delivered - 1, "reddit_archive": 1},
              "non_stocktwits_share": 0.1, **details}
    stdout = io.StringIO()
    with patch.object(state, "final", return_value=report), contextlib.redirect_stdout(stdout):
        state.status(SimpleNamespace(run=str(run), weekly_quota_exhausted=quota_exhausted))
    return json.loads(stdout.getvalue())


def test_default_run_continues_past_old_caps_and_pivots_on_low_yield(tmp_path):
    state.jsave(str(tmp_path / "run.json"), {"target": 100, "started": time.time() - 7200})
    for i in range(1, 8):
        loop = tmp_path / f"loop_{i}" / "collect_stats"
        loop.mkdir(parents=True)
        (loop / "source.json").write_text('{"requests": 300}', encoding="utf-8")
    state.jsave(str(tmp_path / "loop_7" / "qualified_leads.json"), [
        {"author": "new_holder", "venue": "stocktwits", "id": "stocktwits:1"},
    ])
    (tmp_path / "agents.jsonl").write_text('{"loop": 7, "tokens": 2000000}\n', encoding="utf-8")
    result = progress(tmp_path, found_by={"loop_7": 1})
    assert not result["stop"]
    assert result["projected_tokens_per_lead"] > 40000
    assert result["source_yield_checkpoint"]["pivot_required"]
    assert not progress(tmp_path)["stop"]


def test_requested_target_stops_even_below_source_share_goal(tmp_path):
    state.jsave(str(tmp_path / "run.json"), {"target": 7, "started": time.time()})
    assert not progress(tmp_path, delivered=6)["stop"]
    assert progress(tmp_path, delivered=7, needs_widening=True)["stop"]


def test_pick_plans_an_eighth_loop_after_two_hours(tmp_path):
    state.jsave(str(tmp_path / "run.json"), {"target": 100, "started": time.time() - 7200, "started_iso": "test-start"})
    state.jsave(str(tmp_path / "sites.json"),
                {name: {"state": "candidate" if name == "stocktwits" else "retired", "yield": 0.0} for name in state.SITES})
    state.jsave(str(tmp_path / "companies.json"), {
        "EXMP": {"ticker": "EXMP", "stage": "unseen", "hits": 0, "leads": 0, "prior": 0.5,
                 "searches": {}, "pages": {}, "posts": 0},
    })
    stages = tmp_path / "loop_7" / "stages"
    stages.mkdir(parents=True)
    (stages / "state_update.json").write_text("{}", encoding="utf-8")
    stdout = io.StringIO()
    with patch.object(state, "final", return_value={"delivered": 5}), \
        patch.object(state, "ensure_background", return_value={}), \
        patch("snowball_venues.pending_queries", return_value=[]), contextlib.redirect_stdout(stdout):
        state.pick(SimpleNamespace(run=str(tmp_path), stocktwits_scout=True))
    plan = json.loads(stdout.getvalue())
    assert plan["loop"] == 8 and plan["seconds_left"] is None
    assert plan["companies_per_site"] == {"stocktwits": 1}


def test_quota_stop_persists_and_blocks_next_pick(tmp_path):
    state.jsave(str(tmp_path / "run.json"), {"target": 100, "started": time.time()})
    (tmp_path / "loop_1").mkdir()
    status = progress(tmp_path, quota_exhausted=True, pending_qa_rounds=["loop_1"])
    assert status["stop"] and status["weekly_quota_exhausted"]
    assert status["pending_qa_rounds"] == ["loop_1"]
    assert progress(tmp_path)["stop"]
    stdout = io.StringIO()
    with patch.object(state, "final", return_value={"delivered": 5, "sites": {}}), contextlib.redirect_stdout(stdout):
        state.pick(SimpleNamespace(run=str(tmp_path)))
    assert json.loads(stdout.getvalue())["weekly_quota_exhausted"]
    assert not (tmp_path / "loop_2").exists()
