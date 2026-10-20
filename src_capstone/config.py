"""Run configuration and server-side settings.

``RunConfig`` holds per-run, user-tunable knobs. ``ServerSettings`` holds
operator-owned values (SEC user agent, Reddit app credentials) read from ``.env``.
User API keys are *not* here; they live in ``keys.Keys``.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class RunConfig(BaseModel):
    """Per-run settings. Defaults match the client spec."""

    model_config = {"frozen": True}

    lookback_days: int = Field(90, ge=1)
    max_leads: int = Field(100, ge=1)
    cap_min: float = Field(5e6, ge=0)
    cap_max: float = Field(3e8, gt=0)

    # Model IDs. Claude: extraction, verification, web boards. Grok: X search.
    claude_extract_model: str = "claude-sonnet-5"
    claude_verify_model: str = "claude-opus-5-5"
    claude_web_model: str = "claude-sonnet-5"
    grok_model: str = "grok-4"  # TODO: confirm current xAI model ID with x_search support

    # Per-venue toggles. Code loops over every enabled venue; models never choose.
    enable_x: bool = True
    enable_edgar: bool = True
    enable_reddit: bool = True
    enable_web: bool = True

    # How many universe rows one collector call receives.
    universe_batch_size: int = Field(25, ge=1)
    # Dev-only cap on universe size; None means the full filtered universe.
    max_tickers: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def _check_cap_range(self) -> RunConfig:
        if self.cap_min >= self.cap_max:
            raise ValueError("cap_min must be below cap_max")
        return self

    def enabled_venues(self) -> list[str]:
        toggles = {
            "x": self.enable_x,
            "edgar": self.enable_edgar,
            "reddit": self.enable_reddit,
            "web": self.enable_web,
        }
        return [venue for venue, on in toggles.items() if on]


class ServerSettings(BaseSettings):
    """Operator settings from environment / ``.env``. Never user API keys."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    sec_user_agent: str = ""  # SEC requires "Name email@domain"
    reddit_client_id: str | None = None
    reddit_client_secret: SecretStr | None = None
    reddit_user_agent: str = "microcap-activism/0.1"


@lru_cache(maxsize=1)
def get_settings() -> ServerSettings:
    return ServerSettings()
