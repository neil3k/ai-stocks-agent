"""Unit tests for AlphaVantageRateLimiter.

Tests cover: request counting, daily reset, limit enforcement,
per-run distribution budget.

Requirements: 1.3, 19.3
"""

from datetime import date, datetime, timezone

import pytest

from src.services.alpha_vantage_rate_limiter import AlphaVantageRateLimiter


# --- Helpers ---


def make_clock(dt: datetime):
    """Create a clock callable returning a fixed datetime."""
    return lambda: dt


def utc_dt(year, month, day, hour=0, minute=0, second=0):
    """Create a UTC datetime."""
    return datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)


# --- Request Counting Tests ---


class TestRequestCounting:
    """Tests for basic request counting."""

    def test_starts_at_zero(self):
        """Should start with zero requests counted."""
        limiter = AlphaVantageRateLimiter(clock=make_clock(utc_dt(2024, 6, 10, 8, 0)))
        assert limiter.request_count == 0
        assert limiter.remaining_requests() == 25

    def test_increments_on_record(self):
        """Should increment count when record_request is called."""
        limiter = AlphaVantageRateLimiter(clock=make_clock(utc_dt(2024, 6, 10, 8, 0)))

        limiter.record_request()
        assert limiter.request_count == 1
        assert limiter.remaining_requests() == 24

        limiter.record_request()
        assert limiter.request_count == 2
        assert limiter.remaining_requests() == 23

    def test_counts_up_to_limit(self):
        """Should track all requests up to and beyond the limit."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=5, clock=make_clock(utc_dt(2024, 6, 10, 8, 0))
        )

        for _ in range(5):
            limiter.record_request()

        assert limiter.request_count == 5
        assert limiter.remaining_requests() == 0

    def test_remaining_never_negative(self):
        """remaining_requests should never return negative."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=3, clock=make_clock(utc_dt(2024, 6, 10, 8, 0))
        )

        # Record more than the limit
        for _ in range(5):
            limiter.record_request()

        assert limiter.remaining_requests() == 0


# --- Daily Reset Tests ---


class TestDailyReset:
    """Tests for calendar day reset at midnight UTC."""

    def test_resets_on_new_day(self):
        """Should reset count when calendar day changes."""
        current_time = [utc_dt(2024, 6, 10, 23, 59)]

        def clock():
            return current_time[0]

        limiter = AlphaVantageRateLimiter(clock=clock)

        # Make some requests on day 1
        limiter.record_request()
        limiter.record_request()
        limiter.record_request()
        assert limiter.request_count == 3

        # Advance to next day
        current_time[0] = utc_dt(2024, 6, 11, 0, 1)
        assert limiter.request_count == 0
        assert limiter.remaining_requests() == 25

    def test_resets_across_month_boundary(self):
        """Should reset across month boundaries."""
        current_time = [utc_dt(2024, 1, 31, 22, 0)]

        def clock():
            return current_time[0]

        limiter = AlphaVantageRateLimiter(clock=clock)

        limiter.record_request()
        assert limiter.request_count == 1

        # Advance to February
        current_time[0] = utc_dt(2024, 2, 1, 8, 0)
        assert limiter.request_count == 0

    def test_resets_across_year_boundary(self):
        """Should reset across year boundaries."""
        current_time = [utc_dt(2024, 12, 31, 23, 0)]

        def clock():
            return current_time[0]

        limiter = AlphaVantageRateLimiter(clock=clock)

        for _ in range(10):
            limiter.record_request()
        assert limiter.request_count == 10

        # Advance to new year
        current_time[0] = utc_dt(2025, 1, 1, 0, 0)
        assert limiter.request_count == 0
        assert limiter.can_make_request() is True

    def test_no_reset_same_day(self):
        """Should not reset within the same calendar day."""
        current_time = [utc_dt(2024, 6, 10, 8, 0)]

        def clock():
            return current_time[0]

        limiter = AlphaVantageRateLimiter(clock=clock)

        limiter.record_request()

        # Later same day
        current_time[0] = utc_dt(2024, 6, 10, 23, 59)
        assert limiter.request_count == 1

    def test_can_make_request_after_reset(self):
        """After reset, can_make_request should return True again."""
        current_time = [utc_dt(2024, 6, 10, 8, 0)]

        def clock():
            return current_time[0]

        limiter = AlphaVantageRateLimiter(daily_limit=3, clock=clock)

        # Exhaust limit
        for _ in range(3):
            limiter.record_request()
        assert limiter.can_make_request() is False

        # Next day
        current_time[0] = utc_dt(2024, 6, 11, 8, 0)
        assert limiter.can_make_request() is True


# --- Limit Enforcement Tests ---


class TestLimitEnforcement:
    """Tests for enforcing the maximum 25 requests per day."""

    def test_allows_request_below_limit(self):
        """Should allow requests when under the daily limit."""
        limiter = AlphaVantageRateLimiter(clock=make_clock(utc_dt(2024, 6, 10, 8, 0)))
        assert limiter.can_make_request() is True

    def test_allows_request_up_to_limit_minus_one(self):
        """Should allow the 24th request (just before hitting 25)."""
        limiter = AlphaVantageRateLimiter(clock=make_clock(utc_dt(2024, 6, 10, 8, 0)))

        for _ in range(24):
            limiter.record_request()

        assert limiter.can_make_request() is True

    def test_rejects_at_limit(self):
        """Should reject when exactly at the daily limit."""
        limiter = AlphaVantageRateLimiter(clock=make_clock(utc_dt(2024, 6, 10, 8, 0)))

        for _ in range(25):
            limiter.record_request()

        assert limiter.can_make_request() is False

    def test_rejects_above_limit(self):
        """Should reject when above the daily limit."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=5, clock=make_clock(utc_dt(2024, 6, 10, 8, 0))
        )

        for _ in range(10):
            limiter.record_request()

        assert limiter.can_make_request() is False

    def test_custom_daily_limit(self):
        """Should respect a custom daily limit."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=10, clock=make_clock(utc_dt(2024, 6, 10, 8, 0))
        )

        for _ in range(10):
            limiter.record_request()

        assert limiter.can_make_request() is False
        assert limiter.remaining_requests() == 0

    def test_zero_daily_limit_always_rejects(self):
        """A daily limit of 0 should always reject."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=0, clock=make_clock(utc_dt(2024, 6, 10, 8, 0))
        )
        assert limiter.can_make_request() is False

    def test_rejects_until_next_day(self):
        """Once limit is reached, should reject until next calendar day."""
        current_time = [utc_dt(2024, 6, 10, 8, 0)]

        def clock():
            return current_time[0]

        limiter = AlphaVantageRateLimiter(daily_limit=3, clock=clock)

        # Exhaust limit
        for _ in range(3):
            limiter.record_request()

        # Still same day, different hours
        current_time[0] = utc_dt(2024, 6, 10, 12, 0)
        assert limiter.can_make_request() is False

        current_time[0] = utc_dt(2024, 6, 10, 15, 0)
        assert limiter.can_make_request() is False

        current_time[0] = utc_dt(2024, 6, 10, 23, 59)
        assert limiter.can_make_request() is False

        # Next day
        current_time[0] = utc_dt(2024, 6, 11, 0, 0)
        assert limiter.can_make_request() is True


# --- Per-Run Distribution Tests ---


class TestPerRunDistribution:
    """Tests for distributing requests across scheduled runs."""

    def test_default_budget_is_8_per_run(self):
        """Default: 25 / 3 runs = 8 per run (integer division)."""
        limiter = AlphaVantageRateLimiter(clock=make_clock(utc_dt(2024, 6, 10, 8, 0)))
        assert limiter.get_per_run_budget() == 8

    def test_custom_runs_per_day(self):
        """Should distribute based on configured runs per day."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=25,
            runs_per_day=5,
            clock=make_clock(utc_dt(2024, 6, 10, 8, 0)),
        )
        assert limiter.get_per_run_budget() == 5

    def test_single_run_per_day(self):
        """With 1 run per day, budget equals the full daily limit."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=25,
            runs_per_day=1,
            clock=make_clock(utc_dt(2024, 6, 10, 8, 0)),
        )
        assert limiter.get_per_run_budget() == 25

    def test_budget_with_custom_limit(self):
        """Per-run budget should reflect custom daily limit."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=30,
            runs_per_day=3,
            clock=make_clock(utc_dt(2024, 6, 10, 8, 0)),
        )
        assert limiter.get_per_run_budget() == 10

    def test_per_run_budget_does_not_hard_reject(self):
        """Per-run budget is advisory; can_make_request uses daily limit only."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=25,
            runs_per_day=3,
            clock=make_clock(utc_dt(2024, 6, 10, 8, 0)),
        )
        budget = limiter.get_per_run_budget()  # 8

        # Make more than the per-run budget
        for _ in range(budget + 5):
            limiter.record_request()

        # Should still allow since we haven't hit 25
        assert limiter.can_make_request() is True


# --- Constructor Validation Tests ---


class TestConstructorValidation:
    """Tests for constructor parameter validation."""

    def test_rejects_negative_daily_limit(self):
        """Should raise ValueError for negative daily limit."""
        with pytest.raises(ValueError, match="daily_limit"):
            AlphaVantageRateLimiter(daily_limit=-1)

    def test_rejects_zero_runs_per_day(self):
        """Should raise ValueError for zero runs per day."""
        with pytest.raises(ValueError, match="runs_per_day"):
            AlphaVantageRateLimiter(runs_per_day=0)

    def test_rejects_negative_runs_per_day(self):
        """Should raise ValueError for negative runs per day."""
        with pytest.raises(ValueError, match="runs_per_day"):
            AlphaVantageRateLimiter(runs_per_day=-1)


# --- Property Accessor Tests ---


class TestProperties:
    """Tests for property accessors."""

    def test_daily_limit_property(self):
        """Should expose the configured daily limit."""
        limiter = AlphaVantageRateLimiter(
            daily_limit=15, clock=make_clock(utc_dt(2024, 6, 10, 8, 0))
        )
        assert limiter.daily_limit == 15

    def test_request_count_property(self):
        """Should expose the current request count."""
        limiter = AlphaVantageRateLimiter(clock=make_clock(utc_dt(2024, 6, 10, 8, 0)))
        assert limiter.request_count == 0
        limiter.record_request()
        assert limiter.request_count == 1
