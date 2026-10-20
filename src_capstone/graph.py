"""LangGraph wiring ONLY. All logic lives in the node modules.

universe -> collect[venue]* (fan-out via Send) -> store -> resolve -> extract
-> gates -> verify -> rank -> top
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial

import pandas as pd
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from src_capstone.clients import make_clients
from src_capstone.collectors import collect_venue_node, enabled_venues
from src_capstone.config import RunConfig, get_settings
from src_capstone.extract import extract_node
from src_capstone.gates import gates_node
from src_capstone.keys import Keys
from src_capstone.rank import rank_node, top_node
from src_capstone.resolve import resolve_node
from src_capstone.schema import leads_to_frame
from src_capstone.state import RunContext, SweepState
from src_capstone.store import RunStore, audit, new_run_id, store_node
from src_capstone.universe import universe_node
from src_capstone.verify import verify_node

LINEAR = ["store", "resolve", "extract", "gates", "verify", "rank", "top"]
STAGES = ["universe", "collect", *LINEAR]

ProgressFn = Callable[[str, float], None]


def build_graph(ctx: RunContext):
    g = StateGraph(SweepState)
    g.add_node("universe", partial(universe_node, ctx=ctx))
    g.add_node("collect", partial(collect_venue_node, ctx=ctx))
    for name, fn in [
        ("store", store_node),
        ("resolve", resolve_node),
        ("extract", extract_node),
        ("gates", gates_node),
        ("verify", verify_node),
        ("rank", rank_node),
        ("top", top_node),
    ]:
        g.add_node(name, partial(fn, ctx=ctx))

    def fan_out(state: SweepState):
        venues = enabled_venues(ctx.cfg)
        if not venues:
            return "store"
        return [Send("collect", {"venue": v, "universe": state["universe"]}) for v in venues]

    g.add_edge(START, "universe")
    g.add_conditional_edges("universe", fan_out, ["collect", "store"])
    g.add_edge("collect", "store")
    for a, b in zip(LINEAR, LINEAR[1:], strict=False):
        g.add_edge(a, b)
    g.add_edge("top", END)
    return g.compile()


def run_sweep(keys: Keys, cfg: RunConfig, on_progress: ProgressFn | None = None) -> pd.DataFrame:
    """Run one sweep and return confirmed leads.

    ``df.attrs`` carries ``run_id``, ``stubbed`` (stages that hit a stub) and ``errors``.
    """
    run_id = new_run_id()
    ctx = RunContext(
        run_id=run_id,
        cfg=cfg,
        clients=make_clients(keys, cfg, get_settings()),
        store=RunStore(),
        now=datetime.now(UTC),
    )
    audit("run.start", run_id, cfg=cfg.model_dump())
    final: dict = {"run_id": run_id, "stubbed": [], "errors": []}
    seen: set[str] = set()
    for update in build_graph(ctx).stream({"run_id": run_id}, stream_mode="updates"):
        for node, delta in update.items():
            for k, v in (delta or {}).items():
                if k in ("stubbed", "errors", "raw_items"):
                    final[k] = final.get(k, []) + list(v)
                else:
                    final[k] = v
            seen.add(node)
            if on_progress:
                on_progress(node, len(seen & set(STAGES)) / len(STAGES))
    df = leads_to_frame(final.get("top", []))
    df.attrs.update(run_id=run_id, stubbed=final["stubbed"], errors=final["errors"])
    audit("run.end", run_id, leads=len(df), stubbed=final["stubbed"])
    return df
