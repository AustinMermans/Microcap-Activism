"""X (Twitter) via Grok: xAI Responses API with the ``x_search`` tool."""

from __future__ import annotations

from src_capstone.clients import Clients
from src_capstone.config import RunConfig
from src_capstone.schema import RawItem, UniverseRow

X_SEARCH_PROMPT = "TODO: X search instructions (return posts verbatim with URL, author, date)."


class XGrokCollector:
    """One x_search call per ticker (cashtag + issuer name), lookback-bounded.

    Grok only *retrieves*. Code builds the query per ticker, and it parses post
    URL, author handle and timestamp from the tool's citations, never from prose.
    """

    name = "x"

    def collect(
        self,
        universe_batch: list[UniverseRow],
        cfg: RunConfig,
        clients: Clients,
        *,
        run_id: str,
    ) -> list[RawItem]:
        # Planned: for row in universe_batch: clients.grok.responses.create(
        #   model=cfg.grok_model, tools=[{"type": "x_search", ...from/to dates...}], ...)
        raise NotImplementedError("collectors.x_grok")
