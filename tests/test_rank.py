from datetime import UTC, date, datetime

import pytest

from src_capstone.rank import score, score_lead, select_top
from src_capstone.schema import GrievanceCategory, Lead


def test_worked_example():
    # explicit holder, specificity 4, 11 posts (P=1), 3 corroborators (C=0.6),
    # no escalation, not promoter: 0.30 + 0.20 + 0.15 + 0.09 + 0 = 0.74
    assert score(
        holding_claim="explicit",
        specificity=4,
        author_posts_on_ticker=11,
        corroborating_authors=3,
        escalation=False,
        promoter_flag=False,
    ) == pytest.approx(0.74)


def test_maximum_and_promoter_penalty():
    kw = dict(
        holding_claim="explicit",
        specificity=5,
        author_posts_on_ticker=50,
        corroborating_authors=50,
        escalation=True,
    )
    assert score(**kw, promoter_flag=False) == pytest.approx(1.0)
    assert score(**kw, promoter_flag=True) == pytest.approx(0.5)


def test_implied_and_none_holding():
    base = dict(
        specificity=5,
        author_posts_on_ticker=0,
        corroborating_authors=0,
        escalation=False,
        promoter_flag=False,
    )
    assert score(holding_claim="implied", **base) == pytest.approx(0.40)
    assert score(holding_claim="none", **base) == pytest.approx(0.25)


def test_specificity_bounds():
    with pytest.raises(ValueError):
        score(
            holding_claim="none",
            specificity=0,
            author_posts_on_ticker=0,
            corroborating_authors=0,
            escalation=False,
            promoter_flag=False,
        )


def _lead(handle, verification="confirmed", specificity=3, day=1):
    return Lead(
        lead_id=handle,
        handle=handle,
        profile_url=None,
        venue="x",
        ticker="ACME",
        issuer_name="Acme Corp",
        cik="0000000001",
        market_cap_usd=1e8,
        market_cap_asof=date(2026, 10, 1),
        post_url=f"https://x.com/{handle}/status/{day}",
        post_date=datetime(2026, 10, day, tzinfo=UTC),
        retrieved_at=datetime(2026, 10, 20, tzinfo=UTC),
        quote_verbatim="the board keeps diluting us",
        holding_claim="explicit",
        holding_quote="I own shares",
        grievance_target="the board",
        grievance_category=GrievanceCategory.DILUTION,
        grievance_summary="repeated ATM offerings",
        specificity=specificity,
        escalation=False,
        author_posts_on_ticker=1,
        promoter_flag=False,
        corroborating_authors=0,
        verification=verification,
        contact_route=None,
    )


def test_select_top_confirmed_only_dedup_and_cap():
    leads = [
        score_lead(_lead("a", specificity=2, day=1)),
        score_lead(_lead("A", specificity=5, day=2)),  # same person, better post
        score_lead(_lead("b", verification="weakened", specificity=5)),
        score_lead(_lead("c", verification="refuted")),
        score_lead(_lead("d", verification="inaccessible")),
        score_lead(_lead("e", specificity=4)),
    ]
    top = select_top(leads, max_leads=10)
    assert [lead.handle for lead in top] == ["A", "e"]
    assert all(lead.verification == "confirmed" for lead in top)
    assert len(select_top(leads, max_leads=1)) == 1
