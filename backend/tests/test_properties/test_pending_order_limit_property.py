"""Property-based tests for pending order limit per ticker.

# Feature: ai-stock-trading-agent, Property 16: Pending order limit per ticker

**Validates: Requirements 14.6**

Property 16: Pending order limit per ticker
- For ANY ticker with 50 or more pending orders, the BrokerClient SHALL reject
  new order submissions for that ticker.
- Orders for different tickers SHALL NOT count toward each other's limit.
"""

import uuid
from unittest.mock import MagicMock

import pytest
import requests
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from src.models.trading import Order, OrderSide, OrderType
from src.services.broker_client import (
    MAX_PENDING_ORDERS_PER_TICKER,
    PendingOrderLimitError,
    Trading212BrokerClient,
)
from src.services.ticker_resolver import TickerResolver
from src.services.trading212_rate_limiter import Trading212RateLimiter


# --- Hypothesis Strategies ---

# Strategy for generating valid Trading 212 ticker symbols
ticker_st = st.text(
    alphabet=st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    min_size=2,
    max_size=5,
).map(lambda t: f"{t}_US_EQ")

# Strategy for the number of pending orders at or above the limit (50-200)
count_at_or_above_limit_st = st.integers(
    min_value=MAX_PENDING_ORDERS_PER_TICKER,
    max_value=200,
)

# Strategy for the number of pending orders below the limit (0-49)
count_below_limit_st = st.integers(
    min_value=0,
    max_value=MAX_PENDING_ORDERS_PER_TICKER - 1,
)

# Strategy for generating a different ticker (guaranteed different from target)
other_ticker_st = st.text(
    alphabet=st.sampled_from("0123456789"),
    min_size=3,
    max_size=5,
).map(lambda t: f"OTHER{t}_UK_EQ")

# Strategy for the number of pending orders for OTHER tickers (0-100)
other_ticker_count_st = st.integers(min_value=0, max_value=100)


# --- Helpers ---


def _create_broker_client(pending_orders: list[dict]) -> Trading212BrokerClient:
    """Create a broker client with mocked session returning given pending orders."""
    mock_resolver = MagicMock(spec=TickerResolver)
    mock_rate_limiter = MagicMock(spec=Trading212RateLimiter)
    mock_rate_limiter.acquire.return_value = None

    mock_session = MagicMock(spec=requests.Session)

    # Mock GET response for pending orders
    mock_get_response = MagicMock()
    mock_get_response.status_code = 200
    mock_get_response.json.return_value = pending_orders
    mock_get_response.raise_for_status = MagicMock()
    mock_session.get.return_value = mock_get_response

    # Mock POST response for successful order submission
    mock_post_response = MagicMock()
    mock_post_response.status_code = 201
    mock_post_response.json.return_value = {"id": f"order-{uuid.uuid4().hex[:8]}"}
    mock_post_response.raise_for_status.return_value = None
    mock_session.post.return_value = mock_post_response

    return Trading212BrokerClient(
        api_key="test-api-key",
        ticker_resolver=mock_resolver,
        rate_limiter=mock_rate_limiter,
        environment="demo",
        http_session=mock_session,
    )


def _make_pending_orders(ticker: str, count: int) -> list[dict]:
    """Generate a list of pending orders for a given ticker."""
    return [
        {"ticker": ticker, "quantity": 1.0, "id": f"order-{i}"}
        for i in range(count)
    ]


def _make_order(ticker: str) -> Order:
    """Create a test order for the given ticker."""
    return Order(
        trading212_ticker=ticker,
        side=OrderSide.BUY,
        quantity=1.0,
        order_type=OrderType.MARKET,
        idempotency_key=str(uuid.uuid4()),
    )


# --- Property Tests ---


class TestPendingOrderLimitProperty:
    """Property 16: Pending order limit per ticker.

    **Validates: Requirements 14.6**
    """

    @given(
        ticker=ticker_st,
        pending_count=count_at_or_above_limit_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_reject_when_pending_count_at_or_above_limit(
        self, ticker: str, pending_count: int
    ):
        """For ANY ticker with N >= 50 pending orders, submission SHALL be rejected
        with PendingOrderLimitError.

        **Validates: Requirements 14.6**
        """
        pending_orders = _make_pending_orders(ticker, pending_count)
        client = _create_broker_client(pending_orders)
        order = _make_order(ticker)

        with pytest.raises(PendingOrderLimitError) as exc_info:
            client.submit_order(order)

        assert exc_info.value.ticker == ticker
        assert exc_info.value.current_count == pending_count

    @given(
        ticker=ticker_st,
        pending_count=count_below_limit_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_allow_when_pending_count_below_limit(
        self, ticker: str, pending_count: int
    ):
        """For ANY ticker with N < 50 pending orders, submission SHALL proceed
        successfully (not raise PendingOrderLimitError).

        **Validates: Requirements 14.6**
        """
        pending_orders = _make_pending_orders(ticker, pending_count)
        client = _create_broker_client(pending_orders)
        order = _make_order(ticker)

        # Should NOT raise PendingOrderLimitError
        result = client.submit_order(order)
        assert result.status == "submitted"

    @given(
        target_ticker=ticker_st,
        other_ticker=other_ticker_st,
        other_count=count_at_or_above_limit_st,
        target_count=count_below_limit_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_different_tickers_do_not_count_toward_limit(
        self,
        target_ticker: str,
        other_ticker: str,
        other_count: int,
        target_count: int,
    ):
        """Pending orders for different tickers SHALL NOT count toward the target
        ticker's limit. Even if another ticker has >= 50 pending orders, submitting
        an order for the target ticker (which has < 50) SHALL succeed.

        **Validates: Requirements 14.6**
        """
        # Build pending orders: many for other_ticker, few for target_ticker
        pending_orders = (
            _make_pending_orders(other_ticker, other_count)
            + _make_pending_orders(target_ticker, target_count)
        )
        client = _create_broker_client(pending_orders)
        order = _make_order(target_ticker)

        # Should NOT raise PendingOrderLimitError for target_ticker
        result = client.submit_order(order)
        assert result.status == "submitted"

    @given(
        ticker=ticker_st,
    )
    @settings(max_examples=50, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_exactly_at_boundary_is_rejected(self, ticker: str):
        """Exactly 50 pending orders (the boundary) SHALL trigger rejection.
        This confirms >= comparison, not just > 50.

        **Validates: Requirements 14.6**
        """
        pending_orders = _make_pending_orders(ticker, MAX_PENDING_ORDERS_PER_TICKER)
        client = _create_broker_client(pending_orders)
        order = _make_order(ticker)

        with pytest.raises(PendingOrderLimitError) as exc_info:
            client.submit_order(order)

        assert exc_info.value.current_count == MAX_PENDING_ORDERS_PER_TICKER

    @given(
        ticker=ticker_st,
    )
    @settings(max_examples=50, suppress_health_check=[HealthCheck.function_scoped_fixture])
    def test_one_below_boundary_is_allowed(self, ticker: str):
        """Exactly 49 pending orders (one below limit) SHALL allow submission.

        **Validates: Requirements 14.6**
        """
        pending_orders = _make_pending_orders(
            ticker, MAX_PENDING_ORDERS_PER_TICKER - 1
        )
        client = _create_broker_client(pending_orders)
        order = _make_order(ticker)

        result = client.submit_order(order)
        assert result.status == "submitted"
