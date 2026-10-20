from datetime import UTC, date, datetime, timedelta

import pytest

from src_capstone.gates import cap_in_range, date_in_window, quote_in_raw_text, ticker_in_universe

RAW = (
    "I've held $ACME since 2021. The board just approved another  “at-the-market”\n"
    "offering — that's the third dilution this year. Vote against the directors."
)


class TestQuote:
    def test_exact(self):
        assert quote_in_raw_text("that's the third dilution this year", RAW)[0]

    def test_whitespace_and_smart_quotes_tolerated(self):
        assert quote_in_raw_text('another "at-the-market" offering - that\'s', RAW)[0]

    @pytest.mark.parametrize(
        "near_miss",
        [
            "that's the fourth dilution this year",  # one word changed
            "That's the third dilution this year",  # case changed
            "that's the third dilution this year!",  # punctuation added
            "The board just approved ... the third dilution",  # ellipsis splice
            "thats the third dilution this year",  # apostrophe dropped
        ],
    )
    def test_near_misses_fail(self, near_miss):
        ok, reason = quote_in_raw_text(near_miss, RAW)
        assert not ok and "not found" in reason

    @pytest.mark.parametrize("quote", [None, "", "   ", "board"])
    def test_empty_or_too_short(self, quote):
        assert not quote_in_raw_text(quote, RAW)[0]


class TestDate:
    NOW = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)

    def test_exact_lower_boundary_passes(self):
        assert date_in_window(self.NOW - timedelta(days=90), self.NOW, 90)[0]

    def test_one_second_past_boundary_fails(self):
        ok, reason = date_in_window(self.NOW - timedelta(days=90, seconds=1), self.NOW, 90)
        assert not ok and "older" in reason

    def test_now_passes(self):
        assert date_in_window(self.NOW, self.NOW, 90)[0]

    def test_future_fails(self):
        ok, reason = date_in_window(self.NOW + timedelta(seconds=1), self.NOW, 90)
        assert not ok and "future" in reason

    def test_missing_fails(self):
        assert not date_in_window(None, self.NOW, 90)[0]

    def test_naive_is_treated_as_utc(self):
        assert date_in_window(datetime(2026, 10, 1), self.NOW, 90)[0]

    def test_other_timezone_normalised(self):
        from datetime import timezone

        tz = timezone(timedelta(hours=-5))
        # 07:00 at -05:00 == 12:00 UTC == NOW: still in window, not future.
        assert date_in_window(datetime(2026, 10, 20, 7, 0, tzinfo=tz), self.NOW, 90)[0]

    def test_plain_date(self):
        assert date_in_window(date(2026, 7, 23), self.NOW, 90)[0]
        assert not date_in_window(date(2026, 7, 21), self.NOW, 90)[0]


class TestCap:
    @pytest.mark.parametrize("cap", [5e6, 3e8, 1e8])
    def test_inclusive_edges_and_middle(self, cap):
        assert cap_in_range(cap, 5e6, 3e8)[0]

    @pytest.mark.parametrize("cap", [5e6 - 1, 3e8 + 1])
    def test_just_outside(self, cap):
        assert not cap_in_range(cap, 5e6, 3e8)[0]

    @pytest.mark.parametrize("cap", [None, float("nan"), 0, -1, "abc", True])
    def test_missing_or_bad(self, cap):
        assert not cap_in_range(cap, 5e6, 3e8)[0]


class TestTicker:
    U = {"ACME", "BRK.B"}

    @pytest.mark.parametrize("t", ["ACME", "acme", "$ACME", " ACME ", "brk.b"])
    def test_match(self, t):
        assert ticker_in_universe(t, self.U)[0]

    @pytest.mark.parametrize("t", ["ACM", "ACMEE", "", None, "$"])
    def test_no_match(self, t):
        assert not ticker_in_universe(t, self.U)[0]
