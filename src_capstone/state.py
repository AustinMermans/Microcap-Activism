"""Shared pipeline state and per-run context.

``SweepState`` is plain data and is what flows between nodes. ``RunContext``
carries clients, config and the store; it is bound to nodes by ``graph.py`` and
never placed in state, so keys and clients cannot leak into traces.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, TypedDict

from src_capstone.clients import Clients
from src_capstone.config import RunConfig
from src_capstone.schema import Candidate, Lead, RawItem, ResolvedItem, UniverseRow
from src_capstone.store import RunStore


@dataclass(frozen=True)
class RunContext:
    run_id: str
    cfg: RunConfig
    clients: Clients
    store: RunStore
    now: datetime


class SweepState(TypedDict, total=False):
    run_id: str
    universe: list[UniverseRow]
    raw_items: Annotated[list[RawItem], operator.add]  # fan-in from collectors
    stored_items: list[RawItem]  # after store dedup
    resolved: list[ResolvedItem]
    candidates: list[Candidate]  # after extract
    gated: list[Candidate]  # passed all gates
    verifications: dict[str, str]  # item_id -> Verification
    leads: list[Lead]  # all scored leads, any verification
    top: list[Lead]  # confirmed only, deduped, capped
    stubbed: Annotated[list[str], operator.add]  # stages that hit NotImplementedError
    errors: Annotated[list[str], operator.add]


def stub_hit(stage: str, exc: NotImplementedError) -> str:
    """Uniform label recorded when a stubbed stage is reached."""
    detail = str(exc) or "not implemented"
    return f"{stage}: {detail}"
