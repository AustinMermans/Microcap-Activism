"""Reddit via PRAW (server-side app credentials, read-only)."""

from __future__ import annotations

from src_capstone.clients import Clients
from src_capstone.config import RunConfig
from src_capstone.schema import RawItem, UniverseRow

SUBREDDITS = ("smallstreetbets", "pennystocks", "microcap", "SecurityAnalysis", "stocks")


class RedditCollector:
    """Searches posts and comments for each ticker/issuer name across SUBREDDITS."""

    name = "reddit"

    def collect(
        self,
        universe_batch: list[UniverseRow],
        cfg: RunConfig,
        clients: Clients,
        *,
        run_id: str,
    ) -> list[RawItem]:
        # Planned: if clients.reddit is None, return [] and audit "reddit.disabled";
        # else search each subreddit for f'"{row.ticker}" OR "{row.issuer_name}"'.
        raise NotImplementedError("collectors.reddit")
