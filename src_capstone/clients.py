"""Client factories. The ONLY place SDK clients are constructed.

Keys come in explicitly from ``Keys``; nothing reads API keys from the
environment. Constructing a client makes no network call.
"""

from __future__ import annotations

from dataclasses import dataclass

import anthropic
import openai
import praw

from src_capstone.config import RunConfig, ServerSettings
from src_capstone.keys import Keys

XAI_BASE_URL = "https://api.x.ai/v1"


class MissingKeyError(RuntimeError):
    pass


def make_claude(keys: Keys, cfg: RunConfig) -> anthropic.Anthropic:
    """Anthropic client for extraction, verification and web_search/web_fetch.

    ``cfg`` is accepted so retry/timeouts can be tuned per run later.
    """
    if not keys.anthropic:
        raise MissingKeyError("Anthropic key is required.")
    return anthropic.Anthropic(api_key=keys.anthropic, max_retries=3)


def make_grok(keys: Keys) -> openai.OpenAI:
    """xAI client via the OpenAI SDK, for the Responses API ``x_search`` tool."""
    if not keys.xai:
        raise MissingKeyError("xAI key is required.")
    return openai.OpenAI(api_key=keys.xai, base_url=XAI_BASE_URL, max_retries=3)


def make_reddit(settings: ServerSettings) -> praw.Reddit | None:
    """Read-only Reddit client from server-side app credentials, or None if unset."""
    if not (settings.reddit_client_id and settings.reddit_client_secret):
        return None
    return praw.Reddit(
        client_id=settings.reddit_client_id,
        client_secret=settings.reddit_client_secret.get_secret_value(),
        user_agent=settings.reddit_user_agent,
        check_for_async=False,
    )


@dataclass(frozen=True, repr=False)
class Clients:
    """Bundle handed to collectors, extract and verify."""

    claude: anthropic.Anthropic
    grok: openai.OpenAI
    reddit: praw.Reddit | None
    settings: ServerSettings

    def __repr__(self) -> str:
        return f"Clients(claude=<set>, grok=<set>, reddit={'<set>' if self.reddit else None})"


def make_clients(keys: Keys, cfg: RunConfig, settings: ServerSettings) -> Clients:
    return Clients(
        claude=make_claude(keys, cfg),
        grok=make_grok(keys),
        reddit=make_reddit(settings),
        settings=settings,
    )
