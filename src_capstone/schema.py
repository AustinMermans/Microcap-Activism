"""Typed records that flow through the pipeline.

Facts (ticker, CIK, market cap, dates, URLs, hashes) are always set by code.
``Extraction`` is the only model-authored record, and every quote in it is
re-checked by ``gates.quote_in_raw_text`` before it can become a ``Lead``.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from enum import StrEnum
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from src_capstone.text import content_hash

Venue = Literal["x", "edgar", "reddit", "web"]
HoldingClaim = Literal["explicit", "implied", "none"]
Verification = Literal["confirmed", "weakened", "refuted", "inaccessible"]
MatchMethod = Literal["cashtag", "name", "director", "hint_ticker"]


class GrievanceCategory(StrEnum):
    """Fixed grievance taxonomy. Extend here only; prompts read this enum."""

    PAY = "pay"
    PERKS = "perks"
    DILUTION = "dilution"
    RELATED_PARTY = "related_party"
    NEPOTISM = "nepotism"
    BAD_ACQUISITION = "bad_acquisition"
    ENTRENCHMENT = "entrenchment"
    CAPITAL_ALLOCATION = "capital_allocation"
    DISCLOSURE = "disclosure"
    OTHER_GOVERNANCE = "other_governance"


_CATEGORY_PHRASE: dict[GrievanceCategory, str] = {
    GrievanceCategory.PAY: "executive pay",
    GrievanceCategory.PERKS: "perks",
    GrievanceCategory.DILUTION: "dilution",
    GrievanceCategory.RELATED_PARTY: "related-party dealings",
    GrievanceCategory.NEPOTISM: "nepotism",
    GrievanceCategory.BAD_ACQUISITION: "a bad acquisition",
    GrievanceCategory.ENTRENCHMENT: "entrenchment",
    GrievanceCategory.CAPITAL_ALLOCATION: "capital allocation",
    GrievanceCategory.DISCLOSURE: "disclosure",
    GrievanceCategory.OTHER_GOVERNANCE: "governance",
}


class UniverseRow(BaseModel):
    """One U.S.-listed issuer in the cap band. Built entirely by code."""

    model_config = ConfigDict(frozen=True)

    cik: str | None = None
    ticker: str
    issuer_name: str
    market_cap_usd: float
    market_cap_asof: date
    market_cap_source: str = "yfinance"
    director_names: tuple[str, ...] = ()


class RawItem(BaseModel):
    """A collected post, stored verbatim before any model reads it."""

    model_config = ConfigDict(frozen=True)

    item_id: str
    run_id: str
    venue: Venue
    url: str
    post_date: datetime | None
    retrieved_at: datetime
    text: str
    content_hash: str
    author_handle: str | None = None
    author_profile_url: str | None = None
    # Ticker the collector was looping over when it found this item. A search
    # hint only; ``resolve`` must still find evidence for it in the text.
    hint_ticker: str | None = None

    @classmethod
    def create(
        cls,
        *,
        run_id: str,
        venue: Venue,
        url: str,
        text: str,
        post_date: datetime | None,
        retrieved_at: datetime,
        author_handle: str | None = None,
        author_profile_url: str | None = None,
        hint_ticker: str | None = None,
    ) -> RawItem:
        """Build a RawItem with the hash and ID computed in code."""
        h = content_hash(text)
        return cls(
            item_id=f"{venue}:{h[:16]}",
            run_id=run_id,
            venue=venue,
            url=url,
            post_date=post_date,
            retrieved_at=retrieved_at,
            text=text,
            content_hash=h,
            author_handle=author_handle,
            author_profile_url=author_profile_url,
            hint_ticker=hint_ticker,
        )


class ResolvedItem(BaseModel):
    """A RawItem matched to one universe issuer by ``resolve`` (code, not model)."""

    model_config = ConfigDict(frozen=True)

    item_id: str
    cik: str
    ticker: str
    method: MatchMethod
    evidence: str


class Extraction(BaseModel):
    """Claude's reading of one RawItem. Model-authored; quotes are re-checked in code."""

    is_shareholder_grievance: bool = Field(
        description="True only if the author criticises management/board conduct."
    )
    quote_verbatim: str = Field(description="Exact span from the post stating the grievance.")
    holding_claim: HoldingClaim
    holding_quote: str | None = Field(
        None, description="Exact span showing ownership; required unless holding_claim='none'."
    )
    grievance_target: str = Field(description="Who is criticised, e.g. 'the board', 'the CEO'.")
    grievance_category: GrievanceCategory
    grievance_summary: str = Field(description="One short clause: the 'because Y'.")
    specificity: int = Field(ge=1, le=5)
    escalation: bool = Field(
        description="Author mentions acting: voting against, writing the board, proxy, etc."
    )
    promoter_flag: bool = Field(description="Reads like promotion/pumping rather than ownership.")


class Candidate(BaseModel):
    """RawItem + issuer + extraction moving through gates and verification."""

    raw: RawItem
    row: UniverseRow
    extraction: Extraction
    gate_failures: list[str] = Field(default_factory=list)

    @property
    def passed_gates(self) -> bool:
        return not self.gate_failures


class Lead(BaseModel):
    """One output row: a shareholder voicing a board-level grievance."""

    lead_id: str
    handle: str
    profile_url: str | None
    venue: Venue
    ticker: str
    issuer_name: str
    cik: str
    market_cap_usd: float
    market_cap_asof: date
    post_url: str
    post_date: datetime
    retrieved_at: datetime
    quote_verbatim: str
    holding_claim: HoldingClaim
    holding_quote: str | None
    grievance_target: str
    grievance_category: GrievanceCategory
    grievance_summary: str
    specificity: int = Field(ge=1, le=5)
    escalation: bool
    author_posts_on_ticker: int = Field(ge=0)
    promoter_flag: bool
    corroborating_authors: int = Field(ge=0)
    verification: Verification
    contact_route: str | None
    lead_score: float = 0.0

    @staticmethod
    def make_id(venue: str, handle: str, post_url: str) -> str:
        return hashlib.sha256(f"{venue}|{handle}|{post_url}".encode()).hexdigest()[:16]

    def headline(self) -> str:
        """The one-sentence 'I own X and the board has a problem because Y', built in code."""
        holds = {
            "explicit": "says they own",
            "implied": "implies they own",
            "none": "comments on",
        }[self.holding_claim]
        category = _CATEGORY_PHRASE[GrievanceCategory(self.grievance_category)]
        summary = self.grievance_summary.strip().rstrip(".")
        return (
            f"{self.handle} ({self.venue}) {holds} {self.ticker} ({self.issuer_name}) "
            f"and faults {self.grievance_target.strip()} over {category}: {summary}."
        )


LEAD_COLUMNS = ["headline", *Lead.model_fields]


def leads_to_frame(leads: list[Lead]) -> pd.DataFrame:
    """Leads -> DataFrame with a stable column order, even when empty."""
    rows = [{"headline": lead.headline(), **lead.model_dump(mode="json")} for lead in leads]
    return pd.DataFrame(rows, columns=LEAD_COLUMNS)
