"""Trading 212 Broker Client implementation.

Concrete implementation of BrokerClient that communicates with the Trading 212 API.
Handles order formatting (positive/negative quantity), idempotency key management,
rate limiting, and supports both Demo and Live environments.

Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 14.1, 14.2, 14.3, 14.4, 14.5, 14.6,
              8.1, 8.2, 8.4, 8.5, 8.6
"""

import logging
import uuid
from enum import Enum
from typing import Optional

import requests

from src.models.trading import Order, OrderResult, OrderSide, OrderType, TimeValidity
from src.services.broker import BrokerClient
from src.services.ticker_resolver import TickerResolver
from src.services.trading212_rate_limiter import (
    EndpointCategory,
    Trading212RateLimiter,
)

logger = logging.getLogger(__name__)

# Trading 212 API endpoints
EQUITY_ORDERS_ENDPOINT = "/equity/orders"

# Maximum pending orders allowed per ticker
MAX_PENDING_ORDERS_PER_TICKER = 50

# Default environment URLs
DEMO_BASE_URL = "https://demo.trading212.com/api/v0"
LIVE_BASE_URL = "https://live.trading212.com/api/v0"


class OrderSubmissionStatus(str, Enum):
    """Status of an idempotency key in the store."""

    PENDING = "pending"
    SUBMITTED = "submitted"
    AMBIGUOUS = "ambiguous"
    FAILED = "failed"


class DuplicateOrderError(Exception):
    """Raised when an idempotency key has already been marked as submitted."""

    def __init__(self, idempotency_key: str):
        self.idempotency_key = idempotency_key
        super().__init__(
            f"Duplicate order submission: idempotency key '{idempotency_key}' "
            f"is already marked as submitted."
        )


class PendingOrderLimitError(Exception):
    """Raised when a ticker has reached the max pending orders limit."""

    def __init__(self, ticker: str, current_count: int):
        self.ticker = ticker
        self.current_count = current_count
        super().__init__(
            f"Pending order limit reached for ticker '{ticker}': "
            f"{current_count}/{MAX_PENDING_ORDERS_PER_TICKER} pending orders."
        )


class AmbiguousOrderError(Exception):
    """Raised when an order's submission result is unclear."""

    def __init__(self, idempotency_key: str, message: str = ""):
        self.idempotency_key = idempotency_key
        super().__init__(
            f"Ambiguous order state for key '{idempotency_key}': {message}. "
            f"Requires human approval for retry."
        )


class Trading212BrokerClient(BrokerClient):
    """Concrete Trading 212 Broker Client.

    Handles:
    - Order formatting (positive qty for buy, negative for sell)
    - QUANTITY strategy, GBP currency, up to 4 decimal places
    - GOOD_TILL_CANCEL time validity for limit/stop orders
    - Idempotency key generation and persistence
    - Ambiguous failure detection (query pending orders)
    - Duplicate submission rejection
    - Max 50 pending orders per ticker enforcement
    - Demo and Live environment support (differ only in base URL)
    """

    def __init__(
        self,
        api_key: str,
        ticker_resolver: TickerResolver,
        rate_limiter: Trading212RateLimiter,
        environment: str = "demo",
        base_url: Optional[str] = None,
        http_session: Optional[requests.Session] = None,
        request_timeout: float = 30.0,
    ):
        """Initialize the Trading212BrokerClient.

        Args:
            api_key: Trading 212 API key for authentication.
            ticker_resolver: TickerResolver instance for ticker resolution.
            rate_limiter: Trading212RateLimiter for per-endpoint rate limiting.
            environment: "demo" or "live". Determines base URL if not specified.
            base_url: Optional override for base URL. If None, derived from environment.
            http_session: Optional requests.Session for HTTP calls.
            request_timeout: Timeout in seconds for HTTP requests.
        """
        self._api_key = api_key
        self._ticker_resolver = ticker_resolver
        self._rate_limiter = rate_limiter
        self._request_timeout = request_timeout
        self._session = http_session or requests.Session()

        # Determine base URL from environment or explicit override
        if base_url is not None:
            self._base_url = base_url.rstrip("/")
        elif environment == "live":
            self._base_url = LIVE_BASE_URL
        else:
            self._base_url = DEMO_BASE_URL

        self._environment = environment

        # Idempotency key store: key -> OrderSubmissionStatus
        self._idempotency_store: dict[str, OrderSubmissionStatus] = {}

    @property
    def environment(self) -> str:
        """Current trading environment (demo or live)."""
        return self._environment

    @property
    def base_url(self) -> str:
        """Current API base URL."""
        return self._base_url

    def resolve_ticker(self, standard_ticker: str) -> str:
        """Resolve a standard ticker to Trading 212 format.

        Delegates to the TickerResolver.

        Args:
            standard_ticker: Standard ticker symbol (e.g. "AAPL", "VWRL.L").

        Returns:
            Trading 212 ticker (e.g. "AAPL_US_EQ", "VWRL_EQ").

        Raises:
            InstrumentNotAvailableError: If ticker not found in instrument cache.
        """
        return self._ticker_resolver.resolve(standard_ticker)

    def submit_order(self, order: Order) -> OrderResult:
        """Submit an order with rate limiting and idempotency protection.

        Steps:
        1. Check idempotency key not already submitted (reject duplicates)
        2. Enforce max 50 pending orders per ticker
        3. Generate and persist idempotency key before sending
        4. Acquire rate limit token
        5. Send order to Trading 212
        6. On success: mark as submitted
        7. On timeout/ambiguous: query pending orders, resolve state
        8. On HTTP 429: delegate to rate limiter

        Args:
            order: Formatted order for Trading 212.

        Returns:
            OrderResult with fill details or error information.

        Raises:
            DuplicateOrderError: If idempotency key already marked as submitted.
            PendingOrderLimitError: If ticker has 50+ pending orders.
        """
        # Step 1: Check for duplicate submission
        if order.idempotency_key in self._idempotency_store:
            existing_status = self._idempotency_store[order.idempotency_key]
            if existing_status == OrderSubmissionStatus.SUBMITTED:
                raise DuplicateOrderError(order.idempotency_key)

        # Step 2: Enforce max pending orders per ticker
        self._enforce_pending_order_limit(order.trading212_ticker)

        # Step 3: Persist idempotency key as pending before sending
        self._idempotency_store[order.idempotency_key] = OrderSubmissionStatus.PENDING

        # Step 4: Acquire rate limit token based on order type
        category = self._get_rate_limit_category(order.order_type)
        self._rate_limiter.acquire(category)

        # Step 5: Send order to Trading 212
        try:
            result = self._send_order_request(order)
            # Step 6: Mark as submitted on success
            self._idempotency_store[order.idempotency_key] = (
                OrderSubmissionStatus.SUBMITTED
            )
            return result
        except requests.exceptions.Timeout:
            # Step 7: Timeout - query pending orders
            return self._handle_ambiguous_failure(order)
        except requests.exceptions.ConnectionError:
            # Ambiguous network error - query pending orders
            return self._handle_ambiguous_failure(order)
        except requests.exceptions.HTTPError as e:
            response = e.response
            if response is not None and response.status_code == 429:
                # Step 8: HTTP 429 - delegate to rate limiter
                retry_after = self._parse_retry_after(response)
                self._rate_limiter.handle_429(category, retry_after)
                # Mark as failed, caller can retry
                self._idempotency_store[order.idempotency_key] = (
                    OrderSubmissionStatus.FAILED
                )
                return OrderResult(
                    status="rate_limited",
                    error_message=(
                        f"Rate limited. Retry after {retry_after or 60}s."
                    ),
                )
            # Other HTTP errors - mark as failed
            self._idempotency_store[order.idempotency_key] = (
                OrderSubmissionStatus.FAILED
            )
            error_msg = (
                f"HTTP {response.status_code}: {response.text}"
                if response is not None
                else str(e)
            )
            return OrderResult(
                status="failed",
                error_message=error_msg,
            )

    def get_pending_orders(self) -> list:
        """Fetch current pending orders from Trading 212.

        Respects the pending_orders rate limit (1 req / 5s).

        Returns:
            List of pending order dicts from Trading 212.
        """
        self._rate_limiter.acquire(EndpointCategory.PENDING_ORDERS)

        url = f"{self._base_url}{EQUITY_ORDERS_ENDPOINT}"
        headers = self._get_headers()

        try:
            response = self._session.get(
                url, headers=headers, timeout=self._request_timeout
            )
            if response.status_code == 429:
                retry_after = self._parse_retry_after(response)
                self._rate_limiter.handle_429(
                    EndpointCategory.PENDING_ORDERS, retry_after
                )
                return []
            response.raise_for_status()
            return response.json()
        except (requests.exceptions.RequestException, ValueError) as e:
            logger.error("Failed to fetch pending orders: %s", e)
            return []

    def get_idempotency_status(self, key: str) -> Optional[OrderSubmissionStatus]:
        """Get the status of an idempotency key.

        Args:
            key: The idempotency key to check.

        Returns:
            OrderSubmissionStatus or None if key not found.
        """
        return self._idempotency_store.get(key)

    def generate_idempotency_key(self) -> str:
        """Generate a new unique idempotency key (UUID4).

        Returns:
            A new UUID string.
        """
        return str(uuid.uuid4())

    @staticmethod
    def format_order(
        trading212_ticker: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType = OrderType.MARKET,
        limit_price: Optional[float] = None,
        stop_price: Optional[float] = None,
        time_validity: Optional[TimeValidity] = None,
        idempotency_key: Optional[str] = None,
    ) -> Order:
        """Format an order according to Trading 212 conventions.

        - Buy: positive quantity
        - Sell: negative quantity
        - Strategy: QUANTITY
        - Currency: GBP
        - Precision: up to 4 decimal places
        - TimeValidity: GOOD_TILL_CANCEL for limit/stop orders (default)

        Args:
            trading212_ticker: Resolved Trading 212 ticker.
            side: BUY or SELL.
            quantity: Absolute share quantity (will be negated for SELL).
            order_type: Type of order (MARKET, LIMIT, STOP, STOP_LIMIT).
            limit_price: Limit price for LIMIT/STOP_LIMIT orders.
            stop_price: Stop price for STOP/STOP_LIMIT orders.
            time_validity: Time validity. None means auto-determine:
                           GOOD_TILL_CANCEL for limit/stop, DAY for market.
            idempotency_key: Unique key. Generated if not provided.

        Returns:
            Formatted Order ready for submission.
        """
        # Apply sign convention: positive for buy, negative for sell
        signed_quantity = round(abs(quantity), 4)
        if side == OrderSide.SELL:
            signed_quantity = -signed_quantity

        # Determine time validity
        if time_validity is not None:
            effective_validity = time_validity
        elif order_type in (OrderType.LIMIT, OrderType.STOP, OrderType.STOP_LIMIT):
            effective_validity = TimeValidity.GOOD_TILL_CANCEL
        else:
            effective_validity = TimeValidity.DAY

        # Generate idempotency key if not provided
        if idempotency_key is None:
            idempotency_key = str(uuid.uuid4())

        return Order(
            trading212_ticker=trading212_ticker,
            side=side,
            quantity=signed_quantity,
            order_type=order_type,
            limit_price=limit_price,
            stop_price=stop_price,
            time_validity=effective_validity,
            currency="GBP",
            strategy="QUANTITY",
            idempotency_key=idempotency_key,
        )

    def _send_order_request(self, order: Order) -> OrderResult:
        """Send the order to Trading 212 via HTTP POST.

        Routes to the correct Trading 212 endpoint based on order type:
        - Market: POST /equity/orders/market
        - Limit: POST /equity/orders/limit
        - Stop: POST /equity/orders/stop
        - Stop-limit: POST /equity/orders/stop_limit

        Args:
            order: The formatted order to submit.

        Returns:
            OrderResult on success.

        Raises:
            requests.exceptions.Timeout: On request timeout.
            requests.exceptions.HTTPError: On HTTP error response.
            requests.exceptions.ConnectionError: On connection failure.
        """
        endpoint_suffix = self._get_order_endpoint_suffix(order.order_type)
        url = f"{self._base_url}{EQUITY_ORDERS_ENDPOINT}/{endpoint_suffix}"
        headers = self._get_headers()

        # Build request payload per Trading 212 API format
        payload = self._build_order_payload(order)

        response = self._session.post(
            url,
            json=payload,
            headers=headers,
            timeout=self._request_timeout,
        )
        response.raise_for_status()

        data = response.json()
        return OrderResult(
            order_id=data.get("id"),
            status="submitted",
            fill_price=data.get("fillPrice"),
            filled_quantity=data.get("filledQuantity"),
        )

    @staticmethod
    def _get_order_endpoint_suffix(order_type: OrderType) -> str:
        """Get the Trading 212 endpoint suffix for the order type.

        Args:
            order_type: The order type.

        Returns:
            Endpoint suffix string.
        """
        endpoint_map = {
            OrderType.MARKET: "market",
            OrderType.LIMIT: "limit",
            OrderType.STOP: "stop",
            OrderType.STOP_LIMIT: "stop_limit",
        }
        return endpoint_map[order_type]

    def _build_order_payload(self, order: Order) -> dict:
        """Build the Trading 212 API request payload.

        Payload structure differs per order type:
        - Market: quantity, ticker
        - Limit: quantity, ticker, limitPrice, timeValidity
        - Stop: quantity, ticker, stopPrice, timeValidity
        - Stop-limit: quantity, ticker, limitPrice, stopPrice, timeValidity

        Args:
            order: The order to convert to API payload.

        Returns:
            Dict suitable for JSON serialization.
        """
        payload: dict = {
            "ticker": order.trading212_ticker,
            "quantity": order.quantity,
        }

        if order.order_type == OrderType.MARKET:
            # Market orders don't use timeValidity; may include extendedHours
            payload["extendedHours"] = False
        else:
            # Limit, Stop, Stop-limit orders include timeValidity
            payload["timeValidity"] = order.time_validity.value

            if order.limit_price is not None:
                payload["limitPrice"] = order.limit_price

            if order.stop_price is not None:
                payload["stopPrice"] = order.stop_price

        return payload

    def _handle_ambiguous_failure(self, order: Order) -> OrderResult:
        """Handle an ambiguous failure (timeout or connection error).

        Queries GET /equity/orders to check if the order was created.
        - If found: mark as submitted
        - If not found: mark as ambiguous, require human approval

        Args:
            order: The order that failed ambiguously.

        Returns:
            OrderResult indicating the resolved state.
        """
        logger.warning(
            "Ambiguous failure for order (key=%s, ticker=%s). "
            "Checking pending orders...",
            order.idempotency_key,
            order.trading212_ticker,
        )

        # Query pending orders to check if order was created
        pending = self.get_pending_orders()

        # Search for our order by ticker and quantity
        for pending_order in pending:
            # Match by ticker and approximate quantity
            if (
                pending_order.get("ticker") == order.trading212_ticker
                and self._quantities_match(
                    pending_order.get("quantity"), order.quantity
                )
            ):
                # Order found - mark as submitted
                self._idempotency_store[order.idempotency_key] = (
                    OrderSubmissionStatus.SUBMITTED
                )
                logger.info(
                    "Order found in pending after ambiguous failure (key=%s). "
                    "Marked as submitted.",
                    order.idempotency_key,
                )
                return OrderResult(
                    order_id=pending_order.get("id"),
                    status="submitted",
                    fill_price=pending_order.get("fillPrice"),
                    filled_quantity=pending_order.get("filledQuantity"),
                )

        # Order not found - mark as ambiguous
        self._idempotency_store[order.idempotency_key] = (
            OrderSubmissionStatus.AMBIGUOUS
        )
        logger.warning(
            "Order NOT found in pending after ambiguous failure (key=%s). "
            "Marked as ambiguous - requires human approval for retry.",
            order.idempotency_key,
        )
        return OrderResult(
            status="ambiguous",
            error_message=(
                "Order submission result unclear. Order not found in pending. "
                "Requires human approval before retry."
            ),
        )

    def _enforce_pending_order_limit(self, ticker: str) -> None:
        """Enforce max 50 pending orders per ticker.

        Args:
            ticker: Trading 212 ticker to check.

        Raises:
            PendingOrderLimitError: If limit is reached.
        """
        pending = self.get_pending_orders()
        count = sum(
            1 for o in pending if o.get("ticker") == ticker
        )
        if count >= MAX_PENDING_ORDERS_PER_TICKER:
            raise PendingOrderLimitError(ticker, count)

    def _get_rate_limit_category(self, order_type: OrderType) -> EndpointCategory:
        """Map order type to rate limit endpoint category.

        Args:
            order_type: The order type.

        Returns:
            EndpointCategory for rate limiting.
        """
        if order_type == OrderType.MARKET:
            return EndpointCategory.MARKET_ORDER
        return EndpointCategory.LIMIT_ORDER

    def _get_headers(self) -> dict:
        """Build request headers with authentication.

        Returns:
            Headers dict with Authorization.
        """
        return {"Authorization": self._api_key}

    @staticmethod
    def _parse_retry_after(response: requests.Response) -> Optional[float]:
        """Parse the Retry-After header from an HTTP response.

        Args:
            response: The HTTP response.

        Returns:
            Seconds to wait, or None if header not present/parseable.
        """
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            try:
                return float(retry_after)
            except (ValueError, TypeError):
                pass
        return None

    @staticmethod
    def _quantities_match(
        pending_qty: Optional[float], order_qty: float
    ) -> bool:
        """Check if two quantities match within 4 decimal places.

        Args:
            pending_qty: Quantity from pending order (may be None).
            order_qty: Quantity from our order.

        Returns:
            True if quantities match within tolerance.
        """
        if pending_qty is None:
            return False
        return abs(round(pending_qty, 4) - round(order_qty, 4)) < 1e-5
