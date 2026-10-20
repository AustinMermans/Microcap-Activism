"""Lead scoring and top-N selection. Fully implemented, pure code.

    score = 0.30*H + 0.25*S + 0.15*P + 0.15*C + 0.15*E - 0.5*promoter

    H  holding claim: explicit=1, implied=0.5, none=0
    S  specificity / 5
    P  min(author_posts_on_ticker / P_FULL_AT, 1)      persistence
    C  min(corroborating_authors / C_FULL_AT, 1)       other distinct authors, same ticker
    E  1 if the author mentions escalation, else 0
"""

from __future__ import annotations

from src_capstone.assemble import build_leads
from src_capstone.schema import HoldingClaim, Lead
from src_capstone.store import audit

W_HOLDING, W_SPECIFICITY, W_PERSISTENCE, W_CORROBORATION, W_ESCALATION = (
    0.30,
    0.25,
    0.15,
    0.15,
    0.15,
)
PROMOTER_PENALTY = 0.5
P_FULL_AT = 10  # posts on the ticker for full persistence credit
C_FULL_AT = 5  # corroborating authors for full corroboration credit

HOLDING_WEIGHT: dict[HoldingClaim, float] = {"explicit": 1.0, "implied": 0.5, "none": 0.0}


def score(
    *,
    holding_claim: HoldingClaim,
    specificity: int,
    author_posts_on_ticker: int,
    corroborating_authors: int,
    escalation: bool,
    promoter_flag: bool,
) -> float:
    if not 1 <= specificity <= 5:
        raise ValueError("specificity must be 1-5")
    h = HOLDING_WEIGHT[holding_claim]
    s = specificity / 5
    p = min(max(author_posts_on_ticker, 0) / P_FULL_AT, 1.0)
    c = min(max(corroborating_authors, 0) / C_FULL_AT, 1.0)
    e = 1.0 if escalation else 0.0
    raw = (
        W_HOLDING * h
        + W_SPECIFICITY * s
        + W_PERSISTENCE * p
        + W_CORROBORATION * c
        + W_ESCALATION * e
        - PROMOTER_PENALTY * (1.0 if promoter_flag else 0.0)
    )
    return round(raw, 4)


def score_lead(lead: Lead) -> Lead:
    return lead.model_copy(
        update={
            "lead_score": score(
                holding_claim=lead.holding_claim,
                specificity=lead.specificity,
                author_posts_on_ticker=lead.author_posts_on_ticker,
                corroborating_authors=lead.corroborating_authors,
                escalation=lead.escalation,
                promoter_flag=lead.promoter_flag,
            )
        }
    )


def select_top(leads: list[Lead], max_leads: int) -> list[Lead]:
    """Confirmed only (design rule 5), one lead per person, best score first."""
    best: dict[tuple[str, str], Lead] = {}
    for lead in leads:
        if lead.verification != "confirmed":
            continue
        key = (lead.venue, lead.handle.lower())
        if key not in best or lead.lead_score > best[key].lead_score:
            best[key] = lead
    ordered = sorted(best.values(), key=lambda x: (-x.lead_score, -x.post_date.timestamp()))
    return ordered[:max_leads]


def rank_node(state: dict, *, ctx) -> dict:
    leads = build_leads(
        state.get("gated", []),
        state.get("verifications", {}),
        state.get("stored_items", []),
        state.get("resolved", []),
    )
    return {"leads": [score_lead(lead) for lead in leads]}


def top_node(state: dict, *, ctx) -> dict:
    top = select_top(state.get("leads", []), ctx.cfg.max_leads)
    audit("stage.top", ctx.run_id, leads=len(top))
    return {"top": top}
