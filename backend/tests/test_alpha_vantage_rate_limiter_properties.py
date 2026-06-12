"""Property-based tests for Alpha Vantage daily rate limit enforcement.

**Validates: Requirements 1.3**

Property 11: Alpha Vantage daily rate limit enforcement
- For ANY sequence of N requests where N <= 25, can_make_request() SHALL return True.
- For ANY sequence where N > 25 requests are recorded on the same day,
  can_make_request() SHALL return False after the 25th request.
- After a calendar day boundary (date changes), the counter resets and
  can_make_request() SHALL return True regardless of prior day's usage.
- The counter SHALL never go negative.
- Recording a request SHALL always increment the count by exactly 1.
"""

from datetime import date, datetime, timedelta, timezone

import pytest
from hypothesis import given, assume, settings, HealthCheck
from hypothesis import strategies as st

from src.services.alpha_vantage_rate_limiter import (
    AlphaVantageRateLimiter,
    MAX_DAILY_REQUESTS,
)


# --- Hypothesis Strategies ---

# Number of requests within the daily limit
within_limit_requests_st = st.integers(min_value=0, max_value=MAX_DAILY_REQUESTS)

# Number of requests exceeding the daily limit
exceeding_limit_requests_st = st.integers(min_value=MAX_DAILY_REQUESTS + 1, max_value=50)

# Random number of requests (0 to 50) for general tests
any_requests_st = st.integers(min_value=0, max_value=50)

# Random dates for simulating day boundaries
random_date_st = st.dates(
    min_value=date(2020, 1, 1),
    max_value=date(2030, 12, 31),
)

# Random datetimes for clock injection
random_datetime_st = st.datetimes(
    min_value=datetime(2020, 1, 1, tzinfo=timezone.utc),
    max_value=datetime(2030, 12, 31, 23, 59, 59, tzinfo=timezone.utc),
    timezones=st.just(timezone.utc),
)


# --- Helper ---

def _make_limiter_with_fixed_date(fixed_date: date) -> AlphaVantageRateLimiter:
    """Create a rate limiter pinned to a specific date."""
    fixed_dt = datetime(
        fixed_date.year, fixed_date.month, fixed_date.day,
        12, 0, 0, tzinfo=timezone.utc,
    )
    return AlphaVantageRateLimiter(clock=lambda: fixed_dt)


def _make_limiter_with_mutable_clock(initial_dt: datetime):
    """Create a rate limiter with a mutable clock for day boundary testing.

    Returns (limiter, set_time_fn) where set_time_fn changes the clock.
    """
    current_time = [initial_dt]

    def clock():
        return current_time[0]

    def set_time(new_dt: datetime):
        current_time[0] = new_dt

    limiter = AlphaVantageRateLimiter(clock=clock)
    return limiter, set_time


# --- Property Tests ---


class TestAlphaVantageRateLimitProperties:
    """Property 11: Alpha Vantage daily rate limit enforcement.

    **Validates: Requirements 1.3**
    """

    @given(num_requests=within_limit_requests_st)
    @settings(max_examples=100)
    def test_requests_within_limit_are_allowed(self, num_requests: int):
        """For ANY sequence of N requests where N <= 25, can_make_request()
        SHALL return True before each request is recorded (requests are
        allowed within the daily limit).

        **Validates: Requirements 1.3**
        """
        limiter = _make_limiter_with_fixed_date(date(2024, 6, 15))

        # For each of the N requests (N <= 25), can_make_request() must
        # return True BEFORE the request is recorded.
        for i in range(num_requests):
            assert limiter.can_make_request() is True, (
                f"can_make_request() returned False before request {i + 1} "
                f"of {num_requests} (within the {MAX_DAILY_REQUESTS} limit)"
            )
            limiter.record_request()

    @given(num_requests=exceeding_limit_requests_st)
    @settings(max_examples=100)
    def test_requests_exceeding_limit_are_blocked(self, num_requests: int):
        """For ANY sequence where N > 25 requests are recorded on the same
        calendar day, can_make_request() SHALL return False after the 25th request.

        **Validates: Requirements 1.3**
        """
        limiter = _make_limiter_with_fixed_date(date(2024, 6, 15))

        # Record exactly 25 requests (the maximum allowed)
        for _ in range(MAX_DAILY_REQUESTS):
            limiter.record_request()

        # After 25 requests, can_make_request must return False
        assert limiter.can_make_request() is False

        # Recording more requests (even though shouldn't) keeps it blocked
        for i in range(num_requests - MAX_DAILY_REQUESTS):
            limiter.record_request()
            assert limiter.can_make_request() is False

    @given(
        requests_day1=any_requests_st,
        day1_date=random_date_st,
    )
    @settings(max_examples=100)
    def test_day_boundary_resets_counter(
        self, requests_day1: int, day1_date: date
    ):
        """After a calendar day boundary (date changes), the counter resets
        and can_make_request() SHALL return True regardless of prior day's usage.

        **Validates: Requirements 1.3**
        """
        day2_date = day1_date + timedelta(days=1)

        # Create limiter on day 1
        day1_dt = datetime(
            day1_date.year, day1_date.month, day1_date.day,
            12, 0, 0, tzinfo=timezone.utc,
        )
        limiter, set_time = _make_limiter_with_mutable_clock(day1_dt)

        # Make requests on day 1
        for _ in range(requests_day1):
            limiter.record_request()

        # Advance to day 2
        day2_dt = datetime(
            day2_date.year, day2_date.month, day2_date.day,
            12, 0, 0, tzinfo=timezone.utc,
        )
        set_time(day2_dt)

        # After day change, can_make_request must return True
        assert limiter.can_make_request() is True
        # Counter must be 0 on the new day
        assert limiter.request_count == 0

    @given(num_requests=any_requests_st)
    @settings(max_examples=100)
    def test_counter_never_goes_negative(self, num_requests: int):
        """The counter SHALL never go negative.

        **Validates: Requirements 1.3**
        """
        limiter = _make_limiter_with_fixed_date(date(2024, 6, 15))

        # Verify initial state
        assert limiter.request_count >= 0

        # Record requests and verify counter stays non-negative
        for i in range(num_requests):
            limiter.record_request()
            assert limiter.request_count >= 0

        # Final check
        assert limiter.request_count >= 0

    @given(num_requests=any_requests_st)
    @settings(max_examples=100)
    def test_record_request_increments_by_exactly_one(self, num_requests: int):
        """Recording a request SHALL always increment the count by exactly 1.

        **Validates: Requirements 1.3**
        """
        limiter = _make_limiter_with_fixed_date(date(2024, 6, 15))

        for expected_count in range(1, num_requests + 1):
            count_before = limiter.request_count
            limiter.record_request()
            count_after = limiter.request_count
            assert count_after == count_before + 1
            assert count_after == expected_count
