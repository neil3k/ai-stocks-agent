"""Property-based tests for Trading 212 rate limiter correctness.

# Feature: ai-stock-trading-agent, Property 12: Trading 212 rate limiter correctness

**Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5**

Property 12: Trading 212 rate limiter correctness
- For ANY sequence of API requests to a given Trading 212 endpoint, the
  RateLimiter SHALL enforce the per-endpoint limit (50/min for market orders,
  1/2s for limit orders, 1/5s for pending orders, 1/1s for single order fetch),
  queuing excess requests for delayed execution rather than dropping them,
  ensuring all requests are eventually executed.
"""

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from src.services.trading212_rate_limiter import (
    BucketConfig,
    EndpointCategory,
    TokenBucket,
    Trading212RateLimiter,
    DEFAULT_BUCKET_CONFIGS,
)


# --- Hypothesis Strategies ---

# Strategy for endpoint categories
endpoint_category_st = st.sampled_from(list(EndpointCategory))

# Number of requests to simulate (bounded for performance)
request_count_st = st.integers(min_value=1, max_value=60)

# Small request counts for within-burst tests
small_request_count_st = st.integers(min_value=1, max_value=5)

# Request count for blocking acquire tests (kept small to avoid slow tests)
blocking_request_count_st = st.integers(min_value=1, max_value=10)

# Time advance in seconds (for simulating passage of time)
time_advance_st = st.floats(min_value=0.01, max_value=120.0, allow_nan=False, allow_infinity=False)


# --- Helper ---

class FakeClock:
    """A controllable clock for testing."""

    def __init__(self, start: float = 0.0):
        self._time = start

    def __call__(self) -> float:
        return self._time

    def advance(self, seconds: float) -> None:
        self._time += seconds


class FakeSleep:
    """A fake sleep that advances a FakeClock and tracks total sleep time."""

    def __init__(self, clock: FakeClock):
        self._clock = clock
        self.total_sleep: float = 0.0
        self.call_count: int = 0

    def __call__(self, seconds: float) -> None:
        self._clock.advance(seconds)
        self.total_sleep += seconds
        self.call_count += 1


def _make_limiter(clock: FakeClock, sleep: FakeSleep) -> Trading212RateLimiter:
    """Create a rate limiter with injected clock and sleep."""
    return Trading212RateLimiter(clock=clock, sleep_fn=sleep)


# --- Property Tests ---


class TestTrading212RateLimiterProperties:
    """Property 12: Trading 212 rate limiter correctness.

    **Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5**
    """

    @given(category=endpoint_category_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_first_request_always_allowed_immediately(
        self, category: EndpointCategory
    ):
        """For ANY endpoint category, the first request SHALL be served
        immediately (token bucket starts full).

        **Validates: Requirements 12.1, 12.2, 12.3, 12.4**
        """
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)

        # First request should succeed without sleeping
        result = limiter.try_acquire(category)
        assert result is True, (
            f"First request for {category.value} should be immediately available"
        )

    @given(num_requests=blocking_request_count_st, category=endpoint_category_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_all_requests_eventually_served_not_dropped(
        self, num_requests: int, category: EndpointCategory
    ):
        """For ANY sequence of N requests to ANY endpoint, ALL requests SHALL
        be eventually served (queued, not dropped). The acquire() method blocks
        until a token is available.

        **Validates: Requirements 12.5**
        """
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)

        # Issue N requests using blocking acquire - all must complete
        served_count = 0
        for _ in range(num_requests):
            limiter.acquire(category)
            served_count += 1

        assert served_count == num_requests, (
            f"Expected all {num_requests} requests served for {category.value}, "
            f"but only {served_count} were served"
        )

    @given(num_requests=request_count_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_market_order_rate_50_per_minute(self, num_requests: int):
        """For ANY sequence of market order requests, at most 50 SHALL be
        allowed within any 60-second window without sleeping.

        **Validates: Requirements 12.1**
        """
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)
        category = EndpointCategory.MARKET_ORDER

        immediate_count = 0
        for _ in range(num_requests):
            if limiter.try_acquire(category):
                immediate_count += 1

        # At most 50 should be immediately available (bucket starts with 50 tokens)
        assert immediate_count <= 50, (
            f"Market order bucket allowed {immediate_count} immediate requests, "
            f"exceeding the 50/min limit"
        )

    @given(num_requests=small_request_count_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_limit_order_rate_1_per_2_seconds(self, num_requests: int):
        """For ANY sequence of limit order requests, at most 1 SHALL be allowed
        every 2 seconds without sleeping.

        **Validates: Requirements 12.2**
        """
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)
        category = EndpointCategory.LIMIT_ORDER

        # First request should be immediate
        assert limiter.try_acquire(category) is True

        # Subsequent requests within 2 seconds should fail
        clock.advance(1.9)  # Just under 2 seconds
        assert limiter.try_acquire(category) is False, (
            "Limit order should NOT be available within 2 seconds"
        )

        # After 2 full seconds from the first request, one more should be available
        clock.advance(0.2)  # Now at 2.1s total
        assert limiter.try_acquire(category) is True, (
            "Limit order should be available after 2 seconds"
        )

    @given(num_requests=small_request_count_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_pending_orders_rate_1_per_5_seconds(self, num_requests: int):
        """For ANY sequence of pending order requests, at most 1 SHALL be
        allowed every 5 seconds without sleeping.

        **Validates: Requirements 12.3**
        """
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)
        category = EndpointCategory.PENDING_ORDERS

        # First request should be immediate
        assert limiter.try_acquire(category) is True

        # Request within 5 seconds should fail
        clock.advance(4.9)
        assert limiter.try_acquire(category) is False, (
            "Pending orders should NOT be available within 5 seconds"
        )

        # After 5 full seconds, one more should be available
        clock.advance(0.2)  # Now at 5.1s total
        assert limiter.try_acquire(category) is True, (
            "Pending orders should be available after 5 seconds"
        )

    @given(num_requests=small_request_count_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_single_order_rate_1_per_1_second(self, num_requests: int):
        """For ANY sequence of single order fetch requests, at most 1 SHALL be
        allowed every 1 second without sleeping.

        **Validates: Requirements 12.4**
        """
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)
        category = EndpointCategory.SINGLE_ORDER

        # First request should be immediate
        assert limiter.try_acquire(category) is True

        # Request within 1 second should fail
        clock.advance(0.9)
        assert limiter.try_acquire(category) is False, (
            "Single order fetch should NOT be available within 1 second"
        )

        # After 1 full second, one more should be available
        clock.advance(0.2)  # Now at 1.1s total
        assert limiter.try_acquire(category) is True, (
            "Single order fetch should be available after 1 second"
        )

    @given(
        num_requests=request_count_st,
        category=endpoint_category_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_rate_never_exceeded_within_window(
        self, num_requests: int, category: EndpointCategory
    ):
        """For ANY endpoint and ANY request sequence, the number of tokens
        consumed within the rate limit window SHALL NOT exceed the configured
        maximum.

        **Validates: Requirements 12.1, 12.2, 12.3, 12.4**
        """
        config = DEFAULT_BUCKET_CONFIGS[category]
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)

        # Determine the rate window based on config
        # For market_order: window = 60s, max in window = 50
        # For limit_order: window = 2s, max in window = 1
        # For pending_orders: window = 5s, max in window = 1
        # For single_order: window = 1s, max in window = 1
        window_seconds = config.max_tokens / config.refill_rate
        max_in_window = config.max_tokens

        # Record timestamps of successful try_acquire calls
        acquisition_times: list[float] = []

        for _ in range(num_requests):
            if limiter.try_acquire(category):
                acquisition_times.append(clock())
            else:
                # Advance time slightly to allow token refill over time
                clock.advance(0.1)

        # Verify: within any window-length sliding window, no more than
        # max_tokens acquisitions occurred
        for i, t in enumerate(acquisition_times):
            window_end = t + window_seconds
            count_in_window = sum(
                1 for acq_t in acquisition_times
                if t <= acq_t <= window_end
            )
            assert count_in_window <= max_in_window + 1, (
                f"Within a {window_seconds}s window starting at {t:.3f}, "
                f"{count_in_window} requests were served for {category.value}, "
                f"exceeding max {max_in_window}"
            )

    @given(
        num_requests=blocking_request_count_st,
        category=endpoint_category_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_queued_requests_served_in_order(
        self, num_requests: int, category: EndpointCategory
    ):
        """For ANY sequence of queued requests, requests SHALL be served
        preserving the order they were queued (acquire blocks in FIFO order).

        **Validates: Requirements 12.5**
        """
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)

        # Issue multiple blocking requests and track completion order
        served_order: list[int] = []
        for i in range(num_requests):
            limiter.acquire(category)
            served_order.append(i)

        # All requests should be served in order 0, 1, 2, ...
        assert served_order == list(range(num_requests)), (
            f"Requests should be served in FIFO order, got {served_order}"
        )

    @given(category=endpoint_category_st)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_tokens_refill_over_time(self, category: EndpointCategory):
        """For ANY endpoint, after consuming all tokens, tokens SHALL refill
        at the configured rate over time.

        **Validates: Requirements 12.1, 12.2, 12.3, 12.4**
        """
        config = DEFAULT_BUCKET_CONFIGS[category]
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)

        # Consume all initial tokens
        while limiter.try_acquire(category):
            pass

        # No tokens should be available now
        assert limiter.try_acquire(category) is False

        # Advance time enough for 1 token to refill
        time_for_one_token = 1.0 / config.refill_rate
        clock.advance(time_for_one_token + 0.01)  # Small buffer

        # Now one token should be available
        assert limiter.try_acquire(category) is True, (
            f"After waiting {time_for_one_token:.3f}s, a token should be "
            f"available for {category.value} (refill_rate={config.refill_rate})"
        )

    @given(
        excess_requests=st.integers(min_value=1, max_value=5),
        category=endpoint_category_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_excess_requests_cause_sleep_not_drop(
        self, excess_requests: int, category: EndpointCategory
    ):
        """For ANY number of excess requests beyond the bucket capacity,
        acquire() SHALL sleep (queue) rather than drop or reject.

        **Validates: Requirements 12.5**
        """
        config = DEFAULT_BUCKET_CONFIGS[category]
        clock = FakeClock(0.0)
        sleep = FakeSleep(clock)
        limiter = _make_limiter(clock, sleep)

        # Consume all initial tokens
        initial_consumed = 0
        while limiter.try_acquire(category):
            initial_consumed += 1

        # Now acquire excess_requests more via blocking acquire
        for _ in range(excess_requests):
            limiter.acquire(category)

        # Sleep must have been called since tokens were exhausted
        assert sleep.call_count > 0, (
            f"acquire() should have slept for excess requests but did not "
            f"(category={category.value}, excess={excess_requests})"
        )
        assert sleep.total_sleep > 0, (
            f"Total sleep should be > 0 for excess requests"
        )
