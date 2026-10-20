from datetime import UTC, date, datetime

from src_capstone.schema import LEAD_COLUMNS, GrievanceCategory, Lead, RawItem, leads_to_frame


def _lead(**overrides):
    base = dict(
        lead_id="l1",
        handle="@valueholder",
        profile_url="https://x.com/valueholder",
        venue="x",
        ticker="ACME",
        issuer_name="Acme Corp",
        cik="0000000001",
        market_cap_usd=8.2e7,
        market_cap_asof=date(2026, 10, 19),
        post_url="https://x.com/valueholder/status/1",
        post_date=datetime(2026, 10, 1, tzinfo=UTC),
        retrieved_at=datetime(2026, 10, 20, tzinfo=UTC),
        quote_verbatim="the board keeps diluting us",
        holding_claim="explicit",
        holding_quote="I own 40k shares",
        grievance_target="the board",
        grievance_category=GrievanceCategory.DILUTION,
        grievance_summary="it approved three ATM offerings this year.",
        specificity=4,
        escalation=False,
        author_posts_on_ticker=3,
        promoter_flag=False,
        corroborating_authors=2,
        verification="confirmed",
        contact_route="X profile (public DM/reply)",
    )
    return Lead(**{**base, **overrides})


def test_headline_explicit():
    assert _lead().headline() == (
        "@valueholder (x) says they own ACME (Acme Corp) and faults the board over "
        "dilution: it approved three ATM offerings this year."
    )


def test_headline_implied_and_none():
    assert " implies they own ACME " in _lead(holding_claim="implied").headline()
    h = _lead(holding_claim="none", grievance_category="pay", grievance_target="the CEO")
    assert h.headline().startswith("@valueholder (x) comments on ACME")
    assert "faults the CEO over executive pay:" in h.headline()


def test_frame_columns_stable_when_empty():
    df = leads_to_frame([])
    assert list(df.columns) == LEAD_COLUMNS and df.empty
    df = leads_to_frame([_lead()])
    assert df.loc[0, "headline"] == _lead().headline()


def test_raw_item_hash_ignores_whitespace():
    kw = dict(run_id="r", venue="x", url="u", post_date=None, retrieved_at=datetime.now(UTC))
    a = RawItem.create(text="Board  is\nentrenched", **kw)
    b = RawItem.create(text="Board is entrenched", **kw)
    assert a.content_hash == b.content_hash and a.item_id == b.item_id
