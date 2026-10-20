"""End-to-end with stubs: the graph runs, reports stubs, and returns an empty frame."""

from src_capstone.config import RunConfig
from src_capstone.graph import STAGES, run_sweep
from src_capstone.keys import Keys
from src_capstone.schema import LEAD_COLUMNS


def test_stubbed_sweep_runs_end_to_end():
    progress = []
    df = run_sweep(
        Keys(anthropic="a-key", xai="x-key"),
        RunConfig(),
        on_progress=lambda stage, frac: progress.append((stage, frac)),
    )
    assert df.empty and list(df.columns) == LEAD_COLUMNS
    stubbed = " ".join(df.attrs["stubbed"])
    for stage in ("universe", "collect[x]", "collect[edgar]", "collect[reddit]", "collect[web]"):
        assert stage in stubbed
    assert df.attrs["run_id"]
    assert {s for s, _ in progress} == set(STAGES)
    assert progress[-1][1] == 1.0
