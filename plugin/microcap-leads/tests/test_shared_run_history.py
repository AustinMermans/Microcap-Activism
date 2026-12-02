import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "skills/microcap-leads/scripts"
sys.path.insert(0, str(SCRIPTS))
import registry
import state


def test_zip_runs_share_people_and_sources(tmp_path, monkeypatch):
    work = tmp_path / "work"
    runs = work / "runs"
    old = runs / "old"
    old.mkdir(parents=True)
    person = {"venue": "reddit", "author": "Example", "id": "reddit:fixture"}
    registry.append_history(str(old / registry.HISTORY_DEFAULT), [person], "leads.json")
    previous, _ = registry.load_register(str(old / registry.SOURCES_DEFAULT))
    previous["sources"]["stocktwits"]["requests"] = 11
    registry.save_register(str(old / registry.SOURCES_DEFAULT), previous)

    def offline_universe(script, flag, out, *args):
        assert script.endswith("universe.py")
        Path(out).write_text('{"rows": []}', encoding="utf-8")

    monkeypatch.setattr(state.search, "run", offline_universe)
    for name in ("new1", "new2"):
        engine = runs / name / "engine"
        state.init(SimpleNamespace(run=str(engine), activism="", slice="0/1", non_us="", max_companies=0,
                                   history="", sources="", probe="", target=100, time_budget=1500, model="",
                                   effort="", token_ceiling=1300000, tpl_stop=40000, days=90, exclude_authors="",
                                   exclude_ids="", max_loops=5, include_history_repeats=False, no_events=True))
        cfg = json.loads((engine / "run.json").read_text())
        assert Path(cfg["history"]) == work / registry.HISTORY_DEFAULT
        assert Path(cfg["sources"]) == work / registry.SOURCES_DEFAULT
        register, _ = registry.load_register(cfg["sources"])
        assert register["sources"]["stocktwits"]["requests"] == 11
        assert cfg["history_people_at_start"] == (1 if name == "new1" else 2)
        assert "reddit_archive:example" in (engine / "history_persons.txt").read_text().splitlines()
        if name == "new1":
            second = dict(person, author="Another")
            assert registry.append_history(cfg["history"], [second], "runs/new1/leads.json", exclude_repeats=True) == 1
            assert registry.append_history(cfg["history"], [second], "runs/new1/leads.json", exclude_repeats=True) == 0
            with pytest.raises(ValueError, match="already delivered"):
                registry.append_history(cfg["history"], [second], "runs/new2/leads.json", exclude_repeats=True)
    assert len((work / registry.HISTORY_DEFAULT).read_text().splitlines()) == 2
