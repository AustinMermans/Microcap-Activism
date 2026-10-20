"""Collector protocol.

A collector receives a batch of universe rows and MUST search every row in it
(design rule 2: code, not a model, decides coverage). It returns raw items built
with ``RawItem.create`` so hashes, IDs and timestamps are computed in code.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from src_capstone.clients import Clients
from src_capstone.config import RunConfig
from src_capstone.schema import RawItem, UniverseRow, Venue


@runtime_checkable
class Collector(Protocol):
    name: Venue

    def collect(
        self,
        universe_batch: list[UniverseRow],
        cfg: RunConfig,
        clients: Clients,
        *,
        run_id: str,
    ) -> list[RawItem]:
        """Search this venue for every row in ``universe_batch``; return raw posts."""
        ...
