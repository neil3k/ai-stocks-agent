"""Unit tests for Trading212BrokerClient."""

import uuid
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.models.trading import Order, OrderSide, OrderType, TimeValidity
from src.services.broker_client import (
    AmbiguousOrderError,
    DuplicateOrderError,
    OrderSubmissionStatus,
    PendingOrderLimitError,
    Trading212BrokerClient,
)
from src.services.ticker_resolver import TickerResolver
from src.services.trading212_rate_limiter import (
    EndpointCategory,
    Trading212RateLimiter,
)


@pytest.fixture
def mock_ticker_resolver():
    resolver = MagicMock(spec=TickerResolver)
    resolver.resolve.return_value = "AAPL_US_EQ"
    return resolver


@pytest.fixture
def mock_rate_limiter():
    limiter = MagicMock(spec=Trading212RateLimiter)
    limiter.acquire.return_value = None
    return limiter


@pytest.fixture
def mock_session():
    return MagicMock(spec=requests.Session)


@pytest.fixture
def broker_client(mock_ticker_resolver, mock_rate_limiter, mock_session):
    return Trading212BrokerClient(
        api_key="test-api-key",
        ticker_resolver=mock_ticker_resolver,
        rate_limiter=mock_rate_limiter,
        environment="demo",
        http_session=mock_session,
    )


class TestEnvironmentSupport:
    """Test Demo and Live environment support."""

    def test_demo_environment_uses_demo_url(self, mock_ticker_resolver, mock_rate_limiter):
        client = Trading212BrokerClient(
            api_key="key",
            ticker_resolver=mock_ticker_resolver,
            rate_limiter=mock_rate_limiter,
            environment="demo",
        )
        assert client.base_url == "https://demo.trading212.com/api/v0"
        assert client.environment == "demo"

    def test_live_environment_uses_live_url(self, mock_ticker_resolver, mock_rate_limiter):
        client = Trading212BrokerClient(
            api_key="key",
            ticker_resolver=mock_ticker_resolver,
            rate_limiter=mock_rate_limiter,
            environment="live",
        )
        assert client.base_url == "https://live.trading212.com/api/v0"
        assert client.environment == "live"

    def test_custom_base_url_overrides_environment(self, mock_ticker_resolver, mock_rate_limiter):
        client = Trading212BrokerClient(
            api_key="key",
            ticker_resolver=mock_ticker_resolver,
            rate_limiter=mock_rate_limiter,
            environment="demo",
            base_url="https://custom.example.com/api/v0",
        )
        assert client.base_url == "https://custom.example.com/api/v0"


class TestOrderFormatting:
    """Test order formatting with correct conventions."""

    def test_buy_order_has_positive_quantity(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.5,
        )
        assert order.quantity > 0
        assert order.quantity == 1.5

    def test_sell_order_has_negative_quantity(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.SELL,
            quantity=2.0,
        )
        assert order.quantity < 0
        assert order.quantity == -2.0

    def test_order_uses_quantity_strategy(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
        )
        assert order.strategy == "QUANTITY"

    def test_order_uses_gbp_currency(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
        )
        assert order.currency == "GBP"

    def test_quantity_precision_up_to_4_decimals(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=0.12345678,
        )
        # Should be rounded to 4 decimal places
        assert order.quantity == 0.1235

    def test_sell_quantity_precision_4_decimals(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.SELL,
            quantity=0.12345678,
        )
        assert order.quantity == -0.1235

    def test_limit_order_defaults_to_good_till_cancel(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            order_type=OrderType.LIMIT,
            limit_price=150.0,
        )
        assert order.time_validity == TimeValidity.GOOD_TILL_CANCEL

    def test_stop_order_defaults_to_good_till_cancel(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.SELL,
            quantity=1.0,
            order_type=OrderType.STOP,
            stop_price=140.0,
        )
        assert order.time_validity == TimeValidity.GOOD_TILL_CANCEL

    def test_stop_limit_order_defaults_to_good_till_cancel(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.SELL,
            quantity=1.0,
            order_type=OrderType.STOP_LIMIT,
            limit_price=145.0,
            stop_price=140.0,
        )
        assert order.time_validity == TimeValidity.GOOD_TILL_CANCEL

    def test_user_can_specify_day_validity_for_limit_order(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            order_type=OrderType.LIMIT,
            limit_price=150.0,
            time_validity=TimeValidity.DAY,
        )
        assert order.time_validity == TimeValidity.DAY

    def test_market_order_defaults_to_day_validity(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            order_type=OrderType.MARKET,
        )
        assert order.time_validity == TimeValidity.DAY

    def test_idempotency_key_generated_if_not_provided(self):
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
        )
        # Should be a valid UUID
        uuid.UUID(order.idempotency_key)

    def test_idempotency_key_used_when_provided(self):
        key = "custom-key-123"
        order = Trading212BrokerClient.format_order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )
        assert order.idempotency_key == key


class TestIdempotencyKeyManagement:
    """Test idempotency key generation and duplicate prevention."""

    def test_generate_idempotency_key_returns_valid_uuid(self, broker_client):
        key = broker_client.generate_idempotency_key()
        # Should be parseable as UUID
        parsed = uuid.UUID(key)
        assert str(parsed) == key

    def test_generate_idempotency_key_is_unique(self, broker_client):
        keys = {broker_client.generate_idempotency_key() for _ in range(100)}
        assert len(keys) == 100

    def test_reject_duplicate_submitted_key(self, broker_client, mock_session):
        """Test that already-submitted keys are rejected."""
        key = "already-submitted-key"
        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        # Manually mark key as submitted
        broker_client._idempotency_store[key] = OrderSubmissionStatus.SUBMITTED

        with pytest.raises(DuplicateOrderError) as exc_info:
            broker_client.submit_order(order)
        assert key in str(exc_info.value)

    def test_key_persisted_before_sending(self, broker_client, mock_session):
        """Idempotency key should be in store before HTTP call."""
        key = "test-key-persist"

        # Mock successful response
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {"id": "order-123"}
        mock_response.raise_for_status.return_value = None

        # Mock get_pending_orders to return empty (for limit check)
        mock_session.get.return_value = MagicMock(
            status_code=200, json=MagicMock(return_value=[])
        )
        mock_session.get.return_value.raise_for_status = MagicMock()
        mock_session.post.return_value = mock_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        broker_client.submit_order(order)

        # Key should now be submitted
        assert broker_client.get_idempotency_status(key) == OrderSubmissionStatus.SUBMITTED


class TestSubmitOrder:
    """Test order submission flow."""

    def test_successful_order_submission(self, broker_client, mock_session):
        """Test successful order returns OrderResult with submitted status."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {
            "id": "order-456",
            "fillPrice": 185.50,
            "filledQuantity": 1.0,
        }
        mock_post_response.raise_for_status.return_value = None

        mock_session.get.return_value = mock_get_response
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        result = broker_client.submit_order(order)

        assert result.status == "submitted"
        assert result.order_id == "order-456"
        assert result.fill_price == 185.50

    def test_timeout_triggers_pending_order_check(self, broker_client, mock_session):
        """On timeout, client should check pending orders."""
        key = str(uuid.uuid4())

        # First get (pending limit check) returns empty
        # POST raises Timeout
        # Second get (ambiguous check) returns order not found
        get_responses = [
            MagicMock(status_code=200, json=MagicMock(return_value=[])),
            MagicMock(status_code=200, json=MagicMock(return_value=[])),
        ]
        for r in get_responses:
            r.raise_for_status = MagicMock()

        mock_session.get.side_effect = get_responses
        mock_session.post.side_effect = requests.exceptions.Timeout("Timed out")

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        result = broker_client.submit_order(order)

        assert result.status == "ambiguous"
        assert broker_client.get_idempotency_status(key) == OrderSubmissionStatus.AMBIGUOUS

    def test_ambiguous_failure_order_found_in_pending(self, broker_client, mock_session):
        """If order is found in pending after ambiguous failure, mark as submitted."""
        key = str(uuid.uuid4())

        # First get (pending limit check) returns empty
        # Second get (ambiguous check) returns our order
        pending_order = {
            "id": "found-order-789",
            "ticker": "AAPL_US_EQ",
            "quantity": 1.0,
            "fillPrice": None,
            "filledQuantity": None,
        }
        get_responses = [
            MagicMock(status_code=200, json=MagicMock(return_value=[])),
            MagicMock(status_code=200, json=MagicMock(return_value=[pending_order])),
        ]
        for r in get_responses:
            r.raise_for_status = MagicMock()

        mock_session.get.side_effect = get_responses
        mock_session.post.side_effect = requests.exceptions.Timeout("Timed out")

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        result = broker_client.submit_order(order)

        assert result.status == "submitted"
        assert result.order_id == "found-order-789"
        assert broker_client.get_idempotency_status(key) == OrderSubmissionStatus.SUBMITTED

    def test_http_429_delegates_to_rate_limiter(self, broker_client, mock_session, mock_rate_limiter):
        """HTTP 429 should be handled by rate limiter."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_429_response = MagicMock()
        mock_429_response.status_code = 429
        mock_429_response.headers = {"Retry-After": "30"}
        mock_429_response.text = "Too Many Requests"

        http_error = requests.exceptions.HTTPError(response=mock_429_response)
        mock_session.post.side_effect = http_error

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        result = broker_client.submit_order(order)

        assert result.status == "rate_limited"
        mock_rate_limiter.handle_429.assert_called_once_with(
            EndpointCategory.MARKET_ORDER, 30.0
        )


class TestPendingOrderLimit:
    """Test enforcement of max 50 pending orders per ticker."""

    def test_reject_when_at_limit(self, broker_client, mock_session):
        """Should raise PendingOrderLimitError when at 50 pending."""
        key = str(uuid.uuid4())

        # Return 50 pending orders for the same ticker
        pending_orders = [
            {"ticker": "AAPL_US_EQ", "quantity": 1.0, "id": f"order-{i}"}
            for i in range(50)
        ]
        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = pending_orders
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        with pytest.raises(PendingOrderLimitError) as exc_info:
            broker_client.submit_order(order)
        assert exc_info.value.ticker == "AAPL_US_EQ"
        assert exc_info.value.current_count == 50

    def test_allow_when_below_limit(self, broker_client, mock_session):
        """Should proceed when below 50 pending orders."""
        key = str(uuid.uuid4())

        # Return 49 pending orders for the ticker
        pending_orders = [
            {"ticker": "AAPL_US_EQ", "quantity": 1.0, "id": f"order-{i}"}
            for i in range(49)
        ]
        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = pending_orders
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-new"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        result = broker_client.submit_order(order)
        assert result.status == "submitted"

    def test_different_ticker_not_counted(self, broker_client, mock_session):
        """Pending orders for different tickers don't count toward limit."""
        key = str(uuid.uuid4())

        # Return 50 pending orders for a DIFFERENT ticker
        pending_orders = [
            {"ticker": "MSFT_US_EQ", "quantity": 1.0, "id": f"order-{i}"}
            for i in range(50)
        ]
        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = pending_orders
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-new"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        result = broker_client.submit_order(order)
        assert result.status == "submitted"


class TestOrderEndpointRouting:
    """Test that orders are routed to the correct Trading 212 endpoint."""

    def test_market_order_routes_to_market_endpoint(self, broker_client, mock_session):
        """Market orders should POST to /equity/orders/market."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-1"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            order_type=OrderType.MARKET,
            idempotency_key=key,
        )

        broker_client.submit_order(order)

        call_args = mock_session.post.call_args
        assert "/equity/orders/market" in call_args[1].get("url", call_args[0][0] if call_args[0] else "")
        # Check URL in positional or keyword args
        url = call_args[0][0] if call_args[0] else call_args[1]["url"]
        assert url.endswith("/equity/orders/market")

    def test_limit_order_routes_to_limit_endpoint(self, broker_client, mock_session):
        """Limit orders should POST to /equity/orders/limit."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-2"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            order_type=OrderType.LIMIT,
            limit_price=150.0,
            time_validity=TimeValidity.GOOD_TILL_CANCEL,
            idempotency_key=key,
        )

        broker_client.submit_order(order)

        url = mock_session.post.call_args[0][0]
        assert url.endswith("/equity/orders/limit")

    def test_stop_order_routes_to_stop_endpoint(self, broker_client, mock_session):
        """Stop orders should POST to /equity/orders/stop."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-3"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.SELL,
            quantity=-1.0,
            order_type=OrderType.STOP,
            stop_price=140.0,
            time_validity=TimeValidity.GOOD_TILL_CANCEL,
            idempotency_key=key,
        )

        broker_client.submit_order(order)

        url = mock_session.post.call_args[0][0]
        assert url.endswith("/equity/orders/stop")

    def test_stop_limit_order_routes_to_stop_limit_endpoint(self, broker_client, mock_session):
        """Stop-limit orders should POST to /equity/orders/stop_limit."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-4"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.SELL,
            quantity=-1.0,
            order_type=OrderType.STOP_LIMIT,
            limit_price=145.0,
            stop_price=140.0,
            time_validity=TimeValidity.GOOD_TILL_CANCEL,
            idempotency_key=key,
        )

        broker_client.submit_order(order)

        url = mock_session.post.call_args[0][0]
        assert url.endswith("/equity/orders/stop_limit")


class TestOrderPayloadStructure:
    """Test that order payloads are correctly structured for Trading 212 API."""

    def test_market_order_payload_has_ticker_and_quantity(self, broker_client, mock_session):
        """Market order payload should have ticker, quantity, extendedHours."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-1"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=2.5,
            order_type=OrderType.MARKET,
            idempotency_key=key,
        )

        broker_client.submit_order(order)

        payload = mock_session.post.call_args[1]["json"]
        assert payload["ticker"] == "AAPL_US_EQ"
        assert payload["quantity"] == 2.5
        assert payload["extendedHours"] is False
        # Market orders should NOT have timeValidity
        assert "timeValidity" not in payload

    def test_limit_order_payload_includes_limit_price_and_validity(self, broker_client, mock_session):
        """Limit order payload should include limitPrice and timeValidity."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-2"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="VWRL_EQ",
            side=OrderSide.BUY,
            quantity=0.5,
            order_type=OrderType.LIMIT,
            limit_price=95.50,
            time_validity=TimeValidity.GOOD_TILL_CANCEL,
            idempotency_key=key,
        )

        broker_client.submit_order(order)

        payload = mock_session.post.call_args[1]["json"]
        assert payload["ticker"] == "VWRL_EQ"
        assert payload["quantity"] == 0.5
        assert payload["limitPrice"] == 95.50
        assert payload["timeValidity"] == "GOOD_TILL_CANCEL"
        assert "extendedHours" not in payload

    def test_stop_limit_order_payload_includes_both_prices(self, broker_client, mock_session):
        """Stop-limit order payload should include both limitPrice and stopPrice."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_post_response = MagicMock()
        mock_post_response.status_code = 201
        mock_post_response.json.return_value = {"id": "order-3"}
        mock_post_response.raise_for_status.return_value = None
        mock_session.post.return_value = mock_post_response

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.SELL,
            quantity=-1.0,
            order_type=OrderType.STOP_LIMIT,
            limit_price=145.0,
            stop_price=140.0,
            time_validity=TimeValidity.DAY,
            idempotency_key=key,
        )

        broker_client.submit_order(order)

        payload = mock_session.post.call_args[1]["json"]
        assert payload["limitPrice"] == 145.0
        assert payload["stopPrice"] == 140.0
        assert payload["timeValidity"] == "DAY"
        assert payload["quantity"] == -1.0


class TestConnectionErrorHandling:
    """Test handling of connection errors (ambiguous failures)."""

    def test_connection_error_triggers_pending_check(self, broker_client, mock_session):
        """Connection errors should trigger pending order check like timeouts."""
        key = str(uuid.uuid4())

        get_responses = [
            MagicMock(status_code=200, json=MagicMock(return_value=[])),
            MagicMock(status_code=200, json=MagicMock(return_value=[])),
        ]
        for r in get_responses:
            r.raise_for_status = MagicMock()

        mock_session.get.side_effect = get_responses
        mock_session.post.side_effect = requests.exceptions.ConnectionError("Network error")

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        result = broker_client.submit_order(order)

        assert result.status == "ambiguous"
        assert broker_client.get_idempotency_status(key) == OrderSubmissionStatus.AMBIGUOUS

    def test_http_error_non_429_marks_as_failed(self, broker_client, mock_session):
        """Non-429 HTTP errors should mark the order as failed."""
        key = str(uuid.uuid4())

        mock_get_response = MagicMock()
        mock_get_response.status_code = 200
        mock_get_response.json.return_value = []
        mock_get_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_get_response

        mock_error_response = MagicMock()
        mock_error_response.status_code = 400
        mock_error_response.text = "Bad Request"

        http_error = requests.exceptions.HTTPError(response=mock_error_response)
        mock_session.post.side_effect = http_error

        order = Order(
            trading212_ticker="AAPL_US_EQ",
            side=OrderSide.BUY,
            quantity=1.0,
            idempotency_key=key,
        )

        result = broker_client.submit_order(order)

        assert result.status == "failed"
        assert "400" in result.error_message
        assert broker_client.get_idempotency_status(key) == OrderSubmissionStatus.FAILED


class TestResolveTickerDelegation:
    """Test that resolve_ticker delegates to TickerResolver."""

    def test_delegates_to_ticker_resolver(self, broker_client, mock_ticker_resolver):
        result = broker_client.resolve_ticker("AAPL")
        mock_ticker_resolver.resolve.assert_called_once_with("AAPL")
        assert result == "AAPL_US_EQ"


class TestGetPendingOrders:
    """Test fetching pending orders."""

    def test_fetches_pending_orders_with_rate_limiting(
        self, broker_client, mock_session, mock_rate_limiter
    ):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [{"id": "order-1", "ticker": "AAPL_US_EQ"}]
        mock_response.raise_for_status = MagicMock()
        mock_session.get.return_value = mock_response

        result = broker_client.get_pending_orders()

        mock_rate_limiter.acquire.assert_called_with(EndpointCategory.PENDING_ORDERS)
        assert len(result) == 1
        assert result[0]["id"] == "order-1"

    def test_handles_429_on_pending_orders(
        self, broker_client, mock_session, mock_rate_limiter
    ):
        mock_response = MagicMock()
        mock_response.status_code = 429
        mock_response.headers = {"Retry-After": "10"}
        mock_session.get.return_value = mock_response

        result = broker_client.get_pending_orders()

        assert result == []
        mock_rate_limiter.handle_429.assert_called_once()

    def test_returns_empty_list_on_error(self, broker_client, mock_session):
        mock_session.get.side_effect = requests.exceptions.ConnectionError("down")

        result = broker_client.get_pending_orders()
        assert result == []
