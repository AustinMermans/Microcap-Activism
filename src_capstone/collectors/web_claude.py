"""Investor message boards / web via Claude ``web_search`` + ``web_fetch``."""

from __future__ import annotations

from src_capstone.clients import Clients
from src_capstone.config import RunConfig
from src_capstone.schema import RawItem, UniverseRow

WEB_SEARCH_PROMPT = "TODO: board search instructions (return URLs only; text comes from fetch)."

BOARD_DOMAINS = ("investorshub.advfn.com", "stocktwits.com", "seekingalpha.com")


class WebClaudeCollector:
    """One search per ticker restricted to BOARD_DOMAINS.

    The stored ``text`` must come from the ``web_fetch`` result (the page content),
    not from Claude's summary, so later quote gates check against the source.
    """

    name = "web"

    def collect(
        self,
        universe_batch: list[UniverseRow],
        cfg: RunConfig,
        clients: Clients,
        *,
        run_id: str,
    ) -> list[RawItem]:
        raise NotImplementedError("collectors.web_claude")
