"""Property-based tests for idempotency key duplicate prevention.

# Feature: ai-stock-trading-agent, Property 15: Idempotency key prevents duplicate submissions

**Validates: Requirements 14.5**

Property 15: Idempotency key prevents duplicate submissions
- For ANY idempotency key that has been marked as SUBMITTED in the idempotency
  store, ANY subsequent attempt to submit an order with that same key SHALL be
  rejected with a DuplicateOrderError.
"""

from unittest.mock import MagicMock

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from src.models.trading import Order, OrderSide, OrderType, TimeValidity
from src.services.broker_client import (
    DuplicateOrderError,
    OrderSubmissionStatus,
    Trading212BrokerClient,
)
from src.services.ticker_resolver import TickerResolver
from src.services.trading212_rate_limiter import Trading212RateLimiter


# --- Hypothesis Strategies ---

# Strategy for generating random idempotency keys (non-empty strings)
idempotency_key_st = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P", "S")),
    min_size=1,
    max_size=64,
)

# Strategy for Trading 212 tickers
trading212_ticker_st = st.sampled_from([
    "AAPL_US_EQ",
    "MSFT_US_EQ",
    "VWRL_EQ",
    "HSBA_EQ",
    "GOOGL_US_EQ",
    "AMZN_US_EQ",
    "TSLA_US_EQ",
])

# Strategy for order side
order_side_st = st.sampled_from([OrderSide.BUY, OrderSide.SELL])

# Strategy for order type
order_type_st = st.sampled_from(list(OrderType))

# Strategy for quantity (positive, up to 4 decimal places)
quantity_st = st.floats(min_value=0.0001, max_value=10000.0, allow_nan=False, allow_infinity=False)

# Strategy for number of duplicate submission attempts
attempt_count_st = st.integers(min_value=1, max_value=10)


# --- Helpers ---

def _make_broker_client() -> Trading212BrokerClient:
    """Create a broker client with mocked dependencies for testing."""
    mock_ticker_resolver = MagicMock(spec=TickerResolver)
    mock_rate_limiter = MagicMock(spec=Trading212RateLimiter)
    mock_rate_limiter.acquire.return_value = None

    return Trading212BrokerClient(
        api_key="test-api-key",
        ticker_resolver=mock_ticker_resolver,
        rate_limiter=mock_rate_limiter,
        environment="demo",
    )


def _make_order(
    ticker: str,
    side: OrderSide,
    quantity: float,
    order_type: OrderType,
    idempotency_key: str,
) -> Order:
    """Create an order with the given parameters."""
    # Apply sign convention
    signed_quantity = round(abs(quantity), 4)
    if side == OrderSide.SELL:
        signed_quantity = -signed_quantity

    return Order(
        trading212_ticker=ticker,
        side=side,
        quantity=signed_quantity,
        order_type=order_type,
        idempotency_key=idempotency_key,
    )


# --- Property Tests ---


class TestIdempotencyKeyDuplicatePrevention:
    """Property 15: Idempotency key prevents duplicate submissions.

    **Validates: Requirements 14.5**
    """

    @given(
        idempotency_key=idempotency_key_st,
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        order_type=order_type_st,
    )
    @settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
    def test_submitted_key_always_rejected_on_resubmission(
        self,
        idempotency_key: str,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
    ):
        """For ANY idempotency key already marked as SUBMITTED, ANY subsequent
        submission with that same key SHALL be rejected with DuplicateOrderError.

        **Validates: Requirements 14.5**
        """
        client = _make_broker_client()

        # Pre-condition: mark the key as SUBMITTED in the store
        client._idempotency_store[idempotency_key] = OrderSubmissionStatus.SUBMITTED

        # Create an order with the same idempotency key
        order = _make_order(ticker, side, quantity, order_type, idempotency_key)

        # Act & Assert: submission must raise DuplicateOrderError
        with pytest.raises(DuplicateOrderError) as exc_info:
            client.submit_order(order)

        assert exc_info.value.idempotency_key == idempotency_key

    @given(
        idempotency_key=idempotency_key_st,
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        order_type=order_type_st,
        num_attempts=attempt_count_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_repeated_submissions_all_rejected(
        self,
        idempotency_key: str,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        num_attempts: int,
    ):
        """For ANY idempotency key already marked as SUBMITTED, ALL subsequent
        submission attempts (not just the first) SHALL be rejected.

        **Validates: Requirements 14.5**
        """
        client = _make_broker_client()

        # Pre-condition: mark the key as SUBMITTED
        client._idempotency_store[idempotency_key] = OrderSubmissionStatus.SUBMITTED

        order = _make_order(ticker, side, quantity, order_type, idempotency_key)

        # Every attempt must raise DuplicateOrderError
        for _ in range(num_attempts):
            with pytest.raises(DuplicateOrderError):
                client.submit_order(order)

    @given(
        idempotency_key=idempotency_key_st,
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        order_type=order_type_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_non_submitted_statuses_not_rejected(
        self,
        idempotency_key: str,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
    ):
        """For ANY idempotency key with a status other than SUBMITTED (PENDING,
        FAILED, AMBIGUOUS), submission SHALL NOT be rejected as a duplicate.
        Only SUBMITTED keys trigger duplicate rejection.

        **Validates: Requirements 14.5**
        """
        non_submitted_statuses = [
            OrderSubmissionStatus.PENDING,
            OrderSubmissionStatus.FAILED,
            OrderSubmissionStatus.AMBIGUOUS,
        ]

        for status in non_submitted_statuses:
            client = _make_broker_client()

            # Set up the key with a non-SUBMITTED status
            client._idempotency_store[idempotency_key] = status

            order = _make_order(ticker, side, quantity, order_type, idempotency_key)

            # Mock get_pending_orders to avoid network calls (return empty)
            client.get_pending_orders = MagicMock(return_value=[])

            # Mock _send_order_request to simulate successful submission
            from src.models.trading import OrderResult
            client._send_order_request = MagicMock(
                return_value=OrderResult(order_id="test-order-id", status="submitted")
            )

            # Should NOT raise DuplicateOrderError
            try:
                result = client.submit_order(order)
                # If it succeeds, good - that's expected
                assert result.status == "submitted"
            except DuplicateOrderError:
                pytest.fail(
                    f"Key with status {status.value} should NOT be rejected as duplicate"
                )

    @given(
        key1=idempotency_key_st,
        key2=idempotency_key_st,
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_different_key_not_affected_by_submitted_key(
        self,
        key1: str,
        key2: str,
        ticker: str,
        side: OrderSide,
        quantity: float,
    ):
        """For ANY two distinct idempotency keys, marking one as SUBMITTED
        SHALL NOT prevent submission with a different key.

        **Validates: Requirements 14.5**
        """
        from hypothesis import assume
        assume(key1 != key2)

        client = _make_broker_client()

        # Mark key1 as SUBMITTED
        client._idempotency_store[key1] = OrderSubmissionStatus.SUBMITTED

        # Create an order with key2 (different key)
        order = _make_order(ticker, side, quantity, OrderType.MARKET, key2)

        # Mock dependencies to avoid network calls
        client.get_pending_orders = MagicMock(return_value=[])
        from src.models.trading import OrderResult
        client._send_order_request = MagicMock(
            return_value=OrderResult(order_id="new-order-id", status="submitted")
        )

        # Should NOT raise DuplicateOrderError for a different key
        try:
            result = client.submit_order(order)
            assert result.status == "submitted"
        except DuplicateOrderError:
            pytest.fail(
                f"Submission with key '{key2}' should not be blocked by "
                f"submitted key '{key1}'"
            )
