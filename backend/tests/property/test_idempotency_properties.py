"""Property-based tests for idempotency key duplicate prevention.

# Feature: ai-stock-trading-agent, Property 15: Idempotency key prevents duplicate submissions

**Validates: Requirements 14.5**

Property 15: Idempotency key prevents duplicate submissions
- For ANY recommendation that has an Idempotency_Key already marked as "submitted"
  in the store, the BrokerClient SHALL reject any subsequent order submission
  attempt for that recommendation (raising DuplicateOrderError).
"""

import uuid
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from models.trading import Order, OrderSide, OrderType, TimeValidity
from services.broker_client import (
    DuplicateOrderError,
    OrderSubmissionStatus,
    Trading212BrokerClient,
)
from services.trading212_rate_limiter import Trading212RateLimiter


# --- Hypothesis Strategies ---

# Generate valid Trading 212 ticker symbols
trading212_ticker_st = st.sampled_from([
    "AAPL_US_EQ", "MSFT_US_EQ", "VWRL_EQ", "HSBA_EQ",
    "GOOGL_US_EQ", "AMZN_US_EQ", "TSLA_US_EQ", "NVDA_US_EQ",
])

# Generate valid order sides
order_side_st = st.sampled_from([OrderSide.BUY, OrderSide.SELL])

# Generate valid quantities (up to 4 decimal places)
quantity_st = st.floats(min_value=0.0001, max_value=1000.0, allow_nan=False, allow_infinity=False).map(
    lambda x: round(x, 4)
)

# Generate valid order types
order_type_st = st.sampled_from(list(OrderType))

# Generate unique idempotency keys
idempotency_key_st = st.uuids().map(str)

# Number of duplicate submission attempts
duplicate_attempts_st = st.integers(min_value=1, max_value=10)


# --- Helpers ---


def _make_broker_client() -> Trading212BrokerClient:
    """Create a Trading212BrokerClient with mocked dependencies for testing."""
    mock_ticker_resolver = MagicMock()
    mock_rate_limiter = MagicMock(spec=Trading212RateLimiter)
    # acquire() should not block
    mock_rate_limiter.acquire.return_value = None

    client = Trading212BrokerClient(
        api_key="test-api-key",
        ticker_resolver=mock_ticker_resolver,
        rate_limiter=mock_rate_limiter,
        environment="demo",
    )
    return client


def _make_order(
    ticker: str,
    side: OrderSide,
    quantity: float,
    order_type: OrderType = OrderType.MARKET,
    idempotency_key: str | None = None,
) -> Order:
    """Create a valid Order for testing."""
    signed_quantity = round(abs(quantity), 4)
    if side == OrderSide.SELL:
        signed_quantity = -signed_quantity

    return Order(
        trading212_ticker=ticker,
        side=side,
        quantity=signed_quantity,
        order_type=order_type,
        time_validity=TimeValidity.DAY if order_type == OrderType.MARKET else TimeValidity.GOOD_TILL_CANCEL,
        currency="GBP",
        strategy="QUANTITY",
        idempotency_key=idempotency_key or str(uuid.uuid4()),
    )


# --- Property Tests ---


class TestIdempotencyKeyDuplicatePrevention:
    """Property 15: Idempotency key prevents duplicate submissions.

    **Validates: Requirements 14.5**
    """

    @given(
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        order_type=order_type_st,
        idempotency_key=idempotency_key_st,
        duplicate_attempts=duplicate_attempts_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_submitted_key_rejects_all_subsequent_submissions(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType,
        idempotency_key: str,
        duplicate_attempts: int,
    ):
        """For ANY recommendation with an idempotency key already marked as
        "submitted", ALL subsequent order submissions with the same key SHALL
        be rejected with DuplicateOrderError.

        **Validates: Requirements 14.5**
        """
        client = _make_broker_client()

        # Pre-populate the idempotency store with a "submitted" status
        client._idempotency_store[idempotency_key] = OrderSubmissionStatus.SUBMITTED

        # Create order using that idempotency key
        order = _make_order(
            ticker=ticker,
            side=side,
            quantity=quantity,
            order_type=order_type,
            idempotency_key=idempotency_key,
        )

        # Every submission attempt SHALL raise DuplicateOrderError
        for attempt in range(duplicate_attempts):
            with pytest.raises(DuplicateOrderError) as exc_info:
                client.submit_order(order)

            assert exc_info.value.idempotency_key == idempotency_key, (
                f"DuplicateOrderError should reference the duplicate key "
                f"'{idempotency_key}', got '{exc_info.value.idempotency_key}' "
                f"(attempt {attempt + 1})"
            )

    @given(
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        idempotency_key=idempotency_key_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_submitted_key_remains_submitted_after_rejection(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        idempotency_key: str,
    ):
        """For ANY idempotency key marked as "submitted", a duplicate submission
        attempt SHALL NOT change the stored status (it remains "submitted").

        **Validates: Requirements 14.5**
        """
        client = _make_broker_client()

        # Pre-populate the store
        client._idempotency_store[idempotency_key] = OrderSubmissionStatus.SUBMITTED

        order = _make_order(
            ticker=ticker,
            side=side,
            quantity=quantity,
            idempotency_key=idempotency_key,
        )

        # Attempt duplicate submission
        with pytest.raises(DuplicateOrderError):
            client.submit_order(order)

        # Status should still be "submitted" (not overwritten)
        assert client._idempotency_store[idempotency_key] == OrderSubmissionStatus.SUBMITTED, (
            f"Idempotency key status should remain SUBMITTED after rejection, "
            f"got {client._idempotency_store[idempotency_key]}"
        )

    @given(
        ticker=trading212_ticker_st,
        side=order_side_st,
        quantity=quantity_st,
        key1=idempotency_key_st,
        key2=idempotency_key_st,
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    def test_different_keys_not_affected_by_submitted_key(
        self,
        ticker: str,
        side: OrderSide,
        quantity: float,
        key1: str,
        key2: str,
    ):
        """For ANY two distinct idempotency keys, marking one as "submitted" SHALL
        NOT prevent submission of orders with the other key.

        **Validates: Requirements 14.5**
        """
        # Ensure keys are distinct
        if key1 == key2:
            return  # Skip this case (extremely unlikely with UUIDs)

        client = _make_broker_client()

        # Mark key1 as submitted
        client._idempotency_store[key1] = OrderSubmissionStatus.SUBMITTED

        # key2 should NOT raise DuplicateOrderError during the idempotency check
        order2 = _make_order(
            ticker=ticker,
            side=side,
            quantity=quantity,
            idempotency_key=key2,
        )

        # Mock the HTTP layer and pending orders to allow submission to proceed
        # (we only care that the duplicate check doesn't block key2)
        with patch.object(client, 'get_pending_orders', return_value=[]):
            with patch.object(client, '_send_order_request') as mock_send:
                from models.trading import OrderResult
                mock_send.return_value = OrderResult(
                    order_id="test-order-id",
                    status="submitted",
                    fill_price=100.0,
                    filled_quantity=quantity,
                )
                # This should NOT raise DuplicateOrderError
                result = client.submit_order(order2)
                assert result.status == "submitted", (
                    f"Order with different key should succeed, got status={result.status}"
                )

        # Verify key1 still blocked
        order1 = _make_order(
            ticker=ticker,
            side=side,
            quantity=quantity,
            idempotency_key=key1,
        )
        with pytest.raises(DuplicateOrderError):
            client.submit_order(order1)
