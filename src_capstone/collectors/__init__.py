"""Collector registry and the per-venue collect node."""

from __future__ import annotations

from src_capstone.collectors.base import Collector
from src_capstone.collectors.edgar import EdgarCollector
from src_capstone.collectors.reddit import RedditCollector
from src_capstone.collectors.web_claude import WebClaudeCollector
from src_capstone.collectors.x_grok import XGrokCollector
from src_capstone.config import RunConfig
from src_capstone.schema import UniverseRow
from src_capstone.state import stub_hit
from src_capstone.store import audit

REGISTRY: dict[str, type] = {
    "x": XGrokCollector,
    "edgar": EdgarCollector,
    "reddit": RedditCollector,
    "web": WebClaudeCollector,
}


def enabled_venues(cfg: RunConfig) -> list[str]:
    return [v for v in cfg.enabled_venues() if v in REGISTRY]


def batches(universe: list[UniverseRow], size: int) -> list[list[UniverseRow]]:
    return [universe[i : i + size] for i in range(0, len(universe), size)]


def collect_venue_node(payload: dict, *, ctx) -> dict:
    """Run one venue over the WHOLE universe, batch by batch.

    ``payload`` is ``{"venue": str, "universe": list[UniverseRow]}``.
    Every batch is attempted; the model never picks which tickers to search.
    """
    venue: str = payload["venue"]
    collector: Collector = REGISTRY[venue]()
    items, errors = [], []
    # Always call at least once, so stubbed collectors report themselves even
    # when the universe is empty.
    for batch in batches(payload["universe"], ctx.cfg.universe_batch_size) or [[]]:
        try:
            items.extend(collector.collect(batch, ctx.cfg, ctx.clients, run_id=ctx.run_id))
        except NotImplementedError as exc:
            return {"raw_items": [], "stubbed": [stub_hit(f"collect[{venue}]", exc)]}
        except Exception as exc:  # one bad batch must not sink the venue
            errors.append(f"collect[{venue}]: {type(exc).__name__}: {exc}")
    audit("stage.collect", ctx.run_id, venue=venue, items=len(items), errors=len(errors))
    return {"raw_items": items, "errors": errors}


__all__ = ["Collector", "REGISTRY", "batches", "collect_venue_node", "enabled_venues"]
