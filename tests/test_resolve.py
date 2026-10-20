from datetime import UTC, date, datetime

from src_capstone.resolve import cashtags, core_name, match_item
from src_capstone.schema import RawItem, UniverseRow

U = [
    UniverseRow(
        cik="0000000001",
        ticker="ACME",
        issuer_name="Acme Widgets, Inc.",
        market_cap_usd=1e8,
        market_cap_asof=date(2026, 10, 1),
        director_names=("Jane Q. Smith",),
    ),
    UniverseRow(
        cik="0000000002",
        ticker="ZZ",
        issuer_name="Zed Co",
        market_cap_usd=5e7,
        market_cap_asof=date(2026, 10, 1),
    ),
]


def _item(text, hint=None):
    return RawItem.create(
        run_id="r",
        venue="x",
        url="u",
        text=text,
        post_date=None,
        retrieved_at=datetime.now(UTC),
        hint_ticker=hint,
    )


def _methods(text, hint=None):
    return {(m.ticker, m.method) for m in match_item(_item(text, hint), U)}


def test_cashtags():
    assert cashtags("long $acme and $BRK.B, not US$5 or a$b") == {"ACME", "BRK.B"}


def test_core_name():
    assert core_name("The Acme Widgets, Inc.") == "acme widgets"


def test_cashtag_match():
    assert _methods("$ACME board is asleep") == {("ACME", "cashtag")}


def test_name_match_case_insensitive():
    assert _methods("ACME WIDGETS management needs to go") == {("ACME", "name")}


def test_director_match():
    assert _methods("jane q. smith should resign") == {("ACME", "director")}


def test_bare_ticker_needs_hint_and_uppercase():
    assert _methods("ACME is diluting again", hint="ACME") == {("ACME", "hint_ticker")}
    assert _methods("ACME is diluting again") == set()
    assert _methods("acme is diluting again", hint="ACME") == set()


def test_short_name_and_ticker_not_matched_loosely():
    assert _methods("zed went to the ZZ top concert", hint="ZZ") == set()
    assert _methods("$ZZ insiders selling") == {("ZZ", "cashtag")}
